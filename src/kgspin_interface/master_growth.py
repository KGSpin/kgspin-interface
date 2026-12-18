"""Master growth at ingest: the contract shapes (format 2, 0.60.0).

A type whose growth mode is ``grow`` or ``snap_only`` gets, after the curated ladder, one
growth step per entity the ladder left unbound. **Core's binder decides; the candidate source
searches and stores.** This module declares what they exchange and validates it; no decision
rule lives here:

- the settings (:class:`MasterGrowthSettings`): per entity type, with a per-genre override,
  resolved by :func:`resolve_master_growth`, hashed by :func:`master_growth_settings_hash`;
  the values every type shares are fixed constants (:data:`GROWN_AUTHORITY`,
  :data:`MATCH_MARGIN_PPM`, :data:`SHORT_NAME_MAX_TOKENS`, :data:`HOLD_MIN_RELATIONSHIPS`,
  :data:`GROWTH_CANDIDATE_CEILING`);
- the candidate set a source hands the binder for one entity (:class:`GrowthCandidateSet`,
  with :class:`GrowthCandidate` rows and the holding-list counts :class:`HeldEvidence`), and the
  whole input of one call (:class:`GrowthInput`);
- the record of one decision (:class:`GrowthDecision`) and the output block of one call
  (:class:`GrowthOutput`: ``writes``, ``held`` and ``observations``, each in ``seq`` order);
- the type family rule :func:`type_family_of` and the grown master id rule
  :func:`grown_master_id`, which core and every source call alike;
- the refusal names (:data:`GrowthRefusalReason`, raised as :class:`GrowthRefused`).

The candidate source protocol itself is :mod:`kgspin_interface.candidate_source`.

## Rules this module keeps

- **Same inputs, same bytes.** Every tuple is stored in a declared order, every score and
  threshold is an integer in parts per million (``0..1_000_000``; never a float, so the
  canonical bytes do not depend on any language's float repr), and every derived id is the
  full SHA-256 of the canonical form without its own id and without ``None`` fields
  (:func:`~kgspin_interface.hashing.sha256_hex`).
- **Names are kept as written** (NFC only). Two names are *equal* under
  :func:`~kgspin_interface.master_binding.raw_name_of`: case and spacing are ignored,
  punctuation and marks are kept (``"Hub-Pro"`` is not ``"Hub Pro"``). The stored name is never
  cleansed.
- **Nothing is cut silently.** A candidate set above :data:`GROWTH_CANDIDATE_CEILING` is
  refused, never truncated.
- **Domain-agnostic.** Types, families, genres and master ids are open strings; this module
  names no domain, type or instance.
- Frozen + ``extra="forbid"`` throughout, with a format gate on every top-level record. There
  is one format; an older one is refused, never translated.
"""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Collection, Mapping
from decimal import Decimal
from fractions import Fraction
from typing import Annotated, Any, Final, Literal, get_args

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    StrictStr,
    ValidationError,
    field_serializer,
    field_validator,
    model_validator,
)

from kgspin_interface.exceptions import KGSpinInterfaceError, UnknownFormatVersion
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

GrowthMode = Literal["grow", "snap_only", "off"]
"""A type's growth mode: ``grow`` binds to existing masters and may add aliases and masters;
``snap_only`` binds to existing masters and never adds; ``off`` runs no growth step. Absent
settings mean ``off``."""

GROWTH_MODES: tuple[str, ...] = get_args(GrowthMode)

GrowthRanking = Literal["core", "source", "blend"]
"""Which score the match threshold and margin compare: core's own name score (the default),
the candidate source's score, or a weighted blend of the two."""

GROWTH_RANKINGS: tuple[str, ...] = get_args(GrowthRanking)

RankingUsed = Literal["core", "source", "blend", "core_fallback"]
"""The ranking one decision actually used: the setting, or ``core_fallback`` when an eligible
candidate had no source score (mixed scales would make the margin meaningless)."""

RANKINGS_USED: tuple[str, ...] = get_args(RankingUsed)

GrowthStep = Literal["exact_alias", "fuzzy_alias", "admitted", "none"]
"""The growth step that decided an entity, in step order."""

GROWTH_STEPS: tuple[str, ...] = get_args(GrowthStep)

GrowthOutcome = BindingState
"""A growth decision's outcome is a binding state (no fifth state)."""

GrowthReason = Literal[
    "exact_alias", "fuzzy_alias", "admitted", "ambiguous_tie", "below_margin",
    "same_document_veto", "maker_conflict", "admission_held", "admission_refused",
    "snap_only"]
"""Why a decision ended as it did (closed vocabulary). A name that neither snaps nor ties
falls through to admission and hold, so there is no reason of its own for "no candidate" or
"below threshold": under ``grow`` it ends ``admitted``, ``admission_held`` or
``admission_refused``; under ``snap_only`` it ends ``admission_held`` or ``snap_only``."""

GROWTH_REASONS: tuple[str, ...] = get_args(GrowthReason)

#: The reasons that leave an entity ``ambiguous``.
AMBIGUOUS_REASONS: tuple[str, ...] = ("ambiguous_tie", "below_margin", "same_document_veto")
#: The reasons that may record admission and hold tests.
TESTED_REASONS: tuple[str, ...] = ("admitted", "admission_held", "admission_refused")

AdmissionTestName = Literal[
    "min_documents", "min_genres", "min_same_maker_documents", "min_relationships"]
"""An admission test (the first three) or the hold test (``min_relationships``)."""

ADMISSION_TEST_NAMES: tuple[str, ...] = get_args(AdmissionTestName)
#: The three admission tests an ``admitted`` decision records.
ADMISSION_TESTS: tuple[str, ...] = ADMISSION_TEST_NAMES[:3]
HOLD_TEST = "min_relationships"

GrowthEditOp = Literal["alias.grow", "master.create"]
"""The two write ops of the output block."""

ALIAS_GROW_OP = "alias.grow"
MASTER_CREATE_OP = "master.create"
GROWTH_EDIT_OPS: tuple[str, ...] = get_args(GrowthEditOp)

GrowthLogOp = Literal["alias.grow", "master.create", "held", "maker.observe"]
"""The ops a source's growth log appends: the two writes, a held row, a maker observation."""

HELD_OP = "held"
MAKER_OBSERVE_OP = "maker.observe"
GROWTH_LOG_OPS: tuple[str, ...] = get_args(GrowthLogOp)

GROWN_ALIAS_KIND = "grown"
"""The alias kind of an alias added by ``alias.grow``: never an identity kind."""

MasterGrowth = Literal["off", "on"]
""":attr:`~kgspin_interface.ingest.IngestRequest.master_growth`: whether an ingest-time binding
runs the growth step. A frozen reload is ``off``."""

MASTER_GROWTH_VALUES: tuple[str, ...] = get_args(MasterGrowth)

CandidateOrigin = Literal["snapshot", "grown", "document"]
"""Where a candidate master comes from: the base snapshot, grown by an earlier document, or
admitted earlier in the same document (core's own; a source never offers it)."""

CANDIDATE_ORIGINS: tuple[str, ...] = get_args(CandidateOrigin)

GrowthRefusalReason = Literal[
    "growth_refused", "settings_refused", "genre_missing", "candidate_overflow",
    "source_lookup_only", "makers_not_supplied"]
"""The named refusals of the growth step: a refused input or write (``growth_refused``),
refused settings, a document with no genre, a candidate set above the ceiling, a ``grow`` type
on a lookup-only source, and a maker test on a source that supplies no makers."""

GROWTH_REFUSAL_REASONS: tuple[str, ...] = get_args(GrowthRefusalReason)

#: Which :data:`~kgspin_interface.master_binding.BindingRule` a bound step records.
GROWTH_STEP_RULES: dict[str, str] = {
    "exact_alias": "exact_alias",
    "fuzzy_alias": "fuzzy_alias",
    "admitted": "grown_entity",
}

#: Which write op a step makes under ``grow`` (none under ``snap_only``; steps 1 and 4 none).
GROWTH_STEP_OPS: dict[str, str] = {"fuzzy_alias": ALIAS_GROW_OP, "admitted": MASTER_CREATE_OP}

