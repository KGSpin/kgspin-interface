"""Master binding — the value objects of the post-extract ``bind_master`` stage (0.50.0).

A graph read from a document's extraction shows the snapped entity name, not the
myriad spellings, once the entity is bound. Core's ``bind_master`` is one pure function over an
extract output and a master-binding snapshot; it has three callers (the persist
stage, the rebind tool, the migration bind step) and every one of them reads and
writes the shapes declared here. No caller defines its own.

0.56.0: a binding is made either by core at extract time, or
at ingest by the store running core's binder program against
``IngestRequest.bind_master_version``. Under an ingest-time binding the extract's own
bindings are kept as ``extract_binding`` row provenance and never linked. In both
cases the link's ``ledger_event_id`` is core's ``event_id()`` of the bind event: one
event-id concept.

## What the shapes say

Every admitted entity leaves ``bind_master`` in exactly one of four
:data:`BindingState` values, each with a recorded reason:

- ``bound`` — one master named by one rung of the ladder
  (:data:`BindingRule`); the entity's id is the master key.
- ``ambiguous`` — more than one master survived a rung, or the in-document
  cannot-link veto fired; every candidate is recorded.
- ``unmastered:no_match`` — in coverage, the ladder ran, nothing matched.
- ``unmastered:out_of_coverage`` — a declared coverage condition matched, so no
  master was consulted.

Every state but ``bound`` carries a :class:`ProvisionalKey` — (type, raw name,
discriminator) — and the entity's id is :func:`provisional_id` of it. A provisional
node is never presented as mastered (:attr:`MasterBinding.identity_status`).

## Rules this module keeps

- **Domain-agnostic.** Authorities and key kinds are OPEN strings the caller's
  coverage declaration names; this module enumerates none of them. The only
  authority it names is :data:`PROVISIONAL_AUTHORITY`, which is engine vocabulary.
- **Additive.** New module, new fields defaulted ``None``; every 0.49.0 payload
  validates unchanged.
- **Frozen + ``extra="forbid"``**, like every wire shape in ``graph_store.py``.
- **One digest rule.** :func:`provisional_id`, :func:`provisional_local_id` and
  :func:`compound_key` are the only places an id or key is derived; the adapter's
  ``bridge_key`` column and core's provisional ids both call them. Digests are FULL
  SHA-256, never truncated.
"""

from __future__ import annotations

import unicodedata
from typing import Literal, get_args

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer,
    model_validator,
)

from kgspin_interface.exceptions import UnknownFormatVersion
from kgspin_interface.hashing import sha256_hex
from kgspin_interface.provenance import check_master_version

# ---------------------------------------------------------------------------
# Vocabularies
# ---------------------------------------------------------------------------

BindingState = Literal["bound", "ambiguous", "unmastered:no_match", "unmastered:out_of_coverage"]
"""The four binding states. ``not_eligible`` is not a fifth state:
a type no authority covers is ``unmastered:out_of_coverage``."""

BindingRule = Literal[
    "identity_key", "exact_alias", "normalized_name", "fuzzy_alias", "grown_entity"]
"""The ladder rung that decided a ``bound`` entity: (i) identity key, (ii) exact
alias, (iii) normalized name. 0.58.0 (the growth step): (iv) ``fuzzy_alias``,
the name was bound to a master as a variant (and, under ``grow``, grown onto it as an alias),
and (v) ``grown_entity``, a master was created from the name. See
:mod:`kgspin_interface.master_growth`."""

DiscriminatorRule = Literal["flagged_parent", "declared_attribute", "source_document"]
"""Which rule produced a provisional key's discriminator, in precedence order."""

EvidenceSource = Literal[
    "structured_field", "text", "protagonist", "alias", "normalized", "growth"]
"""Where a piece of binding evidence came from: a document structured field, an
identifier match recorded in the text, the run's protagonist identity, the
entity's own surface matched against an alias / a normalized name, or (0.60.0) the growth
step (see :mod:`kgspin_interface.master_growth`)."""

IdentityStatus = Literal["mastered", "provisional"]
"""``provisional`` for every state but ``bound``. Readers never present it as mastered."""

