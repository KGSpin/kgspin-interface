"""Master growth at ingest — the contract shapes of growth steps 2 and 3 (0.58.0).

A type whose master data is *grown* (rather than curated) gets new aliases and new masters
from the documents themselves, at ingest. The binder runs these steps, in order, for an entity of
a grown type:

1. ``exact_alias`` — the name as written equals an alias (or canonical name) of one master,
   in the base snapshot or grown earlier in the same load;
2. ``fuzzy_alias`` — one candidate clears the match threshold by the margin: the name is
   grown onto it as an alias (edit op ``alias.grow``);
3. ``admitted`` — no candidate matches and the name passes the admission rules: a new master
   is created (edit op ``master.create``);
4. ``none`` — none of the above: the entity stays provisional (``ambiguous`` when candidates
   tied or the in-document veto fired, ``unmastered:no_match`` otherwise).

**No behaviour lives here.** Matching, admission and the edit writes are core's binder and
the storage adapter. This module declares what they exchange: the per-type declaration
(:class:`TypeGrowthDeclaration`), the criteria settings (:class:`MasterGrowthCriteria`), the
candidate list the adapter hands the binder (:class:`GrowthCandidateSet`), the master state
reference during a load (:class:`MasterStateRef`) and the per-entity decision record
(:class:`GrowthDecision`).

## Rules this module keeps

- **Same inputs, same bytes.** Every tuple is stored sorted by a declared key, every score
  and threshold is an integer in parts per million (``0..1_000_000``; never a float, so the
  canonical bytes do not depend on any language's float repr), and every derived id is
  the full SHA-256 of the canonical form without its own id and without ``None`` fields
  (:func:`~kgspin_interface.hashing.sha256_hex`).
- **Names are kept as written** (NFC only). Cleansing never makes two names equal,
  so :func:`~kgspin_interface.master_binding.raw_name_of` is not applied to a name here.
- **The base snapshot does not move during a load**. A decision's master state is
  the base snapshot id plus the growth log's position and head hash; the growth log is the
  adapter's own append-only log, not blueprint's edit log of
  record. At freeze the adapter seals it into an ordinary
  :class:`~kgspin_interface.master_snapshot.MasterSnapshot`.
- **Search rank is recorded, never decisive**. A tie on score is ``ambiguous``.
- **Domain-agnostic.** Types, families, authorities, criteria names and master ids are open
  strings; this module names no domain, type or instance.
- Frozen + ``extra="forbid"`` throughout, with a format gate on every top-level record.
"""

from __future__ import annotations

import unicodedata
from typing import Annotated, Any, Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

from kgspin_interface.exceptions import UnknownFormatVersion
from kgspin_interface.hashing import sha256_hex
from kgspin_interface.master_binding import (
    AMBIGUOUS,
    BOUND,
    PROVISIONAL_AUTHORITY,
    BindingState,
    parse_provisional_id,
    raw_name_of,
)
from kgspin_interface.master_snapshot import _hash_field, _identity_field
from kgspin_interface.provenance import check_master_version

# ---------------------------------------------------------------------------
# Vocabularies
# ---------------------------------------------------------------------------

AuthorityMode = Literal["curated", "grown"]
"""How a type's master data is kept: ``curated`` (today's behaviour: masters come only from
the sources and the edit log of record) or ``grown`` (aliases and masters are also
grown at ingest). An absent declaration means ``curated``."""

AUTHORITY_MODES: tuple[str, ...] = get_args(AuthorityMode)
CURATED_AUTHORITY_MODE = "curated"
GROWN_AUTHORITY_MODE = "grown"

GrowthStep = Literal["exact_alias", "fuzzy_alias", "admitted", "none"]
"""The growth step that decided an entity of a grown type, in step order (1 to 4)."""

GROWTH_STEPS: tuple[str, ...] = get_args(GrowthStep)

GrowthOutcome = BindingState
"""A growth decision's outcome is a binding state (no fifth state)."""

GrowthEditOp = Literal["alias.grow", "master.create"]
"""The growth log's two op names (named here; blueprint and the adapter mirror them)."""