PPM = 1_000_000
"""One whole in parts per million: every score and threshold is an integer in ``0..PPM``."""

Ppm = Annotated[StrictInt, Field(ge=0, le=PPM)]
"""A score or threshold in parts per million. Strict: a float or a bool is refused."""

# ---------------------------------------------------------------------------
# Fixed defaults (the same for every type and genre; not settings)
# ---------------------------------------------------------------------------

GROWN_AUTHORITY = "grown"
"""The authority (id prefix) of every grown master, per type. Not a setting, so a grown id
never splits by genre."""

MATCH_MARGIN_PPM = 100_000
"""The fuzzy match margin: the top score minus the second must reach it (0.10)."""

SHORT_NAME_MAX_TOKENS = 1
"""A name of at most this many tokens binds only by an exact name, never fuzzily."""

HOLD_MIN_RELATIONSHIPS = 1
"""A name with fewer relationships in its document than this is not held."""

GROWTH_CANDIDATE_CEILING = 128
"""The most candidates one set may hold. A source with more refuses ``candidate_overflow``;
it never truncates."""

SOURCE_METRICS_MAX_KEYS = 16
"""The most keys a candidate's ``source_metrics`` may carry."""

SOURCE_METRICS_MAX_KEY_LENGTH = 64
"""The longest ``source_metrics`` key, in characters."""

SOURCE_METRICS_MAX_TEXT_LENGTH = 256
"""The longest ``source_metrics`` string value, in characters."""

SETTINGS_MAX_DECIMAL_PLACES = 6
"""A decimal setting has at most six places (it becomes integer ppm on load)."""

MASTER_GROWTH_FORMAT_VERSION: Final = 2
"""The ``format_version`` of :class:`GrowthCandidateSet` and :class:`GrowthDecision`. A
format-1 record is refused."""

GROWTH_INPUT_FORMAT: Final = "kgspin-core-growth-input/1"
GROWTH_OUTPUT_FORMAT: Final = "kgspin-core-growth-output/1"
GROWTH_SETTINGS_FORMAT: Final = "kgspin-growth-settings/1"

#: Fields that never enter their model's id. Read by the drift kit.
DECISION_ID_EXCLUDED_FIELDS: tuple[str, ...] = ("decision_id",)

#: Candidate fields left out of a decision's id: an outside source's readings may drift
#: between calls, and an identical decision keeps its id. They stay in the record.
DECISION_ID_EXCLUDED_CANDIDATE_FIELDS: tuple[str, ...] = ("source_metrics",)


class GrowthRefused(KGSpinInterfaceError, ValueError):
    """A named refusal of the growth step (:data:`GrowthRefusalReason`)."""

    def __init__(self, reason: str, detail: str) -> None:
        if reason not in GROWTH_REFUSAL_REASONS:
            raise ValueError(f"GrowthRefused: {reason!r} is not one of {GROWTH_REFUSAL_REASONS}")
        self.reason = reason
        self.detail = detail
        super().__init__(f"{reason}: {detail}")

    def __reduce__(self) -> tuple[type[GrowthRefused], tuple[str, str]]:
        return (type(self), (self.reason, self.detail))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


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


def _repeats(values: list[str]) -> list[str]:
    return sorted({v for v in values if values.count(v) > 1})


def _unique_sorted_names(value: tuple[str, ...], name: str) -> tuple[str, ...]:
    names = tuple(_name_as_written(v, f"{name}[]") for v in value)
    if _repeats(list(names)):
        raise ValueError(f"{name} repeats {_repeats(list(names))}")
    return tuple(sorted(names))


def _unique_sorted_ids(value: tuple[str, ...], name: str) -> tuple[str, ...]:
    ids = tuple(_identity_field(v, f"{name}[]") for v in value)
    if _repeats(list(ids)):
        raise ValueError(f"{name} repeats {_repeats(list(ids))}")
    return tuple(sorted(ids))


def _check_metrics(value: dict[str, Any] | None, name: str) -> dict[str, Any] | None:
    if value is None:
        return None
    if len(value) > SOURCE_METRICS_MAX_KEYS:
        raise ValueError(f"{name} has {len(value)} keys; at most {SOURCE_METRICS_MAX_KEYS}")
    for key, item in value.items():
        if not key.strip():
            raise ValueError(f"{name} has a blank key")
        if len(key) > SOURCE_METRICS_MAX_KEY_LENGTH:
            raise ValueError(f"{name} key {key[:20]!r}... is longer than "
                             f"{SOURCE_METRICS_MAX_KEY_LENGTH} characters")
        if isinstance(item, str) and len(item) > SOURCE_METRICS_MAX_TEXT_LENGTH:
            raise ValueError(f"{name}[{key!r}] is longer than {SOURCE_METRICS_MAX_TEXT_LENGTH} "
                             "characters")
    return dict(sorted(value.items()))


SourceMetricValue = StrictStr | StrictInt | StrictBool
"""A ``source_metrics`` value: flat, a short string (at most
:data:`SOURCE_METRICS_MAX_TEXT_LENGTH` characters), an integer or a bool (no float, no
nesting)."""


def _by_seq(value: tuple[Any, ...], name: str) -> tuple[Any, ...]:
    seqs = [row.seq for row in value]
    repeated = sorted({s for s in seqs if seqs.count(s) > 1})
    if repeated:
        raise ValueError(f"{name} repeats seq {repeated}")
    return tuple(sorted(value, key=lambda row: row.seq))


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------


_INT_TEXT = re.compile(r"-?[0-9]+")
_FLOAT_TEXT = re.compile(r"-?[0-9]+(\.[0-9]+)?([eE][-+]?[0-9]+)?")
DECIMAL_TEXT = re.compile(r"-?(0|[1-9][0-9]*)(\.[0-9]+)?")
"""Decimal text: an optional minus, digits with no leading zero, an optional fraction. No
exponent, no sign on zero's behalf, no spaces (``"0.85"``, ``"-3"``, ``"12.5"``)."""


def exact_number(value: object, where: str, reason: str, *, text: bool = False) -> Fraction:
    """The ONE number conversion growth uses (settings decimals and source scores alike): the
    exact value of ``value``, read from its decimal text, so ``0.3`` is exactly 3/10. An int or
    a :class:`~decimal.Decimal` is read as is; a float by its ``repr`` (a float whose ``repr``
    is not a plain number, such as an array library's scalar, is refused); with ``text=True``
    a :data:`DECIMAL_TEXT` string too. A bool, NaN, an infinity or anything else is refused
    with ``reason``."""
    if isinstance(value, bool):
        raise GrowthRefused(reason, f"{where} must be a number, got {value!r}")
    if isinstance(value, int):
        if not _INT_TEXT.fullmatch(repr(value)):
            raise GrowthRefused(reason, f"{where} {value!r} is not a plain integer")
        return Fraction(int(value))
    if isinstance(value, float):
        shown = repr(value)
        if not math.isfinite(value) or not _FLOAT_TEXT.fullmatch(shown):
            raise GrowthRefused(reason, f"{where} {shown} is not a finite plain number")
        return Fraction(Decimal(shown))
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise GrowthRefused(reason, f"{where} {value!r} is not finite")
        return Fraction(value)
    if text and isinstance(value, str):
        if not DECIMAL_TEXT.fullmatch(value):
            raise GrowthRefused(reason, f"{where} {value!r} is not decimal text")
        return Fraction(Decimal(value))
    raise GrowthRefused(reason, f"{where} must be a number, got {value!r}")


def decimal_text(value: object) -> str:
    """``value`` (read by :func:`exact_number`, text allowed) as :data:`DECIMAL_TEXT`: no
    exponent, no trailing zeros (``10.0`` is ``"10"``, ``0.30`` is ``"0.3"``). A value with no
    finite decimal expansion is refused (``growth_refused``)."""
    number = exact_number(value, "decimal_text", "growth_refused", text=True)
    if number == 0:
        return "0"
    denominator = number.denominator
    for prime in (2, 5):
        while denominator % prime == 0:
            denominator //= prime
    if denominator != 1:
        raise GrowthRefused("growth_refused", f"{value!r} has no finite decimal text")
    exact = Decimal(number.numerator) / Decimal(number.denominator)
    return format(exact.normalize(), "f")