BINDING_STATES: tuple[str, ...] = get_args(BindingState)
BINDING_RULES: tuple[str, ...] = get_args(BindingRule)
DISCRIMINATOR_RULES: tuple[str, ...] = get_args(DiscriminatorRule)
EVIDENCE_SOURCES: tuple[str, ...] = get_args(EvidenceSource)
IDENTITY_STATUSES: tuple[str, ...] = get_args(IdentityStatus)

BOUND = "bound"
AMBIGUOUS = "ambiguous"
NO_MATCH = "unmastered:no_match"
OUT_OF_COVERAGE = "unmastered:out_of_coverage"

PROVISIONAL_AUTHORITY = "prov"
"""The authority of every provisional node."""

MASTER_BINDING_MECHANISM = "master_binding"
"""The decision-sidecar mechanism of a binding event."""

MASTER_BINDING_STAGE = "bind_master"
"""The stage that emits it. A post-extract stage, never a flow step."""

MASTER_BINDING_FORMAT_VERSION = 1
"""The highest :attr:`MasterBinding.format_version` this reader knows."""


def _non_blank(value: str, name: str) -> str:
    if not str(value).strip():
        raise ValueError(f"{name} must be a non-blank string")
    return value


# ---------------------------------------------------------------------------
# Per-document evidence
# ---------------------------------------------------------------------------


class Mention(BaseModel):
    """One written occurrence of an entity in ONE document: the surface as written
    and its ``[char_start, char_end)`` input offsets.

    Per-document only — the extract and kg JSON carry them; the store never holds a
    mentions array (occurrences are ``SourceLink`` rows). Offsets are
    set together or not at all: a legacy record (one surface, no span) carries
    neither, and says so rather than inventing one.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    surface: str = Field(min_length=1, description="The surface exactly as written.")
    char_start: int | None = Field(default=None, ge=0, description="Inclusive input offset.")
    char_end: int | None = Field(default=None, ge=0, description="Exclusive input offset.")

    @model_validator(mode="after")
    def _offsets_together(self) -> Mention:
        if (self.char_start is None) != (self.char_end is None):
            raise ValueError("Mention.char_start and char_end are set together or not at all")
        if (self.char_start is not None and self.char_end is not None
                and self.char_end < self.char_start):
            raise ValueError("Mention.char_end must not precede char_start")
        return self


class IdentifierMatch(BaseModel):
    """An identifier shape declared by the genre, found in the text at extract time.

    Binding pairs it with a mention by offset adjacency and never re-scans the
    text. ``key_kind`` is the declared kind (an open string); ``qualifier`` is the
    qualifying token the shape captured, when it declares one.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    shape_id: str = Field(min_length=1, description="The genre-declared shape's id.")
    key_kind: str = Field(min_length=1, description="The declared key kind (open string).")
    value: str = Field(min_length=1, description="The captured key value, as written.")
    qualifier: str | None = Field(default=None, description="The captured qualifier, if any.")
    char_start: int = Field(ge=0)
    char_end: int = Field(ge=0)


class BindingEvidence(BaseModel):
    """One piece of evidence a binding decision used."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    key_kind: str = Field(min_length=1, description="The key or alias kind (open string).")
    value: str = Field(description="The matched value.")
    source: EvidenceSource
    mention: Mention | None = Field(
        default=None, description="The mention the evidence attaches to, when it has one."
    )


class BindingCandidate(BaseModel):
    """A master that survived a rung — recorded when the state is ``ambiguous``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    master_id: str = Field(min_length=1)
    rule: BindingRule
    key: str = Field(description="The key the master matched on.")