ALIAS_GROW_OP = "alias.grow"
MASTER_CREATE_OP = "master.create"
GROWTH_EDIT_OPS: tuple[str, ...] = get_args(GrowthEditOp)

GROWN_ALIAS_KIND = "grown"
"""The alias kind of an alias added by step 2: never an identity kind."""

MasterGrowth = Literal["off", "on"]
""":attr:`~kgspin_interface.ingest.IngestRequest.master_growth`: whether an ingest-time binding
grows masters for grown-mode types. A frozen reload is ``off``."""

MASTER_GROWTH_VALUES: tuple[str, ...] = get_args(MasterGrowth)

CandidateOrigin = Literal["snapshot", "grown"]
"""Where a candidate master comes from: the base snapshot, or created earlier in the same
load."""

CANDIDATE_ORIGINS: tuple[str, ...] = get_args(CandidateOrigin)

#: Which :data:`~kgspin_interface.master_binding.BindingRule` a bound step records.
GROWTH_STEP_RULES: dict[str, str] = {
    "exact_alias": "exact_alias",
    "fuzzy_alias": "fuzzy_alias",
    "admitted": "grown_entity",
}

#: Which growth-log op a step writes (steps 1 and 4 write none).
GROWTH_STEP_OPS: dict[str, str] = {"fuzzy_alias": ALIAS_GROW_OP, "admitted": MASTER_CREATE_OP}

PPM = 1_000_000
"""One whole in parts per million: every score and threshold is an integer in ``0..PPM``."""

Ppm = Annotated[StrictInt, Field(ge=0, le=PPM)]
"""A score or threshold in parts per million. Strict: a float or a bool is refused."""

MASTER_GROWTH_FORMAT_VERSION = 1
"""The highest ``format_version`` of :class:`MasterGrowthCriteria`, :class:`GrowthCandidateSet`
and :class:`GrowthDecision` this reader knows."""

#: Fields that never enter their model's id. Read by the drift kit.
CRITERIA_ID_EXCLUDED_FIELDS: tuple[str, ...] = ("criteria_hash",)
DECISION_ID_EXCLUDED_FIELDS: tuple[str, ...] = ("decision_id",)


def _gate(data: object) -> object:
    if isinstance(data, dict):
        version = data.get("format_version", MASTER_GROWTH_FORMAT_VERSION)
        if (isinstance(version, int) and not isinstance(version, bool)
                and version > MASTER_GROWTH_FORMAT_VERSION):
            raise UnknownFormatVersion(version, MASTER_GROWTH_FORMAT_VERSION)
    return data


def _name_as_written(value: str, name: str) -> str:
    """NFC only: no casefold, no whitespace collapse, nothing stripped."""
    if not value.strip():
        raise ValueError(f"{name} must be non-blank")
    return unicodedata.normalize("NFC", value)


def _id_payload(model: BaseModel, excluded: tuple[str, ...]) -> dict[str, Any]:
    """The object a derived id hashes (the known-answer vectors print it)."""
    data = model.model_dump(mode="json", exclude_none=True)
    for key in excluded:
        data.pop(key, None)
    return data


def _unique_sorted_names(value: tuple[str, ...], name: str) -> tuple[str, ...]:
    names = tuple(_name_as_written(v, f"{name}[]") for v in value)
    duplicates = sorted({n for n in names if names.count(n) > 1})
    if duplicates:
        raise ValueError(f"{name} repeats {duplicates}")
    return tuple(sorted(names))


# ---------------------------------------------------------------------------
# The per-type declaration
# ---------------------------------------------------------------------------