def decimal_to_ppm(value: object, name: str) -> int:
    """A decimal setting in ``0..1`` with at most six places, as integer ppm, read by
    :func:`exact_number` (``0.85`` and ``0.850000`` are both 850000, ``0.3`` is 300000). A bool,
    a string, a float that is not a plain number, a value outside ``0..1`` or a seventh place
    is refused (``settings_refused``)."""
    number = exact_number(value, name, "settings_refused")
    if not 0 <= number <= 1:
        raise GrowthRefused("settings_refused", f"{name} {value!r} is not in 0..1")
    scaled = number * PPM
    if scaled.denominator != 1:
        raise GrowthRefused("settings_refused", f"{name} {value!r} has more than "
                            f"{SETTINGS_MAX_DECIMAL_PLACES} decimal places")
    return int(scaled)


class ScoreScale(BaseModel):
    """The scale of a source's own score: ``low < high``, higher is better. Each bound is read
    by :func:`exact_number` and dumped as :data:`DECIMAL_TEXT` (no float in canonical bytes)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    low: float
    high: float

    @field_validator("low", "high", mode="before")
    @classmethod
    def _bound(cls, value: object, info: Any) -> float:
        return float(exact_number(value, f"ScoreScale.{info.field_name}", "growth_refused",
                                  text=True))

    @field_serializer("low", "high")
    def _as_text(self, value: float) -> str:
        return decimal_text(value)

    @model_validator(mode="after")
    def _ordered(self) -> ScoreScale:
        if not (math.isfinite(self.low) and math.isfinite(self.high)):
            raise ValueError("ScoreScale bounds must be finite")
        if not self.low < self.high:
            raise ValueError(f"ScoreScale needs low < high (got {self.low}, {self.high})")
        return self


def source_score_ppm(value: object, scale: ScoreScale | None) -> int:
    """A raw source score as integer ppm on its declared scale:
    ``10^6 x (value - low) // (high - low)``, computed exactly by :func:`exact_number` (``0.3``
    on ``0..1`` is 300000). ``value`` may be a number or :data:`DECIMAL_TEXT`. Refuses
    (``growth_refused``) a score from a source with no scale, a value outside the scale, NaN,
    an infinity, a bool and a float that is not a plain number."""
    if scale is None:
        raise GrowthRefused("growth_refused", "a source score from a source that declares no "
                            "score scale")
    number = exact_number(value, "source score", "growth_refused", text=True)
    low = exact_number(scale.low, "ScoreScale.low", "growth_refused")
    high = exact_number(scale.high, "ScoreScale.high", "growth_refused")
    if not low <= number <= high:
        raise GrowthRefused("growth_refused", f"source score {value!r} is outside the scale "
                            f"[{decimal_text(scale.low)}, {decimal_text(scale.high)}]")
    return int(PPM * (number - low) / (high - low) // 1)


class MatchSettings(BaseModel):
    """How close a variant must be to bind to an existing master: ``threshold_ppm`` (the
    documented ``match.threshold``), the ``ranking`` whose score the threshold and the fixed
    margin compare, ``blend_weight_ppm`` (set exactly under ``blend``: the source score's share)
    and ``maker_must_agree`` (a candidate whose known makers share none with the name's makers
    is not eligible)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    threshold_ppm: Ppm
    ranking: GrowthRanking = "core"
    blend_weight_ppm: Ppm | None = None
    maker_must_agree: StrictBool

    @model_validator(mode="after")
    def _weight_iff_blend(self) -> MatchSettings:
        if (self.blend_weight_ppm is not None) != (self.ranking == "blend"):
            raise ValueError("match.blend_weight is set exactly when match.ranking is 'blend' "
                             f"(ranking {self.ranking!r})")
        return self


class AdmissionSettings(BaseModel):
    """When ``grow`` admits a new master: documents naming it, distinct genres among them and
    documents where it had the same maker, each counting this document (``0`` turns the maker
    test off)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    min_documents: StrictInt = Field(ge=1)
    min_genres: StrictInt = Field(ge=1)
    min_same_maker_documents: StrictInt = Field(ge=0)


class MasterGrowthSettings(BaseModel):
    """One type's resolved growth settings (thresholds in ppm). ``match`` is set unless ``off``;
    ``admission`` exactly under ``grow``. Read a bundle or settings-file record with
    :meth:`from_source`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    mode: GrowthMode
    match: MatchSettings | None = None
    admission: AdmissionSettings | None = None

    @model_validator(mode="after")
    def _blocks_per_mode(self) -> MasterGrowthSettings:
        if (self.match is not None) != (self.mode != "off"):
            raise ValueError(f"match is set exactly when mode is not 'off' (mode {self.mode!r})")
        if (self.admission is not None) != (self.mode == "grow"):
            raise ValueError(f"admission is set exactly when mode is 'grow' (mode {self.mode!r})")
        return self

    @classmethod
    def from_source(cls, record: object, *, where: str = "master_growth",
                    genre_record: bool = False) -> MasterGrowthSettings:
        """Read one documented record (decimal thresholds) into ppm settings. Refuses
        (``settings_refused``) an unknown key, an out-of-range value, and ``authority`` in a
        genre record (authority is per type)."""
        if not isinstance(record, Mapping):
            raise GrowthRefused("settings_refused", f"{where} must be a mapping")
        if genre_record and "authority" in record:
            raise GrowthRefused("settings_refused", f"{where} carries authority; authority is "
                                "fixed per type and a genre record cannot carry it")
        _known_keys(record, ("mode", "match", "admission"), where)
        data: dict[str, Any] = dict(record)
        match = record.get("match")
        if isinstance(match, Mapping):
            _known_keys(match, ("threshold", "ranking", "blend_weight", "maker_must_agree"),
                        f"{where}.match")
            converted: dict[str, Any] = {k: v for k, v in match.items()
                                         if k not in ("threshold", "blend_weight")}
            if "threshold" in match:
                converted["threshold_ppm"] = decimal_to_ppm(match["threshold"],
                                                            f"{where}.match.threshold")
            if "blend_weight" in match:
                converted["blend_weight_ppm"] = decimal_to_ppm(match["blend_weight"],
                                                               f"{where}.match.blend_weight")
            data["match"] = converted
        admission = record.get("admission")
        if isinstance(admission, Mapping):
            _known_keys(admission, ("min_documents", "min_genres", "min_same_maker_documents"),
                        f"{where}.admission")
        try:
            return cls.model_validate(data)
        except ValidationError as exc:
            raise GrowthRefused("settings_refused", f"{where}: {exc}") from exc


def _known_keys(record: Mapping[str, Any], known: tuple[str, ...], where: str) -> None:
    unknown = sorted(str(k) for k in record if k not in known)
    if unknown:
        raise GrowthRefused("settings_refused", f"{where} has unknown key(s) {unknown}; known: "
                            f"{list(known)}")


GROWTH_OFF = MasterGrowthSettings(mode="off")
"""The settings of a type that declares none."""


def growth_settings_types(data: object) -> dict[str, Any]:
    """The ``types`` mapping of an interim settings file (format
    :data:`GROWTH_SETTINGS_FORMAT`: ``{"format", "types": {<TYPE>: {"master_growth",
    "master_growth_by_genre"}}}``), after checking its format and top-level keys."""
    if not isinstance(data, Mapping):
        raise GrowthRefused("settings_refused", "the settings file must be a JSON object")
    _known_keys(data, ("format", "types"), "settings file")
    if data.get("format") != GROWTH_SETTINGS_FORMAT:
        raise GrowthRefused("settings_refused", f"settings file format {data.get('format')!r} "
                            f"is not {GROWTH_SETTINGS_FORMAT!r}")
    types = data.get("types")
    if not isinstance(types, Mapping):
        raise GrowthRefused("settings_refused", "settings file types must be a mapping")
    return dict(types)


def resolve_master_growth(source: Mapping[str, Any], genre: str | None, *,
                          genres_of_record: Collection[str] | None = None
                          ) -> dict[str, MasterGrowthSettings]:
    """``{type: MasterGrowthSettings}`` for one document's genre. ``source`` maps each type to
    ``{"master_growth": <record>, "master_growth_by_genre": {<genre>: <record>}}`` (the
    compiled slice: :func:`growth_settings_types` of a settings file). A genre record replaces
    the base record whole; a type with neither is ``off``. Every record is read, used or not.
    Refuses ``genre_missing`` for no genre, and ``settings_refused`` for an unknown key, an
    out-of-range value, ``authority`` in a genre record, or (when ``genres_of_record`` is
    given) a genre key that is not of record. The ONE resolution rule.

    ``genres_of_record`` is optional only because this package holds no genre list: the engine
    always passes it, so a genre key that is not of record never resolves silently."""
    if genre is None or not str(genre).strip():
        raise GrowthRefused("genre_missing", "a document under growth needs its genre")
    if not isinstance(source, Mapping):
        raise GrowthRefused("settings_refused", "growth settings must map type -> block")
    out: dict[str, MasterGrowthSettings] = {}
    for type_name in sorted(source):
        block = source[type_name]
        where = f"types.{type_name}"
        if not str(type_name).strip():
            raise GrowthRefused("settings_refused", "a blank entity type")
        if not isinstance(block, Mapping):
            raise GrowthRefused("settings_refused", f"{where} must be a mapping")
        _known_keys(block, ("master_growth", "master_growth_by_genre"), where)
        base = block.get("master_growth")
        settings = (GROWTH_OFF if base is None
                    else MasterGrowthSettings.from_source(base, where=f"{where}.master_growth"))
        by_genre = block.get("master_growth_by_genre") or {}
        if not isinstance(by_genre, Mapping):
            raise GrowthRefused("settings_refused", f"{where}.master_growth_by_genre must be a "
                                "mapping")
        for key in sorted(by_genre):
            if not str(key).strip():
                raise GrowthRefused("settings_refused", f"{where}: a blank genre key")
            if genres_of_record is not None and key not in genres_of_record:
                raise GrowthRefused("settings_refused", f"{where}.master_growth_by_genre: "
                                    f"{key!r} is not a genre id of record")
            record = MasterGrowthSettings.from_source(
                by_genre[key], where=f"{where}.master_growth_by_genre.{key}", genre_record=True)
            if key == genre:
                settings = record
        out[str(type_name)] = settings
    return out


def master_growth_settings_hash(settings: MasterGrowthSettings) -> str:
    """Full SHA-256 of the canonical ppm JSON of one type's resolved settings (``None`` fields
    dropped). ``0.85`` and ``0.850000`` give one hash. The ONE rule."""
    return sha256_hex(settings.model_dump(mode="json", exclude_none=True))


# ---------------------------------------------------------------------------
# The type family
# ---------------------------------------------------------------------------


def type_family_of(compiled_artifact: Mapping[str, Any], entity_type: str) -> str:
    """The type's family: its one parent in the compiled artifact's
    ``ontology.children_by_parent`` (a parent that lists itself is its own family). A type with
    no parent, or with more than one, is refused (``growth_refused``). Core and every source
    call this; nothing else names a family."""
    ontology = compiled_artifact.get("ontology") if isinstance(compiled_artifact, Mapping) else None
    tiers = ontology.get("children_by_parent") if isinstance(ontology, Mapping) else None
    if not isinstance(tiers, Mapping):
        raise GrowthRefused("growth_refused", "the compiled artifact has no "
                            "ontology.children_by_parent")
    for parent, kids in tiers.items():
        if not isinstance(kids, list | tuple) or not all(isinstance(k, str) for k in kids):
            raise GrowthRefused("growth_refused", f"ontology.children_by_parent[{parent!r}] is "
                                "not a list of type names")
    parents = sorted(str(p) for p, kids in tiers.items() if entity_type in kids)
    if len(parents) != 1:
        raise GrowthRefused("growth_refused", f"type {entity_type!r} has "
                            f"{'no parent' if not parents else f'parents {parents}'} in "
                            "ontology.children_by_parent; its family is not defined")
    return parents[0]


# ---------------------------------------------------------------------------
# The master state during a load
# ---------------------------------------------------------------------------


class MasterStateRef(BaseModel):
    """The master state an entity was decided against: the base snapshot the load binds
    with (never ``@current``; it does not move during the load) plus the source's growth log
    position and chain head. The log carries every op (writes, held rows, maker observations),
    so two different states never share one ref. Position 0 = nothing logged yet; the head is
    set exactly when the position is above 0."""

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
    """One entry of a source's growth log: its op, its position (from 1) and the chain head at
    that position (the source's definition of a line's hash). Used by the source's own log
    rows; a decision names no log entry."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    op: GrowthLogOp
    position: StrictInt = Field(ge=1)
    line_sha256: str

    @field_validator("line_sha256")
    @classmethod
    def _line(cls, value: str) -> str:
        return _hash_field(value, "GrowthLogEntryRef.line_sha256")


# ---------------------------------------------------------------------------
# The candidate set (source -> binder)
# ---------------------------------------------------------------------------


class MakerCount(BaseModel):
    """Documents in which a held name had this maker."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    maker_id: str
    documents: StrictInt = Field(ge=1)

    @field_validator("maker_id")
    @classmethod
    def _maker(cls, value: str) -> str:
        return _identity_field(value, "MakerCount.maker_id")


class HeldEvidence(BaseModel):
    """The holding-list counts for one would-be grown master, from **prior** documents only
    (the document being bound never counts itself): documents naming it, their distinct genres
    (sorted) and, per maker, the documents where it had that maker (sorted by ``maker_id``)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    would_be_id: str
    documents: StrictInt = Field(ge=0)
    genres: tuple[str, ...] = ()
    maker_documents: tuple[MakerCount, ...] = ()

    @field_validator("would_be_id")
    @classmethod
    def _id(cls, value: str) -> str:
        return _identity_field(value, "HeldEvidence.would_be_id")

    @field_validator("genres")
    @classmethod
    def _genres(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _unique_sorted_ids(value, "HeldEvidence.genres")

    @field_validator("maker_documents")
    @classmethod
    def _makers(cls, value: tuple[MakerCount, ...]) -> tuple[MakerCount, ...]:
        if _repeats([m.maker_id for m in value]):
            raise ValueError(f"HeldEvidence.maker_documents repeats "
                             f"{_repeats([m.maker_id for m in value])}")
        return tuple(sorted(value, key=lambda m: m.maker_id))

    @model_validator(mode="after")
    def _counts_fit(self) -> HeldEvidence:
        if len(self.genres) > self.documents:
            raise ValueError(f"HeldEvidence: {len(self.genres)} genres from {self.documents} "
                             "documents")
        over = [m.maker_id for m in self.maker_documents if m.documents > self.documents]
        if over:
            raise ValueError(f"HeldEvidence: maker(s) {over} counted in more documents than "
                             f"{self.documents}")
        return self


class GrowthCandidate(BaseModel):
    """One master a candidate source returned for an entity.

    ``search_rank`` is its place in the source's order (:func:`candidate_order_key`);
    ``search_score_ppm`` (the source's own search score times 10^6, unbounded above) orders and
    cuts only. ``search_hits`` (selects that hit it) and ``makers`` (sorted unique, from the
    source's maker index) are ``None`` when the source does not supply them. A source that
    declares a :class:`ScoreScale` may give ``source_score``, its RAW score as
    :data:`DECIMAL_TEXT`, with ``source_score_ppm``, the decision-usable score
    :func:`source_score_ppm` makes of it: the two are set together, and the candidate set
    checks them against its ``score_scale``. ``source_metrics`` (flat, at most 16 keys, each
    an integer, a bool or a short string) is recorded only and never enters a decision's id.
    ``grown_aliases`` were grown onto the master by earlier documents; ``origin`` is ``grown``
    for a master an earlier document created. The exact step runs over ``canonical_name``,
    ``aliases`` and ``grown_aliases``."""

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
    search_hits: StrictInt | None = Field(default=None, ge=0)
    makers: tuple[str, ...] | None = None
    source_score_ppm: Ppm | None = None
    source_metrics: dict[str, SourceMetricValue] | None = None
    source_score: StrictStr | None = Field(
        default=None, description="The source's raw score on its declared scale, as decimal "
        "text; set exactly when source_score_ppm is.")

    @field_validator("master_id", "entity_type", "type_family")
    @classmethod
    def _identity(cls, value: str, info: Any) -> str:
        return _identity_field(value, f"GrowthCandidate.{info.field_name}")

    @field_validator("source_score")
    @classmethod
    def _raw_score(cls, value: str | None) -> str | None:
        if value is not None and not DECIMAL_TEXT.fullmatch(value):
            raise ValueError(f"GrowthCandidate.source_score {value!r} is not decimal text")
        return value

    @field_validator("canonical_name")
    @classmethod
    def _canonical(cls, value: str) -> str:
        return _name_as_written(value, "GrowthCandidate.canonical_name")

    @field_validator("aliases", "grown_aliases")
    @classmethod
    def _aliases(cls, value: tuple[str, ...], info: Any) -> tuple[str, ...]:
        return _unique_sorted_names(value, f"GrowthCandidate.{info.field_name}")

    @field_validator("makers")
    @classmethod
    def _makers(cls, value: tuple[str, ...] | None) -> tuple[str, ...] | None:
        return None if value is None else _unique_sorted_ids(value, "GrowthCandidate.makers")

    @field_validator("source_metrics")
    @classmethod
    def _metrics(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        return _check_metrics(value, "GrowthCandidate.source_metrics")

    @model_validator(mode="after")
    def _rows(self) -> GrowthCandidate:
        both = sorted(set(self.aliases) & set(self.grown_aliases))
        if both:
            raise ValueError(f"GrowthCandidate {self.master_id!r}: {both} are both snapshot and "
                             "grown aliases")
        if self.origin == "document":
            raise ValueError(f"GrowthCandidate {self.master_id!r}: origin 'document' is core's "
                             "(a master admitted earlier in the same document); a source never "
                             "offers it")
        if (self.source_score is None) != (self.source_score_ppm is None):
            raise ValueError(f"GrowthCandidate {self.master_id!r}: source_score (raw) and "
                             "source_score_ppm are set together")
        return self

    @property
    def names(self) -> frozenset[str]:
        """Every name the exact step compares against (as written)."""
        return frozenset((self.canonical_name, *self.aliases, *self.grown_aliases))


def candidate_order_key(candidate: GrowthCandidate) -> tuple[int, int, str]:
    """The ONE candidate order: search score descending, then ``search_hits`` descending, then
    ``master_id``. A score or hit count a source does not supply sorts after every supplied
    one."""
    score = -1 if candidate.search_score_ppm is None else candidate.search_score_ppm
    hits = -1 if candidate.search_hits is None else candidate.search_hits
    return (-score, -hits, candidate.master_id)


def rank_candidates(candidates: Collection[GrowthCandidate]) -> tuple[GrowthCandidate, ...]:
    """``candidates`` in :func:`candidate_order_key` order with ``search_rank`` set to 1..n.
    Refuses ``candidate_overflow`` above :data:`GROWTH_CANDIDATE_CEILING` (never cuts)."""
    if len(candidates) > GROWTH_CANDIDATE_CEILING:
        raise GrowthRefused("candidate_overflow", f"{len(candidates)} candidates; the ceiling "
                            f"is {GROWTH_CANDIDATE_CEILING}")
    ordered = sorted(candidates, key=candidate_order_key)
    return tuple(c.model_copy(update={"search_rank": i + 1}) for i, c in enumerate(ordered))


class GrowthCandidateSet(BaseModel):
    """What a candidate source hands the binder for one offered entity: the entity (name as
    written, type, family), the master state the search ran against, the candidates in
    :func:`candidate_order_key` order with ``search_rank`` 1..n, and the holding-list counts of
    its would-be grown master (``held``; ``None`` = never held, or a source that keeps no
    holding list). A master appears once; every candidate is of ``type_family``; at most
    :data:`GROWTH_CANDIDATE_CEILING` candidates. No candidates is a legal input.
    ``score_scale`` is the source's declared scale (``CandidateSourceInfo.score_scale``): a
    candidate with a source score needs it, and its ``source_score_ppm`` must be
    :func:`source_score_ppm` of its raw ``source_score`` on it."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    format_version: Literal[2] = MASTER_GROWTH_FORMAT_VERSION
    doc_id: str
    entity_id: str
    name: str = Field(description="The entity's name as written (NFC).")
    entity_type: str
    type_family: str
    master_before: MasterStateRef
    candidates: tuple[GrowthCandidate, ...] = ()
    held: HeldEvidence | None = None
    score_scale: ScoreScale | None = None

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
        if len(value) > GROWTH_CANDIDATE_CEILING:
            raise ValueError(f"GrowthCandidateSet holds {len(value)} candidates; the ceiling is "
                             f"{GROWTH_CANDIDATE_CEILING} (candidate_overflow: refuse, never cut)")
        duplicates = _repeats([c.master_id for c in value])
        if duplicates:
            raise ValueError(f"GrowthCandidateSet.candidates repeats master(s) {duplicates}")
        ordered = tuple(sorted(value, key=candidate_order_key))
        ranks = [c.search_rank for c in ordered]
        if ranks != list(range(1, len(ordered) + 1)):
            raise ValueError(f"GrowthCandidateSet.candidates ranks {ranks} do not run 1..n in "
                             "candidate order (score desc, hits desc, master_id)")
        return ordered

    @model_validator(mode="after")
    def _same_family(self) -> GrowthCandidateSet:
        outside = sorted(c.master_id for c in self.candidates
                         if c.type_family != self.type_family)
        if outside:
            raise ValueError(f"GrowthCandidateSet: candidate(s) {outside} are outside type "
                             f"family {self.type_family!r}")
        if self.held is not None:
            want = grown_master_id(GROWN_AUTHORITY, self.type_family, self.name)
            if self.held.would_be_id != want:
                raise ValueError(f"GrowthCandidateSet.held.would_be_id "
                                 f"{self.held.would_be_id!r} is not the grown id of the name "
                                 f"({want!r})")
        for c in self.candidates:
            if c.source_score is None:
                continue
            if self.score_scale is None:
                raise ValueError(f"GrowthCandidateSet: candidate {c.master_id!r} carries a source "
                                 "score but the set declares no score_scale")
            try:
                want_ppm = source_score_ppm(c.source_score, self.score_scale)
            except GrowthRefused as exc:
                raise ValueError(f"GrowthCandidateSet: candidate {c.master_id!r}: {exc}") from exc
            if c.source_score_ppm != want_ppm:
                raise ValueError(f"GrowthCandidateSet: candidate {c.master_id!r} has "
                                 f"source_score_ppm {c.source_score_ppm}, but its raw score "
                                 f"{c.source_score} on the declared scale is {want_ppm}")
        return self

    @property
    def would_be_id(self) -> str:
        """The id a master grown from this name would get."""
        return grown_master_id(GROWN_AUTHORITY, self.type_family, self.name)


class GrowthInput(BaseModel):
    """The growth input of one binder call (format :data:`GROWTH_INPUT_FORMAT`): the document,
    its genre of record and one candidate set per offered entity, keyed by entity id (stored
    sorted by key). Every set names this document and one ``master_before``.

    ``genre`` is required: a missing or blank genre is a plain validation error here, which
    the caller reports as ``genre_missing`` (:func:`resolve_master_growth` raises that name
    itself)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    format: Literal["kgspin-core-growth-input/1"] = GROWTH_INPUT_FORMAT
    doc_id: str
    genre: str
    entities: dict[str, GrowthCandidateSet] = Field(default_factory=dict)

    @field_validator("doc_id", "genre")
    @classmethod
    def _identity(cls, value: str, info: Any) -> str:
        return _identity_field(value, f"GrowthInput.{info.field_name}")

    @field_validator("entities")
    @classmethod
    def _sorted(cls, value: dict[str, GrowthCandidateSet]) -> dict[str, GrowthCandidateSet]:
        return dict(sorted(value.items()))

    @model_validator(mode="after")
    def _sets_agree(self) -> GrowthInput:
        problems = [f"key {k!r} holds the set of entity {s.entity_id!r}"
                    for k, s in self.entities.items() if s.entity_id != k]
        problems += [f"set {k!r} names document {s.doc_id!r}"
                     for k, s in self.entities.items() if s.doc_id != self.doc_id]
        if len({s.master_before for s in self.entities.values()}) > 1:
            problems.append("the sets name more than one master_before")
        if problems:
            raise ValueError("GrowthInput: " + "; ".join(sorted(problems)))
        return self


# ---------------------------------------------------------------------------
# The decision record (binder -> source)
# ---------------------------------------------------------------------------


class CandidateScore(BaseModel):
    """One candidate as the binder scored it, in parts per million: core's
    ``score_ppm`` (``(token_overlap_ppm + edit_similarity_ppm) // 2``, best over the
    candidate's names; ``matched_name`` is that name), the source's ``source_score_ppm`` when
    supplied, and ``used_ppm``, the score the decision's ranking compared. ``search_rank`` is
    the candidate's place in its set (``None`` for a master admitted earlier in the document);
    ``source_metrics`` is recorded only and left out of the decision's id."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    master_id: str
    origin: CandidateOrigin
    matched_name: str
    token_overlap_ppm: Ppm
    edit_similarity_ppm: Ppm
    score_ppm: Ppm
    source_score_ppm: Ppm | None = None
    used_ppm: Ppm
    search_rank: StrictInt | None = Field(default=None, ge=1)
    source_metrics: dict[str, SourceMetricValue] | None = None

    @field_validator("master_id")
    @classmethod
    def _master(cls, value: str) -> str:
        return _identity_field(value, "CandidateScore.master_id")

    @field_validator("matched_name")
    @classmethod
    def _matched(cls, value: str) -> str:
        return _name_as_written(value, "CandidateScore.matched_name")

    @field_validator("source_metrics")
    @classmethod
    def _metrics(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        return _check_metrics(value, "CandidateScore.source_metrics")

    @model_validator(mode="after")
    def _rank_iff_offered(self) -> CandidateScore:
        if (self.search_rank is None) != (self.origin == "document"):
            raise ValueError(f"CandidateScore {self.master_id!r}: search_rank is unset exactly "
                             "for a master admitted earlier in the document (origin 'document')")
        parts = (self.token_overlap_ppm + self.edit_similarity_ppm) // 2
        if self.score_ppm != parts:
            raise ValueError(f"CandidateScore {self.master_id!r}: score_ppm {self.score_ppm} is "
                             f"not (token_overlap_ppm + edit_similarity_ppm) // 2 = {parts}")
        return self


class AdmissionTest(BaseModel):
    """One admission or hold test as decided: ``passed`` is ``observed >= required``."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    test: AdmissionTestName
    required: StrictInt = Field(ge=0)
    observed: StrictInt = Field(ge=0)
    passed: StrictBool

    @model_validator(mode="after")
    def _passed_is_derived(self) -> AdmissionTest:
        if self.passed != (self.observed >= self.required):
            raise ValueError(f"AdmissionTest {self.test}: passed must be observed >= required "
                             f"({self.observed} >= {self.required})")
        return self


class _GrowthDecisionBody(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    format_version: Literal[2] = MASTER_GROWTH_FORMAT_VERSION
    doc_id: str
    entity_id: str
    seq: StrictInt = Field(ge=1, description="1-based, in entity-id order among due entities.")
    name: str = Field(description="The entity's name as written (NFC).")
    entity_type: str
    type_family: str
    genre: str
    mode: GrowthMode
    step: GrowthStep
    state: BindingState
    op: GrowthEditOp | None = None
    makers: tuple[str, ...] = Field(default=(), description="Sorted unique ladder-time ids.")
    candidates: tuple[CandidateScore, ...] = Field(
        default=(), description="Stored sorted by (-used_ppm, master_id), masters unique.")
    ranking_used: RankingUsed
    tests: tuple[AdmissionTest, ...] = Field(default=(), description="Sorted by test name.")
    settings_hash: str
    master_before: MasterStateRef
    resulting_id: str = Field(
        description="The master id when bound; else the entity's provisional id.")
    reason: GrowthReason

    @model_validator(mode="before")
    @classmethod
    def _gate_format(cls, data: object) -> object:
        return _gate(data)

    @field_validator("doc_id", "entity_id", "entity_type", "type_family", "genre",
                     "resulting_id")
    @classmethod
    def _identity(cls, value: str, info: Any) -> str:
        return _identity_field(value, f"GrowthDecision.{info.field_name}")

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _name_as_written(value, "GrowthDecision.name")

    @field_validator("makers")
    @classmethod
    def _makers(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _unique_sorted_ids(value, "GrowthDecision.makers")

    @field_validator("settings_hash")
    @classmethod
    def _settings_hash(cls, value: str) -> str:
        return _hash_field(value, "GrowthDecision.settings_hash")

    @field_validator("candidates")
    @classmethod
    def _score_order(cls, value: tuple[CandidateScore, ...]) -> tuple[CandidateScore, ...]:
        duplicates = _repeats([c.master_id for c in value])
        if duplicates:
            raise ValueError(f"GrowthDecision.candidates repeats master(s) {duplicates}")
        return tuple(sorted(value, key=lambda c: (-c.used_ppm, c.master_id)))

    @field_validator("tests")
    @classmethod
    def _tests(cls, value: tuple[AdmissionTest, ...]) -> tuple[AdmissionTest, ...]:
        if _repeats([t.test for t in value]):
            raise ValueError(f"GrowthDecision.tests repeats {_repeats([t.test for t in value])}")
        return tuple(sorted(value, key=lambda t: t.test))

    @model_validator(mode="after")
    def _step_invariants(self) -> _GrowthDecisionBody:
        problems = self._problems()
        if problems:
            raise ValueError(f"GrowthDecision ({self.step}, {self.reason}): " + "; ".join(problems))
        return self

    def _problems(self) -> list[str]:
        step, state, reason = self.step, self.state, self.reason
        ids = {c.master_id for c in self.candidates}
        problems: list[str] = []
        if self.mode == "off":
            problems.append("mode 'off' decides nothing")
        want_op = GROWTH_STEP_OPS.get(step) if self.mode == "grow" else None
        if self.op != want_op:
            problems.append(f"op is {want_op!r} for step {step!r} under {self.mode!r}")
        if step == "admitted" and self.mode != "grow":
            problems.append("only 'grow' admits")
        if step != "none" and reason != step:
            problems.append(f"step {step!r} records reason {step!r}")
        if step == "none" and reason in GROWTH_STEPS:
            problems.append(f"step 'none' cannot record reason {reason!r}")
        if (step != "none") != (state == BOUND):
            problems.append(f"steps 1 to 3 bind and step 'none' does not (state {state!r})")
        if (reason in AMBIGUOUS_REASONS) != (state == AMBIGUOUS):
            problems.append(f"reasons {list(AMBIGUOUS_REASONS)} and only they are ambiguous")
        if state == AMBIGUOUS and not self.candidates:
            problems.append("an ambiguous decision records its candidates")
        if reason in ("snap_only",) and self.mode != "snap_only":
            problems.append("reason 'snap_only' needs mode 'snap_only'")
        if reason == "admission_refused" and self.mode != "grow":
            problems.append("reason 'admission_refused' needs mode 'grow'")
        if reason == "below_margin" and (
                len(self.candidates) < 2
                or self.candidates[0].used_ppm - self.candidates[1].used_ppm >= MATCH_MARGIN_PPM):
            problems.append(f"reason 'below_margin' needs two candidates less than "
                            f"{MATCH_MARGIN_PPM} ppm apart")
        problems += self._test_problems()
        problems += self._ranking_problems()
        if step == "exact_alias":
            bound = [c for c in self.candidates if c.master_id == self.resulting_id]
            if not bound:
                problems.append("an exact_alias decision binds one of its candidates")
            elif raw_name_of(bound[0].matched_name) != raw_name_of(self.name):
                problems.append("an exact_alias decision binds a candidate whose matched_name "
                                "equals the name under raw_name_of")
        if step == "fuzzy_alias":
            top = self.candidates[0] if self.candidates else None
            if top is None or top.master_id != self.resulting_id:
                problems.append("a fuzzy_alias decision binds its top-scored candidate")
            if (len(self.candidates) > 1
                    and self.candidates[1].used_ppm == self.candidates[0].used_ppm):
                problems.append("a tie on score is ambiguous, never fuzzy_alias")
            elif (len(self.candidates) > 1 and self.candidates[0].used_ppm
                    - self.candidates[1].used_ppm < MATCH_MARGIN_PPM):
                problems.append(f"a fuzzy_alias top leads the second by at least "
                                f"{MATCH_MARGIN_PPM} ppm")
        if step == "admitted":
            want = grown_master_id(GROWN_AUTHORITY, self.type_family, self.name)
            if self.resulting_id != want:
                problems.append(f"an admitted decision creates the grown id of its name {want!r}")
            if self.resulting_id in ids:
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
        return problems

    def _test_problems(self) -> list[str]:
        names = {t.test for t in self.tests}
        problems: list[str] = []
        if self.tests and self.reason not in TESTED_REASONS:
            problems.append(f"only reasons {list(TESTED_REASONS)} record tests")
        if self.reason == "admitted" and (
            not set(ADMISSION_TESTS) <= names or not all(t.passed for t in self.tests)
        ):
            problems.append("an admitted decision records the three admission tests, all "
                            "passed")
        if self.reason == "admission_refused" and not self.tests:
            problems.append("an admission_refused decision records the tests it ran")
        if self.reason == "admission_held":
            hold = [t for t in self.tests if t.test == HOLD_TEST]
            if not hold or not hold[0].passed:
                problems.append("a held decision records the hold test, passed")
        return problems

    def _ranking_problems(self) -> list[str]:
        problems: list[str] = []
        if self.ranking_used == "core_fallback" and all(
                c.source_score_ppm is not None for c in self.candidates):
            problems.append("'core_fallback' is recorded only when a candidate lacks a source "
                            "score")
        for c in self.candidates:
            src = c.source_score_ppm
            if self.ranking_used in ("core", "core_fallback"):
                ok = c.used_ppm == c.score_ppm
            elif self.ranking_used == "source":
                ok = src is not None and c.used_ppm == src
            else:
                ok = src is not None and min(src, c.score_ppm) <= c.used_ppm <= max(
                    src, c.score_ppm)
            if not ok:
                problems.append(f"candidate {c.master_id!r}: used_ppm is not the "
                                f"{self.ranking_used!r} score")
        return problems

    @property
    def rule(self) -> str | None:
        """The :data:`~kgspin_interface.master_binding.BindingRule` the binding records."""
        return GROWTH_STEP_RULES.get(self.step) if self.state == BOUND else None


class GrowthDecision(_GrowthDecisionBody):
    """The record of one *due* entity in one binder call (an offered entity the curated ladder
    left unbound), whichever step fired. ``decision_id`` is :func:`growth_decision_id`; build
    one with :meth:`seal`.

    Invariants (validated): ``op`` is :data:`GROWTH_STEP_OPS` of the step under ``grow`` and
    ``None`` under ``snap_only``; only ``grow`` admits; steps 1 to 3 bind with their own reason
    and step ``none`` does not; the ambiguous reasons and only they leave ``ambiguous``; an
    exact alias binds one of its candidates, a fuzzy alias its top candidate and never a tie;
    an admitted master has the grown id of its name; ``used_ppm`` is the score ``ranking_used``
    names; admitted and held decisions record their tests; the resulting id is a master id
    when bound and the provisional id otherwise. Also: an exact alias's bound candidate matched
    on a name equal to the entity's under ``raw_name_of``; a fuzzy alias leads the second
    candidate by at least :data:`MATCH_MARGIN_PPM` and ``below_margin`` records two candidates
    closer than that; ``admission_refused`` records its tests;
    ``core_fallback`` is recorded only when some candidate lacks a source score.

    Candidates are stored by the decision's own score (``-used_ppm``, then ``master_id``); the
    source's order (score, hits, id) stays in each candidate's ``search_rank``."""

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


def _decision_id_payload(decision: _GrowthDecisionBody) -> dict[str, Any]:
    payload = _id_payload(decision, DECISION_ID_EXCLUDED_FIELDS)
    for candidate in payload.get("candidates", ()):
        for key in DECISION_ID_EXCLUDED_CANDIDATE_FIELDS:
            candidate.pop(key, None)
    return payload


def growth_decision_id(decision: _GrowthDecisionBody) -> str:
    """Full SHA-256 of the canonical decision without ``decision_id``, without ``None`` fields
    and without each candidate's ``source_metrics``
    (:data:`DECISION_ID_EXCLUDED_CANDIDATE_FIELDS`: an outside reading that drifts does not
    change an identical decision's id; the readings stay in the record). The ONE rule."""
    return sha256_hex(_decision_id_payload(decision))


# ---------------------------------------------------------------------------
# The output block of one call (binder -> source)
# ---------------------------------------------------------------------------


class GrowthWrite(BaseModel):
    """One write: an alias grown onto ``master_id`` (``alias.grow``) or a new master
    (``master.create``, whose id is the grown id of ``name`` under :data:`GROWN_AUTHORITY`).

    ``authority`` is the authority of record of the master written: :data:`GROWN_AUTHORITY`
    for a create, and for an alias the target master's own authority (:data:`GROWN_AUTHORITY`
    exactly when the target is a grown master, whose id starts ``grown:``). ``type_family`` is
    the target master's family; a store refuses an alias whose family is not its row's."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    op: GrowthEditOp
    master_id: str
    name: str
    entity_type: str
    type_family: str
    authority: str
    makers: tuple[str, ...] = ()
    decision_id: str
    seq: StrictInt = Field(ge=1)

    @field_validator("master_id", "entity_type", "type_family", "authority")
    @classmethod
    def _identity(cls, value: str, info: Any) -> str:
        return _identity_field(value, f"GrowthWrite.{info.field_name}")

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _name_as_written(value, "GrowthWrite.name")

    @field_validator("makers")
    @classmethod
    def _makers(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _unique_sorted_ids(value, "GrowthWrite.makers")

    @field_validator("decision_id")
    @classmethod
    def _decision(cls, value: str) -> str:
        return _hash_field(value, "GrowthWrite.decision_id")

    @model_validator(mode="after")
    def _create_id_rule(self) -> GrowthWrite:
        if self.op == MASTER_CREATE_OP:
            if self.authority != GROWN_AUTHORITY:
                raise ValueError(f"master.create has authority {GROWN_AUTHORITY!r}, got "
                                 f"{self.authority!r}")
            want = grown_master_id(GROWN_AUTHORITY, self.type_family, self.name)
            if self.master_id != want:
                raise ValueError(f"master.create master_id {self.master_id!r} is not the grown "
                                 f"id of its name ({want!r})")
        elif (self.authority == GROWN_AUTHORITY) != self.master_id.startswith(
                f"{GROWN_AUTHORITY}:"):
            raise ValueError(f"alias.grow carries its target master's authority: "
                             f"{GROWN_AUTHORITY!r} exactly for a grown master (got "
                             f"{self.authority!r} for {self.master_id!r})")
        return self


class HeldRow(BaseModel):
    """One held name: evidence toward admitting ``would_be_id`` (the grown id of ``name``) in a
    later document."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    would_be_id: str
    doc_id: str
    entity_id: str
    name: str
    entity_type: str
    type_family: str
    genre: str
    makers: tuple[str, ...] = ()
    decision_id: str
    seq: StrictInt = Field(ge=1)

    @field_validator("would_be_id", "doc_id", "entity_id", "entity_type", "type_family",
                     "genre")
    @classmethod
    def _identity(cls, value: str, info: Any) -> str:
        return _identity_field(value, f"HeldRow.{info.field_name}")

    @field_validator("name")
    @classmethod
    def _name(cls, value: str) -> str:
        return _name_as_written(value, "HeldRow.name")

    @field_validator("makers")
    @classmethod
    def _makers(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _unique_sorted_ids(value, "HeldRow.makers")

    @field_validator("decision_id")
    @classmethod
    def _decision(cls, value: str) -> str:
        return _hash_field(value, "HeldRow.decision_id")

    @model_validator(mode="after")
    def _id_rule(self) -> HeldRow:
        want = grown_master_id(GROWN_AUTHORITY, self.type_family, self.name)
        if self.would_be_id != want:
            raise ValueError(f"HeldRow.would_be_id {self.would_be_id!r} is not the grown id of "
                             f"its name ({want!r})")
        return self


class MakerObservation(BaseModel):
    """The makers an exact or fuzzy alias decision saw for ``master_id`` (for the source's
    per-master maker index)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    master_id: str
    makers: tuple[str, ...] = Field(min_length=1)
    decision_id: str
    seq: StrictInt = Field(ge=1)

    @field_validator("master_id")
    @classmethod
    def _master(cls, value: str) -> str:
        return _identity_field(value, "MakerObservation.master_id")

    @field_validator("makers")
    @classmethod
    def _makers(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        return _unique_sorted_ids(value, "MakerObservation.makers")

    @field_validator("decision_id")
    @classmethod
    def _decision(cls, value: str) -> str:
        return _hash_field(value, "MakerObservation.decision_id")


class GrowthOutput(BaseModel):
    """The output block of one binder call (format :data:`GROWTH_OUTPUT_FORMAT`): where the
    settings came from (``artifact`` or ``file:<sha256>``), the source the call ran through
    (its name, when a source ran it), and the three lists a source appends to its growth log,
    each in ``seq`` order. A held row and a write never share a decision; a ``master.create``
    carries its own makers and gets no observation; held rows all name one document."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    format: Literal["kgspin-core-growth-output/1"] = GROWTH_OUTPUT_FORMAT
    settings_source: str
    source: str | None = None
    writes: tuple[GrowthWrite, ...] = ()
    held: tuple[HeldRow, ...] = ()
    observations: tuple[MakerObservation, ...] = ()

    @field_validator("settings_source")
    @classmethod
    def _settings_source(cls, value: str) -> str:
        if value != "artifact" and not (value.startswith("file:")
                                        and _hash_field(value[5:], "settings_source")):
            raise ValueError(f"GrowthOutput.settings_source {value!r} is 'artifact' or "
                             "'file:<sha256>'")
        return value

    @field_validator("source")
    @classmethod
    def _source(cls, value: str | None) -> str | None:
        return None if value is None else _identity_field(value, "GrowthOutput.source")

    @field_validator("writes", "held", "observations")
    @classmethod
    def _seq_order(cls, value: tuple[Any, ...], info: Any) -> tuple[Any, ...]:
        return _by_seq(value, f"GrowthOutput.{info.field_name}")

    @model_validator(mode="after")
    def _lists_agree(self) -> GrowthOutput:
        problems: list[str] = []
        both = sorted({w.seq for w in self.writes} & {h.seq for h in self.held})
        if both:
            problems.append(f"seq {both} is both a write and a held row")
        creates = {w.seq for w in self.writes if w.op == MASTER_CREATE_OP}
        observed = sorted(creates & {o.seq for o in self.observations})
        if observed:
            problems.append(f"seq {observed} is a master.create and an observation")
        if len({h.doc_id for h in self.held}) > 1:
            problems.append("held rows name more than one document")
        if problems:
            raise ValueError("GrowthOutput: " + "; ".join(problems))
        return self

    def log_ops(self) -> list[tuple[str, BaseModel]]:
        """The ops a source appends, in order: by ``seq``, then write, held row, observation."""
        rows: list[tuple[int, int, str, BaseModel]] = [
            *((w.seq, 0, w.op, w) for w in self.writes),
            *((h.seq, 1, HELD_OP, h) for h in self.held),
            *((o.seq, 2, MAKER_OBSERVE_OP, o) for o in self.observations)]
        return [(op, row) for _, _, op, row in sorted(rows, key=lambda r: (r[0], r[1]))]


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
    """The id of a grown master: ``<authority>:<sha256>``, the full SHA-256 of the canonical
    JSON of :func:`grown_master_id_payload`. **No base snapshot is in the hash**, so a frozen
    reload and a re-growth from another base give the same id for the same name. Core mints it
    in the decision (``resulting_id``); a source stores what the output block names and never
    mints. The ONE rule."""
    return f"{authority}:{sha256_hex(grown_master_id_payload(authority, type_family, name))}"


# ---------------------------------------------------------------------------
# Cross-checks (validation only)
# ---------------------------------------------------------------------------


def growth_decision_input_conflict(decision: GrowthDecision,
                                   candidate_set: GrowthCandidateSet) -> str | None:
    """Why ``decision`` is not a decision over ``candidate_set``, or ``None``: the same
    document, entity, name, type, family and master state before, and only candidates of the
    set or masters admitted earlier in the same document (origin ``document``)."""
    for name in ("doc_id", "entity_id", "name", "entity_type", "type_family", "master_before"):
        if getattr(decision, name) != getattr(candidate_set, name):
            return (f"decision {name} {getattr(decision, name)!r} != candidate set "
                    f"{getattr(candidate_set, name)!r}")
    offered = {c.master_id for c in candidate_set.candidates}
    unknown = sorted({c.master_id for c in decision.candidates
                      if c.origin != "document"} - offered)
    if unknown:
        return f"decision scores master(s) {unknown} the candidate set did not offer"
    return None


__all__ = [
    "ADMISSION_TESTS",
    "ADMISSION_TEST_NAMES",
    "ALIAS_GROW_OP",
    "AMBIGUOUS_REASONS",
    "AdmissionSettings",
    "AdmissionTest",
    "AdmissionTestName",
    "CANDIDATE_ORIGINS",
    "CandidateOrigin",
    "CandidateScore",
    "DECISION_ID_EXCLUDED_CANDIDATE_FIELDS",
    "DECISION_ID_EXCLUDED_FIELDS",
    "DECIMAL_TEXT",
    "GROWN_ALIAS_KIND",
    "GROWN_AUTHORITY",
    "GROWTH_CANDIDATE_CEILING",
    "GROWTH_EDIT_OPS",
    "GROWTH_INPUT_FORMAT",
    "GROWTH_LOG_OPS",
    "GROWTH_MODES",
    "GROWTH_OFF",
    "GROWTH_OUTPUT_FORMAT",
    "GROWTH_RANKINGS",
    "GROWTH_REASONS",
    "GROWTH_REFUSAL_REASONS",
    "GROWTH_SETTINGS_FORMAT",
    "GROWTH_STEPS",
    "GROWTH_STEP_OPS",
    "GROWTH_STEP_RULES",
    "GrowthCandidate",
    "GrowthCandidateSet",
    "GrowthDecision",
    "GrowthEditOp",
    "GrowthInput",
    "GrowthLogEntryRef",
    "GrowthLogOp",
    "GrowthMode",
    "GrowthOutcome",
    "GrowthOutput",
    "GrowthRanking",
    "GrowthReason",
    "GrowthRefusalReason",
    "GrowthRefused",
    "GrowthStep",
    "GrowthWrite",
    "HELD_OP",
    "HOLD_MIN_RELATIONSHIPS",
    "HOLD_TEST",
    "HeldEvidence",
    "HeldRow",
    "MAKER_OBSERVE_OP",
    "MASTER_CREATE_OP",
    "MASTER_GROWTH_FORMAT_VERSION",
    "MASTER_GROWTH_VALUES",
    "MATCH_MARGIN_PPM",
    "MakerCount",
    "MakerObservation",
    "MasterGrowth",
    "MasterGrowthSettings",
    "MasterStateRef",
    "MatchSettings",
    "PPM",
    "Ppm",
    "RANKINGS_USED",
    "RankingUsed",
    "SETTINGS_MAX_DECIMAL_PLACES",
    "SHORT_NAME_MAX_TOKENS",
    "SOURCE_METRICS_MAX_KEYS",
    "SOURCE_METRICS_MAX_KEY_LENGTH",
    "SOURCE_METRICS_MAX_TEXT_LENGTH",
    "SourceMetricValue",
    "TESTED_REASONS",
    "candidate_order_key",
    "decimal_text",
    "decimal_to_ppm",
    "exact_number",
    "growth_decision_id",
    "growth_decision_input_conflict",
    "growth_settings_types",
    "grown_master_id",
    "grown_master_id_payload",
    "master_growth_settings_hash",
    "rank_candidates",
    "resolve_master_growth",
    "type_family_of",
]