class ProvisionalKey(BaseModel):
    """The cross-document identity of an unmastered entity.

    ``raw_name`` is the name as written, then NFC, whitespace collapse and Unicode
    casefold (:func:`raw_name_of`); marks and punctuation are kept and nothing is
    stripped. Two provisional nodes are one node only when type, raw name,
    discriminator rule and discriminator are all equal.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    raw_name: str = Field(min_length=1)
    discriminator: str = Field(min_length=1)
    discriminator_rule: DiscriminatorRule

    @model_validator(mode="after")
    def _raw_name_is_canonical(self) -> ProvisionalKey:
        if raw_name_of(self.raw_name) != self.raw_name:
            raise ValueError(
                f"ProvisionalKey.raw_name {self.raw_name!r} is not in raw-name form "
                f"(NFC, whitespace collapsed, casefolded): {raw_name_of(self.raw_name)!r}"
            )
        return self


class MasterBinding(BaseModel):
    """The binding decision for one admitted entity in one document.

    Lives in the per-document extract / kg JSON and in the decision sidecar —
    never inline on a stored node (the node carries :attr:`binding_state_summary`).

    Invariants (validated):

    - ``master_id`` and ``rule`` are set if and only if ``state == "bound"``;
    - ``candidates_on_refusal`` is non-empty if and only if ``state == "ambiguous"``;
    - ``coverage_condition`` is set if and only if the state is
      ``unmastered:out_of_coverage``;
    - ``provisional`` is set if and only if the state is not ``bound``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    format_version: int = Field(default=MASTER_BINDING_FORMAT_VERSION, ge=1)
    state: BindingState
    master_id: str | None = None
    rule: BindingRule | None = None
    binding_evidence: tuple[BindingEvidence, ...] = ()
    candidates_on_refusal: tuple[BindingCandidate, ...] = ()
    coverage_condition: str | None = None
    reason: str = Field(min_length=1, description="The recorded reason, for every state.")
    evidence_absent: tuple[str, ...] = Field(
        default=(),
        description="Extract fields the decision could not read (legacy inputs). Recorded, "
        "never filled from prose.",
    )
    policy_version: str = Field(min_length=1)
    coverage_version: str = Field(min_length=1)
    snapshot_version: str = Field(
        min_length=1,
        description="The caller's free-form label for the binding snapshot. NOT an identity: "
        "the master version is master_version. Kept, not renamed, until a breaking "
        "release retires it.",
    )
    provisional: ProvisionalKey | None = None
    master_version: str | None = Field(
        default=None,
        description="The MasterSnapshot id (64 lowercase hex) the binding resolved against "
        "(0.54.0); copied to the link's LinkDecision.resolved_with. Never "
        "@current. None = not recorded; omitted from the dump while None.",
    )

    @field_validator("master_version")
    @classmethod
    def _check_master_version(cls, value: str | None) -> str | None:
        return check_master_version(value)

    # No return annotation on purpose (see EvidenceProvenance in graph_store).
    @model_serializer(mode="wrap")
    def _omit_unset_master_version(self, handler: SerializerFunctionWrapHandler):  # type: ignore[no-untyped-def]
        """0.54.0: an unset master version is absent from the dump, never null."""
        data = handler(self)
        if isinstance(data, dict) and data.get("master_version", "") is None:
            del data["master_version"]
        return data

    @model_validator(mode="before")
    @classmethod
    def _gate_format(cls, data: object) -> object:
        if isinstance(data, dict):
            version = data.get("format_version", MASTER_BINDING_FORMAT_VERSION)
            if (isinstance(version, int) and not isinstance(version, bool)
                    and version > MASTER_BINDING_FORMAT_VERSION):
                # Typed, outside pydantic's ValueError wrapping (source_links precedent).
                raise UnknownFormatVersion(version, MASTER_BINDING_FORMAT_VERSION)
        return data

    @model_validator(mode="after")
    def _state_invariants(self) -> MasterBinding:
        bound = self.state == BOUND
        if bound != (self.master_id is not None):
            raise ValueError("MasterBinding.master_id is set if and only if state == 'bound'")
        if bound != (self.rule is not None):
            raise ValueError("MasterBinding.rule is set if and only if state == 'bound'")
        if (self.state == AMBIGUOUS) != bool(self.candidates_on_refusal):
            raise ValueError(
                "MasterBinding.candidates_on_refusal is non-empty if and only if "
                "state == 'ambiguous'"
            )
        if (self.state == OUT_OF_COVERAGE) != (self.coverage_condition is not None):
            raise ValueError(
                "MasterBinding.coverage_condition is set if and only if state == "
                "'unmastered:out_of_coverage'"
            )
        if bound == (self.provisional is not None):
            raise ValueError(
                "MasterBinding.provisional is set if and only if the state is not 'bound'"
            )
        if self.master_id is not None:
            _non_blank(self.master_id, "MasterBinding.master_id")
        return self

    @property
    def identity_status(self) -> IdentityStatus:
        return "mastered" if self.state == BOUND else "provisional"

    @property
    def binding_state_summary(self) -> str:
        """The stored summary (:attr:`Entity.binding_state`): ``bound:<rule>`` or the state."""
        return binding_state_summary(self.state, self.rule)