class TypeGrowthDeclaration(BaseModel):
    """One type's growth block, as the binder reads it from blueprint's binding-service
    declaration. ``mode`` absent = ``curated``. A ``grown`` type names its criteria and
    its type family (candidates are drawn from the same family, not necessarily the same
    sub-type). ``person_type`` is the declaration's own flag: whether
    person growth is allowed is blueprint's registry data, never decided here."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    entity_type: str = Field(description="The entity type; open string.")
    mode: AuthorityMode = Field(default="curated")
    criteria: str | None = Field(
        default=None, description="The MasterGrowthCriteria name; required iff mode is grown.")
    type_family: str | None = Field(
        default=None, description="The type family candidates come from; required iff grown.")
    person_type: bool = Field(default=False, description="The declaration's person-type flag.")

    @field_validator("entity_type")
    @classmethod
    def _type(cls, value: str) -> str:
        return _identity_field(value, "TypeGrowthDeclaration.entity_type")

    @field_validator("criteria", "type_family")
    @classmethod
    def _optional(cls, value: str | None, info: Any) -> str | None:
        return None if value is None else _identity_field(
            value, f"TypeGrowthDeclaration.{info.field_name}")

    @model_validator(mode="after")
    def _grown_names_criteria(self) -> TypeGrowthDeclaration:
        grown = self.mode == GROWN_AUTHORITY_MODE
        for name in ("criteria", "type_family"):
            if grown != (getattr(self, name) is not None):
                raise ValueError(
                    f"TypeGrowthDeclaration.{name} is set if and only if mode == 'grown' "
                    f"(type {self.entity_type!r}, mode {self.mode!r})")
        return self


# ---------------------------------------------------------------------------
# The criteria settings
# ---------------------------------------------------------------------------


class GrowthMatchRule(BaseModel):
    """Step 2's general rule: the top candidate's score must reach ``threshold_ppm`` and beat
    the runner-up by at least ``margin_ppm``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    threshold_ppm: Ppm
    margin_ppm: Ppm


class GrowthShortNameRule(BaseModel):
    """Step 2's rule for a short name (at most ``max_tokens`` tokens, and at most ``max_chars``
    characters when set): never looser than the general rule."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    max_tokens: StrictInt = Field(ge=1)
    max_chars: StrictInt | None = Field(default=None, ge=1)
    threshold_ppm: Ppm
    margin_ppm: Ppm


class GrowthAdmissionRule(BaseModel):
    """Step 3's rules: the name has at least ``min_tokens`` tokens, or is a single token that
    is not a common word (when ``single_token_requires_uncommon``; the common-word list is
    blueprint's data, pinned here by ``common_words_hash``), and the entity takes part in
    at least ``min_relationships`` relationships."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    min_tokens: StrictInt = Field(ge=1)
    single_token_requires_uncommon: bool
    common_words_hash: str | None = Field(
        default=None, description="SHA-256 (64 hex) of the common-word list in force.")
    min_relationships: StrictInt = Field(ge=1)

    @field_validator("common_words_hash")
    @classmethod
    def _hash(cls, value: str | None) -> str | None:
        return None if value is None else _hash_field(
            value, "GrowthAdmissionRule.common_words_hash")

    @model_validator(mode="after")
    def _common_words_pinned(self) -> GrowthAdmissionRule:
        if self.single_token_requires_uncommon and self.common_words_hash is None:
            raise ValueError("GrowthAdmissionRule.single_token_requires_uncommon needs "
                             "common_words_hash (the list in force is part of the criteria)")
        return self


class _MasterGrowthCriteriaBody(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    format_version: int = Field(default=MASTER_GROWTH_FORMAT_VERSION, ge=1)
    name: str = Field(description="The criteria name a TypeGrowthDeclaration names.")
    version: str = Field(description="The criteria data version (blueprint's; not a code axis).")
    of_record: bool = Field(
        description="False for placeholder values (criteria v1); a placeholder is never "
        "promoted.")
    match: GrowthMatchRule
    short_name: GrowthShortNameRule
    admission: GrowthAdmissionRule
    holding: Literal["none"] = Field(
        default="none",
        description="First cut: an admitted master is created at once. The literal leaves room "
        "for a later holding state.")

    @model_validator(mode="before")
    @classmethod
    def _gate_format(cls, data: object) -> object:
        return _gate(data)

    @field_validator("name", "version")
    @classmethod
    def _non_blank(cls, value: str, info: Any) -> str:
        return _identity_field(value, f"MasterGrowthCriteria.{info.field_name}")

    @model_validator(mode="after")
    def _short_name_stricter(self) -> _MasterGrowthCriteriaBody:
        if self.short_name.threshold_ppm < self.match.threshold_ppm:
            raise ValueError("MasterGrowthCriteria.short_name.threshold_ppm is below "
                             "match.threshold_ppm; a short name is never matched more loosely")
        if self.short_name.margin_ppm < self.match.margin_ppm:
            raise ValueError("MasterGrowthCriteria.short_name.margin_ppm is below "
                             "match.margin_ppm; a short name is never matched more loosely")
        return self


class MasterGrowthCriteria(_MasterGrowthCriteriaBody):
    """The criteria settings a grown type is decided under. Values are blueprint's data
    (placeholders until they are frozen); the shape is this. ``criteria_hash`` is
    :func:`master_growth_criteria_hash`; build one with :meth:`seal`."""

    criteria_hash: str = Field(description="master_growth_criteria_hash of the rest (64 hex).")

    @field_validator("criteria_hash")
    @classmethod
    def _hash_shape(cls, value: str) -> str:
        return _hash_field(value, "MasterGrowthCriteria.criteria_hash")

    @model_validator(mode="after")
    def _hash_is_recomputed(self) -> MasterGrowthCriteria:
        expected = master_growth_criteria_hash(self)
        if self.criteria_hash != expected:
            raise ValueError(
                f"MasterGrowthCriteria.criteria_hash {self.criteria_hash!r} is not the hash of "
                f"its settings ({expected!r}); the hash is derived, never stated")
        return self

    @classmethod
    def seal(cls, **fields: Any) -> MasterGrowthCriteria:
        if "criteria_hash" in fields:
            raise TypeError("MasterGrowthCriteria.seal derives criteria_hash; do not pass one")
        body = _MasterGrowthCriteriaBody.model_validate(fields)
        return cls.model_validate({**body.model_dump(mode="json"),
                                   "criteria_hash": master_growth_criteria_hash(body)})


def master_growth_criteria_hash(criteria: _MasterGrowthCriteriaBody) -> str:
    """Full SHA-256 of the canonical criteria without ``criteria_hash`` and without ``None``
    fields. The ONE rule."""
    return sha256_hex(_id_payload(criteria, CRITERIA_ID_EXCLUDED_FIELDS))


# ---------------------------------------------------------------------------
# The master state during a load
# ---------------------------------------------------------------------------


class MasterStateRef(BaseModel):
    """The master state an entity was decided against: the base snapshot the load binds
    with (never ``@current``; it does not move during the load) plus the growth log's position
    and chain head. Position 0 = nothing grown yet; the head is set exactly when the position
    is above 0 (the :class:`~kgspin_interface.master_snapshot.MasterSnapshot` edit-log
    invariant). The growth log is the adapter's own, not blueprint's edit log."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    snapshot_id: str = Field(description="The base MasterSnapshot id (64 hex).")
    growth_log_position: StrictInt = Field(ge=0)
    growth_log_head: str | None = Field(
        default=None, description="The growth log's chain head (64 hex); set iff position > 0.")

    @field_validator("snapshot_id")
    @classmethod
    def _snapshot(cls, value: str) -> str:
        checked = check_master_version(value)
        assert checked is not None
        return checked

    @field_validator("growth_log_head")
    @classmethod
    def _head(cls, value: str | None) -> str | None:
        return None if value is None else _hash_field(value, "MasterStateRef.growth_log_head")

    @model_validator(mode="after")
    def _head_iff_position(self) -> MasterStateRef:
        if (self.growth_log_head is not None) != (self.growth_log_position > 0):
            raise ValueError(
                "MasterStateRef.growth_log_head is set exactly when growth_log_position > 0 "
                f"(position {self.growth_log_position}, head "
                f"{'set' if self.growth_log_head else 'unset'})")
        return self


class GrowthLogEntryRef(BaseModel):
    """The growth-log entry a step-2 or step-3 decision wrote: its op, its position (from 1)
    and the chain head at that position (the adapter's definition of a line's hash)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    op: GrowthEditOp
    position: StrictInt = Field(ge=1)
    line_sha256: str

    @field_validator("line_sha256")
    @classmethod
    def _line(cls, value: str) -> str:
        return _hash_field(value, "GrowthLogEntryRef.line_sha256")


# ---------------------------------------------------------------------------
# The candidate list (adapter -> binder)
# ---------------------------------------------------------------------------


class GrowthCandidate(BaseModel):
    """One master the adapter's candidate search returned for an entity. ``search_rank`` and
    ``search_score_ppm`` (the store's raw full-text score times 10^6, rounded; unbounded above)
    are recorded and never decide anything. ``grown_aliases`` are the aliases grown onto
    this master earlier in the same load; ``origin`` is ``grown`` for a master created earlier
    in the same load. Step 1 runs over ``canonical_name``, ``aliases`` and
    ``grown_aliases``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    master_id: str
    canonical_name: str
    aliases: tuple[str, ...] = Field(default=(), description="Stored sorted, unique.")
    grown_aliases: tuple[str, ...] = Field(default=(), description="Stored sorted, unique.")
    entity_type: str
    type_family: str
    origin: CandidateOrigin = "snapshot"
    search_rank: StrictInt = Field(ge=1)
    search_score_ppm: StrictInt | None = Field(default=None, ge=0)

    @field_validator("master_id", "entity_type", "type_family")
    @classmethod
    def _identity(cls, value: str, info: Any) -> str:
        return _identity_field(value, f"GrowthCandidate.{info.field_name}")

    @field_validator("canonical_name")
    @classmethod
    def _canonical(cls, value: str) -> str:
        return _name_as_written(value, "GrowthCandidate.canonical_name")

    @field_validator("aliases", "grown_aliases")
    @classmethod
    def _aliases(cls, value: tuple[str, ...], info: Any) -> tuple[str, ...]:
        return _unique_sorted_names(value, f"GrowthCandidate.{info.field_name}")

    @model_validator(mode="after")
    def _grown_aliases_are_new(self) -> GrowthCandidate:
        both = sorted(set(self.aliases) & set(self.grown_aliases))
        if both:
            raise ValueError(f"GrowthCandidate {self.master_id!r}: {both} are both snapshot and "
                             "grown aliases")
        return self

    @property
    def names(self) -> frozenset[str]:
        """Every name step 1 compares against (as written)."""
        return frozenset((self.canonical_name, *self.aliases, *self.grown_aliases))


class GrowthCandidateSet(BaseModel):
    """What the adapter hands the binder for one entity of a grown type: the entity (name as
    written, type, the declaration's type family), the master state the search ran against,
    and the candidates in canonical order ``(search_rank, master_id)``. Ranks run 1..n without
    gaps; a master appears once; every candidate is of ``type_family``. No candidates is a
    legal input (step 3 or 4)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    format_version: int = Field(default=MASTER_GROWTH_FORMAT_VERSION, ge=1)
    doc_id: str
    entity_id: str
    name: str = Field(description="The entity's name as written (NFC).")
    entity_type: str
    type_family: str
    master_before: MasterStateRef
    candidates: tuple[GrowthCandidate, ...] = ()

    @model_validator(mode="before")
    @classmethod
    def _gate_format(cls, data: object) -> object:
        return _gate(data)

    @field_validator("doc_id", "entity_id", "entity_type", "type_family")
    @classmethod
    def _identity(cls, value: str, info: Any) -> str:
        return _identity_field(value, f"GrowthCandidateSet.{info.field_name}")

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _name_as_written(value, "GrowthCandidateSet.name")

    @field_validator("candidates")
    @classmethod
    def _canonical_order(
        cls, value: tuple[GrowthCandidate, ...]
    ) -> tuple[GrowthCandidate, ...]:
        ids = [c.master_id for c in value]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"GrowthCandidateSet.candidates repeats master(s) {duplicates}")
        ordered = tuple(sorted(value, key=lambda c: (c.search_rank, c.master_id)))
        ranks = sorted(c.search_rank for c in ordered)
        if ranks != list(range(1, len(ordered) + 1)):
            raise ValueError(f"GrowthCandidateSet.candidates ranks {ranks} do not run 1..n "
                             "without gaps or repeats")
        return ordered

    @model_validator(mode="after")
    def _same_family(self) -> GrowthCandidateSet:
        outside = sorted(c.master_id for c in self.candidates
                         if c.type_family != self.type_family)
        if outside:
            raise ValueError(f"GrowthCandidateSet: candidate(s) {outside} are outside type "
                             f"family {self.type_family!r}")
        return self


# ---------------------------------------------------------------------------
# The decision record (binder -> store)
# ---------------------------------------------------------------------------


class CandidateScore(BaseModel):
    """One candidate as the binder scored it, in parts per million. ``search_rank`` is the
    candidate's search rank, recorded only."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    master_id: str
    token_overlap_ppm: Ppm
    edit_similarity_ppm: Ppm
    score_ppm: Ppm
    search_rank: StrictInt = Field(ge=1)

    @field_validator("master_id")
    @classmethod
    def _master(cls, value: str) -> str:
        return _identity_field(value, "CandidateScore.master_id")


class _GrowthDecisionBody(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    format_version: int = Field(default=MASTER_GROWTH_FORMAT_VERSION, ge=1)
    doc_id: str
    entity_id: str
    name: str = Field(description="The entity's name as written (NFC).")
    entity_type: str
    step: GrowthStep
    state: BindingState
    candidates: tuple[CandidateScore, ...] = Field(
        default=(), description="Stored sorted by (-score_ppm, master_id), masters unique.")
    criteria_name: str
    criteria_version: str
    criteria_hash: str
    master_before: MasterStateRef
    master_after: MasterStateRef
    resulting_id: str = Field(
        description="The master id when bound; else the entity's provisional id.")
    growth_log_entry: GrowthLogEntryRef | None = None
    reason: str

    @model_validator(mode="before")
    @classmethod
    def _gate_format(cls, data: object) -> object:
        return _gate(data)

    @field_validator("doc_id", "entity_id", "entity_type", "criteria_name", "criteria_version",
                     "resulting_id", "reason")
    @classmethod
    def _identity(cls, value: str, info: Any) -> str:
        return _identity_field(value, f"GrowthDecision.{info.field_name}")

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _name_as_written(value, "GrowthDecision.name")

    @field_validator("criteria_hash")
    @classmethod
    def _criteria_hash(cls, value: str) -> str:
        return _hash_field(value, "GrowthDecision.criteria_hash")

    @field_validator("candidates")
    @classmethod
    def _score_order(cls, value: tuple[CandidateScore, ...]) -> tuple[CandidateScore, ...]:
        ids = [c.master_id for c in value]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"GrowthDecision.candidates repeats master(s) {duplicates}")
        return tuple(sorted(value, key=lambda c: (-c.score_ppm, c.master_id)))

    @model_validator(mode="after")
    def _step_invariants(self) -> _GrowthDecisionBody:
        step, state = self.step, self.state
        before, after, entry = self.master_before, self.master_after, self.growth_log_entry
        problems: list[str] = []
        if after.snapshot_id != before.snapshot_id:
            problems.append("master_after names another base snapshot than master_before "
                            "(the base does not move during a load)")
        if step in ("exact_alias", "fuzzy_alias", "admitted") and state != BOUND:
            problems.append(f"step {step!r} binds (state 'bound'), got {state!r}")
        if step == "none" and state == BOUND:
            problems.append("step 'none' leaves the entity provisional, got state 'bound'")
        if state == AMBIGUOUS and not self.candidates:
            problems.append("an ambiguous decision records its candidates")
        if step in GROWTH_STEP_OPS:
            want = GROWTH_STEP_OPS[step]
            if entry is None or entry.op != want:
                problems.append(f"step {step!r} writes a growth-log entry with op {want!r}")
            if after.growth_log_position != before.growth_log_position + 1:
                problems.append(f"step {step!r} moves the growth log by exactly one position "
                                f"({before.growth_log_position} -> "
                                f"{after.growth_log_position})")
            if entry is not None and (entry.position != after.growth_log_position
                                      or entry.line_sha256 != after.growth_log_head):
                problems.append("growth_log_entry is not the entry at master_after "
                                "(position and head must agree)")
        else:
            if entry is not None:
                problems.append(f"step {step!r} writes no growth-log entry")
            if after != before:
                problems.append(f"step {step!r} leaves the master state unchanged")
        if step == "fuzzy_alias":
            top = self.candidates[0] if self.candidates else None
            if top is None or top.master_id != self.resulting_id:
                problems.append("a fuzzy_alias decision binds its top-scored candidate")
            if (len(self.candidates) > 1
                    and self.candidates[1].score_ppm == self.candidates[0].score_ppm):
                problems.append("a tie on score is ambiguous, never fuzzy_alias")
        if step == "admitted" and self.resulting_id in {c.master_id for c in self.candidates}:
            problems.append("an admitted decision creates a new master, not a candidate")
        if state == BOUND:
            if parse_provisional_id(self.resulting_id) is not None:
                problems.append("a bound decision's resulting_id is a master id, not a "
                                "provisional id")
        else:
            parsed = parse_provisional_id(self.resulting_id)
            if parsed is None:
                problems.append("an unbound decision's resulting_id is the provisional id")
            elif parsed[0] != self.entity_type:
                problems.append(f"resulting_id is a provisional id of type {parsed[0]!r}, not "
                                f"{self.entity_type!r}")
        if problems:
            raise ValueError(f"GrowthDecision ({step}, {state}): " + "; ".join(problems))
        return self

    @property
    def rule(self) -> str | None:
        """The :data:`~kgspin_interface.master_binding.BindingRule` the binding records."""
        return GROWTH_STEP_RULES.get(self.step) if self.state == BOUND else None


class GrowthDecision(_GrowthDecisionBody):
    """The record of one entity of a grown type in one ingest, whichever step fired.
    ``decision_id`` is :func:`growth_decision_id`; build one with :meth:`seal`.

    Invariants (validated): steps 1 to 3 bind; step 4 does not; steps 2 and 3 write exactly
    one growth-log entry of their op and move the position by one, with the entry at
    ``master_after``; steps 1 and 4 leave the state unchanged; a ``fuzzy_alias`` binds its
    top-scored candidate and never a tie; an ``ambiguous`` decision records candidates; the
    resulting id is a master id when bound and the provisional id otherwise."""

    decision_id: str = Field(description="growth_decision_id of this decision (64 hex).")

    @field_validator("decision_id")
    @classmethod
    def _id_shape(cls, value: str) -> str:
        return _hash_field(value, "GrowthDecision.decision_id")

    @model_validator(mode="after")
    def _id_is_recomputed(self) -> GrowthDecision:
        expected = growth_decision_id(self)
        if self.decision_id != expected:
            raise ValueError(
                f"GrowthDecision.decision_id {self.decision_id!r} is not the id of its decision "
                f"({expected!r}); the id is derived, never stated")
        return self

    @classmethod
    def seal(cls, **fields: Any) -> GrowthDecision:
        if "decision_id" in fields:
            raise TypeError("GrowthDecision.seal derives decision_id; do not pass one")
        body = _GrowthDecisionBody.model_validate(fields)
        return cls.model_validate({**body.model_dump(mode="json"),
                                   "decision_id": growth_decision_id(body)})


def growth_decision_id(decision: _GrowthDecisionBody) -> str:
    """Full SHA-256 of the canonical decision without ``decision_id`` and without ``None``
    fields. The ONE rule."""
    return sha256_hex(_id_payload(decision, DECISION_ID_EXCLUDED_FIELDS))


# ---------------------------------------------------------------------------
# The grown master id — the ONE rule
# ---------------------------------------------------------------------------


def grown_master_id_payload(authority: str, type_family: str, name: str) -> dict[str, str]:
    """The object :func:`grown_master_id` hashes: ``{"authority", "name", "type_family"}`` with
    ``name`` in engine-normalised form (:func:`~kgspin_interface.master_binding.raw_name_of`:
    NFC, whitespace collapse, casefold)."""
    _identity_field(authority, "grown_master_id.authority")
    if ":" in authority or "|" in authority:
        raise ValueError(f"grown_master_id.authority {authority!r} must not contain ':' or '|'")
    if authority == PROVISIONAL_AUTHORITY:
        raise ValueError(f"grown_master_id.authority must not be the provisional authority "
                         f"{PROVISIONAL_AUTHORITY!r}")
    _identity_field(type_family, "grown_master_id.type_family")
    normalised = raw_name_of(_name_as_written(name, "grown_master_id.name"))
    return {"authority": authority, "name": normalised, "type_family": type_family}


def grown_master_id(authority: str, type_family: str, name: str) -> str:
    """The id of a master created by growth step 3: ``<authority>:<sha256>``, the full
    SHA-256 of the canonical JSON of :func:`grown_master_id_payload`. **No base snapshot is in
    the hash**, so a frozen reload and a re-growth from another base give the same id for the
    same name. Core mints it in the decision (``resulting_id``); the adapter stores what the
    decision names and never mints. The ONE rule."""
    return f"{authority}:{sha256_hex(grown_master_id_payload(authority, type_family, name))}"


# ---------------------------------------------------------------------------
# Cross-checks (validation only)
# ---------------------------------------------------------------------------


def growth_decision_criteria_conflict(decision: GrowthDecision,
                                      criteria: MasterGrowthCriteria) -> str | None:
    """Why ``decision`` was not decided under ``criteria``, or ``None``."""
    for mine, theirs in (("criteria_name", "name"), ("criteria_version", "version"),
                         ("criteria_hash", "criteria_hash")):
        if getattr(decision, mine) != getattr(criteria, theirs):
            return (f"decision {mine} {getattr(decision, mine)!r} != criteria {theirs} "
                    f"{getattr(criteria, theirs)!r}")
    return None


def growth_decision_input_conflict(decision: GrowthDecision,
                                   candidate_set: GrowthCandidateSet) -> str | None:
    """Why ``decision`` is not a decision over ``candidate_set``, or ``None``: the same
    document, entity, name, type and master state before, and only candidates of the set."""
    for name in ("doc_id", "entity_id", "name", "entity_type", "master_before"):
        if getattr(decision, name) != getattr(candidate_set, name):
            return (f"decision {name} {getattr(decision, name)!r} != candidate set "
                    f"{getattr(candidate_set, name)!r}")
    offered = {c.master_id for c in candidate_set.candidates}
    unknown = sorted({c.master_id for c in decision.candidates} - offered)
    if unknown:
        return f"decision scores master(s) {unknown} the candidate set did not offer"
    return None


__all__ = [
    "ALIAS_GROW_OP",
    "AUTHORITY_MODES",
    "AuthorityMode",
    "CANDIDATE_ORIGINS",
    "CRITERIA_ID_EXCLUDED_FIELDS",
    "CURATED_AUTHORITY_MODE",
    "CandidateOrigin",
    "CandidateScore",
    "DECISION_ID_EXCLUDED_FIELDS",
    "GROWN_ALIAS_KIND",
    "GROWN_AUTHORITY_MODE",
    "GROWTH_EDIT_OPS",
    "GROWTH_STEPS",
    "GROWTH_STEP_OPS",
    "GROWTH_STEP_RULES",
    "GrowthAdmissionRule",
    "GrowthCandidate",
    "GrowthCandidateSet",
    "GrowthDecision",
    "GrowthEditOp",
    "GrowthLogEntryRef",
    "GrowthMatchRule",
    "GrowthOutcome",
    "GrowthShortNameRule",
    "GrowthStep",
    "MASTER_CREATE_OP",
    "MASTER_GROWTH_FORMAT_VERSION",
    "MASTER_GROWTH_VALUES",
    "MasterGrowth",
    "MasterGrowthCriteria",
    "MasterStateRef",
    "PPM",
    "Ppm",
    "TypeGrowthDeclaration",
    "growth_decision_criteria_conflict",
    "growth_decision_id",
    "growth_decision_input_conflict",
    "grown_master_id",
    "grown_master_id_payload",
    "master_growth_criteria_hash",
]