class DeclaredAttribute(BaseModel):
    """A declared identity attribute the extraction recorded on an entity (discriminator
    rule 2). Only attributes recorded at extract count; binding never infers one."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    entity_id: str = Field(min_length=1, description="The extract's entity id.")
    name: str = Field(min_length=1, description="The declared attribute name (open string).")
    value: str = Field(min_length=1)


class BindingExport(BaseModel):
    """What the extract records so binding never reads prose.

    Pure additions to the extract output: every pre-existing field is unchanged.
    ``entity_mentions`` maps the extract's entity id to every mention of it in this
    document; ``evidence_absent`` names the fields the producer could not record.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    format_version: int = Field(default=1, ge=1)
    entity_mentions: dict[str, tuple[Mention, ...]] = Field(default_factory=dict)
    structured_fields: dict[str, str] = Field(default_factory=dict)
    identifier_matches: tuple[IdentifierMatch, ...] = ()
    declared_attributes: tuple[DeclaredAttribute, ...] = ()
    hierarchy_seats: tuple[dict[str, str], ...] = Field(
        default=(),
        description="Each admitted edge of a declared hierarchy predicate: "
        "{subject, predicate, object, parent_seat}.",
    )
    evidence_absent: tuple[str, ...] = ()


class HierarchyDeclaration(BaseModel):
    """A relationship predicate's hierarchy flag (flagged hierarchy).

    ``parent_seat`` names which seat holds the parent; ``hierarchy_evidence`` names
    the evidence kinds under which the edge may be formed. Declared, never inferred.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    predicate: str = Field(min_length=1)
    parent_seat: Literal["subject", "object"]
    hierarchy_evidence: tuple[Literal["self_reference", "structured_field"], ...] = ()


# ---------------------------------------------------------------------------
# Derivations — the ONE home of every id / key rule
# ---------------------------------------------------------------------------


def raw_name_of(written: str) -> str:
    """The provisional key's raw name: NFC, whitespace collapse,
    Unicode casefold. Marks (®, ™) and punctuation are kept; nothing is stripped."""
    text = unicodedata.normalize("NFC", str(written))
    return " ".join(text.split()).casefold()


def discriminator_digest(discriminator_rule: str, discriminator: str) -> str:
    """Full SHA-256 (64 hex) of the discriminator tuple ``[rule, discriminator]``."""
    return sha256_hex([str(discriminator_rule), str(discriminator)])


def provisional_id(entity_type: str, key: ProvisionalKey) -> str:
    """``prov:<TYPE>|<raw name>|<discriminator rule>:<discriminator digest>``."""
    _non_blank(entity_type, "entity_type")
    digest = discriminator_digest(key.discriminator_rule, key.discriminator)
    return (
        f"{PROVISIONAL_AUTHORITY}:{entity_type}|{key.raw_name}|"
        f"{key.discriminator_rule}:{digest}"
    )


def parse_provisional_id(entity_id: str) -> tuple[str, str, str, str] | None:
    """``(type, raw name, discriminator rule, digest)`` of a provisional id, else None.

    The type never contains ``|``; the raw name may, so it is the middle of a
    first-``|`` / last-``|`` split.
    """
    prefix = f"{PROVISIONAL_AUTHORITY}:"
    if not entity_id.startswith(prefix):
        return None
    body = entity_id[len(prefix) :]
    if body.count("|") < 2:
        return None
    entity_type, rest = body.split("|", 1)
    raw_name, tail = rest.rsplit("|", 1)
    rule, sep, digest = tail.partition(":")
    if not sep or rule not in DISCRIMINATOR_RULES or len(digest) != 64:
        return None
    return entity_type, raw_name, rule, digest


def provisional_local_id(entity_id: str) -> str:
    """The provisional node's ``local_id`` = its ``bridge_key``: full SHA-256 of
    ``[type, raw name, discriminator rule, discriminator digest]``, derived from the
    id alone. Equal for two provisional nodes exactly when they are one node."""
    parsed = parse_provisional_id(entity_id)
    if parsed is None:
        raise ValueError(f"{entity_id!r} is not a provisional id")
    return sha256_hex(list(parsed))


def compound_key(
    entity_id: str, authorities: frozenset[str] | set[str] | tuple[str, ...]
) -> tuple[str, str] | None:
    """``(authority, local_id)`` derived from an id, or None.

    ``authorities`` is the coverage declaration's authority set (open strings); the
    provisional authority is always recognised. A master id is
    ``<authority>:<local_id>``; a provisional id's local id is
    :func:`provisional_local_id`. An id under no named authority (a pre-0.50 row) has
    no compound key.
    """
    authority, sep, local = entity_id.partition(":")
    if not sep or not local:
        return None
    if authority == PROVISIONAL_AUTHORITY:
        if parse_provisional_id(entity_id) is None:
            return None
        return authority, provisional_local_id(entity_id)
    if authority in set(authorities):
        return authority, local
    return None


def binding_state_summary(state: str, rule: str | None = None) -> str:
    """``bound:<rule>`` for a bound entity, the state itself otherwise."""
    if state not in BINDING_STATES:
        raise ValueError(f"{state!r} is not a binding state {BINDING_STATES}")
    if state == BOUND:
        if rule not in BINDING_RULES:
            raise ValueError(f"a bound summary names its rung; got {rule!r}")
        return f"{BOUND}:{rule}"
    return state


def is_binding_state_summary(value: str) -> bool:
    if value in BINDING_STATES and value != BOUND:
        return True
    head, sep, rule = value.partition(":")
    return head == BOUND and bool(sep) and rule in BINDING_RULES


def master_binding_link_decision(ledger_event_id: str, binding: MasterBinding):  # type: ignore[no-untyped-def]
    """The :class:`~kgspin_interface.source_links.LinkDecision` an entity link carries
    for a binding event: mechanism ``master_binding``, step ``bind_master``,
    ``rule_id`` the rung or the discriminator rule, ``status`` the state, and no
    declared weight or score (the None rule). ``resolved_with`` is the binding's
    ``master_version`` (0.54.0): the assertion names the snapshot it resolved with."""
    from kgspin_interface.source_links import LinkDecision

    rule_id = binding.rule or (
        binding.provisional.discriminator_rule if binding.provisional else None
    )
    return LinkDecision(
        ledger_event_id=ledger_event_id,
        mechanism=MASTER_BINDING_MECHANISM,
        step=MASTER_BINDING_STAGE,
        rule_id=rule_id,
        status=binding.state,
        resolved_with=binding.master_version,
    )


__all__ = [
    "AMBIGUOUS",
    "BINDING_RULES",
    "BINDING_STATES",
    "BOUND",
    "BindingCandidate",
    "BindingEvidence",
    "BindingExport",
    "BindingRule",
    "BindingState",
    "DISCRIMINATOR_RULES",
    "DeclaredAttribute",
    "DiscriminatorRule",
    "EVIDENCE_SOURCES",
    "EvidenceSource",
    "HierarchyDeclaration",
    "IDENTITY_STATUSES",
    "IdentifierMatch",
    "IdentityStatus",
    "MASTER_BINDING_FORMAT_VERSION",
    "MASTER_BINDING_MECHANISM",
    "MASTER_BINDING_STAGE",
    "MasterBinding",
    "Mention",
    "NO_MATCH",
    "OUT_OF_COVERAGE",
    "PROVISIONAL_AUTHORITY",
    "ProvisionalKey",
    "binding_state_summary",
    "compound_key",
    "discriminator_digest",
    "is_binding_state_summary",
    "master_binding_link_decision",
    "parse_provisional_id",
    "provisional_id",
    "provisional_local_id",
    "raw_name_of",
]
