"""``ExtractionRecord`` — the ONE graph record.

A single record is the format for three things that each carried their own
shape before it:

- the extraction cache (one bucket; the engine's output stored PRE-filter);
- the world store's read path;
- both UI views (Doc Extraction and World Graph).

This module is that record. Nothing in the fleet consumes it yet; the read
port that returns it is :class:`kgspin_interface.graph_source.GraphSource`.

## What it carries

- :class:`RunHeader` — which run produced the record: document id and text
  digest, genre, flow (id + sha), bundle (id + sha), engine sha, model and
  provider (agentic runs only), :class:`RunTier`, ``created_at``, and the
  :class:`CacheKeyParts` the cache stores it under (the producer's idempotency
  key + flow + document digest + model).
- :class:`ExtractedEntity` — ``id`` (the engine's object id; the ONE id key),
  surface, type, parent type, confidence, the :class:`TypingVerdict`
  (state label, distribution, a finite ``dominance`` or null), and
  :class:`EntityMention` spans with their sentence.
- :class:`ExtractedRelationship` — ``id``, ``subject_id``, ``predicate``,
  ``object_id`` (ids, never surfaces), confidence, extraction method,
  :class:`RelationshipEvidence` (sentence, char span when known, origin), and
  a scalar ``metadata`` map.

These are exactly the fields the Doc Extraction view needs that the store's
``Entity`` / ``Relationship`` / ``RelationshipDetail`` cannot carry. Where an
existing interface model fits it is reused, not copied: character spans are
:class:`kgspin_interface.graph_store.SourceSpan`; timestamps are
:data:`kgspin_interface.temporal.Timestamp`.

## Format evolution — why this family ignores extras

``format_version`` is an integer VALUE, the format major
(:data:`kgspin_interface.version.EXTRACTION_RECORD_FORMAT_VERSION`). No field
NAME carries a version.

- **Within a major, changes are additive only, and a reader IGNORES fields it
  does not know.** Every model in this module is therefore
  ``extra="ignore"`` — a DOCUMENTED EXCEPTION to the interface's
  ``extra="forbid"`` default. The reason is the record's
  lifetime: it is a cached, durable object in a shared bucket, written by
  whichever producer version ran and read by whichever consumer version is
  deployed. Under ``forbid``, one additive field written by a newer engine
  would make every older reader refuse the whole cached document — the cache
  would break on every additive release. ``forbid`` protects a wire shape
  that is produced and consumed in lock-step; this record is not one.
- **A reader REFUSES an unknown major**, before it looks at anything else:
  :class:`kgspin_interface.exceptions.ExtractionRecordFormatError`.

The exception covers exactly the models defined in this module (the "record
family"); a test pins that no other interface model ignores extras. Models
REUSED from elsewhere (``SourceSpan``) keep their own ``forbid`` posture:
changing them is a change to the graph-store contract, governed there.
Consequence: a field added to ``SourceSpan`` would make older readers refuse
a newer cached record. So the trigger rule is this: the first proposal to add
a field to ``SourceSpan`` must fork a record-private span type (or change
this format rule) in the same change. Neither may be done silently.

## Absent by rule

The record is a pure function of its cache key. It carries no grade, label,
gold fact, truth verdict or split — so it cannot move information from
tuning into evaluation. A schema test fails on any field of the family whose
name is one of :data:`FORBIDDEN_RECORD_FIELD_NAMES` (exact, case-sensitive
equality). Grades live in the store's grade fields.

## Canonical form

:meth:`ExtractionRecord.to_canonical_json` is the fleet canonical form
(:func:`kgspin_interface.hashing.canonical_bytes`: sorted keys, compact,
UTF-8) over the record's dump with default-valued fields omitted, so an
additive field left at its default does not move an existing record's
:meth:`ExtractionRecord.sha256`. Floats are finite by construction
(``allow_inf_nan=False``); ``-0.0`` is written as ``0.0``; Python's
shortest-round-trip float repr keeps the text stable.

## Domain content

None. Entity types, predicates, genres, flows and extraction methods are
open strings whose VALUES come from the bundle and the engine.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping
from enum import StrEnum
from typing import Any

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    field_validator,
    model_serializer,
    model_validator,
)

from kgspin_interface.exceptions import ExtractionRecordFormatError
from kgspin_interface.graph_store import SourceSpan
from kgspin_interface.hashing import canonical_bytes
from kgspin_interface.provenance import check_master_version
from kgspin_interface.temporal import Timestamp
from kgspin_interface.version import EXTRACTION_RECORD_FORMAT_VERSION

__all__ = [
    "EXTRACTION_RECORD_FORMAT_VERSION",
    "FORBIDDEN_RECORD_FIELD_NAMES",
    "RECORD_FAMILY",
    "SUPPORTED_RECORD_FORMAT_VERSIONS",
    "CacheKeyParts",
    "EntityMention",
    "ExtractedEntity",
    "ExtractedRelationship",
    "ExtractionRecord",
    "RelationshipEvidence",
    "RunHeader",
    "RunTier",
    "ScalarValue",
    "TypingVerdict",
]

#: The format majors this reader serves. A record declaring any other value
#: is refused.
SUPPORTED_RECORD_FORMAT_VERSIONS: tuple[int, ...] = (EXTRACTION_RECORD_FORMAT_VERSION,)

#: Field names no model of the record family may carry:
#: grades, labels, gold, truth verdicts, splits. Matched by EXACT,
#: case-sensitive equality — ``state_label`` or ``upgraded_at`` are not hits.
FORBIDDEN_RECORD_FIELD_NAMES: frozenset[str] = frozenset(
    {
        "grade",
        "grades",
        "graded",
        "label",
        "labels",
        "gold",
        "is_gold",
        "gold_fact",
        "gold_facts",
        "truth",
        "truth_verdict",
        "verdict",
        "split",
        "splits",
        "dataset_split",
    }
)

#: A metadata value: a JSON scalar. Floats are finite (the family config).
ScalarValue = str | int | float | bool | None

# The record family's shared posture: immutable, extras IGNORED (the
# documented exception — see the module docstring), floats finite.
_RECORD_CONFIG = ConfigDict(frozen=True, extra="ignore", allow_inf_nan=False)


class RunTier(StrEnum):
    """How the run extracted: with a language model, or without one.

    A closed axis: the cache is keyed on the model for agentic runs
    only, so the tier decides whether ``model`` is part of the key. A third
    tier would change that rule, which is a new major, not an additive value.
    """

    AGENTIC = "agentic"
    DETERMINISTIC = "deterministic"


class CacheKeyParts(BaseModel):
    """The parts of the extraction-cache key.

    ``idempotency_key`` is the producer's idempotency key; ``flow_id`` and
    ``doc_text_digest`` pin the flow and the document text; ``model`` is set
    for agentic runs and None for deterministic ones. This is also the
    argument of :meth:`kgspin_interface.graph_source.GraphSource.get`.
    """

    model_config = _RECORD_CONFIG

    idempotency_key: str = Field(min_length=1, description="The producer's idempotency key.")
    flow_id: str = Field(min_length=1)
    doc_text_digest: str = Field(min_length=1, description="Digest of the document text.")
    model: str | None = Field(
        default=None, description="The model; agentic runs only, None otherwise."
    )


class RunHeader(BaseModel):
    """Which run produced the record, and the key it is cached under.

    The key parts must agree with the header they are cut from: a record
    cached under another flow's, document's or model's key would be served
    for the wrong request.

    ``master_version`` (0.54.0) is the MasterSnapshot id the
    run extracted against, or ``None``; omitted from the dump while ``None``.
    Additive: it does not move ``EXTRACTION_RECORD_FORMAT_VERSION``. **When it
    is set, the producer's idempotency key**
    (:attr:`CacheKeyParts.idempotency_key`, producer-composed)
    **must cover it**: otherwise a run against another snapshot could be served
    this record from the cache. This contract cannot check that; the producer
    owns it.
    """

    model_config = _RECORD_CONFIG

    doc_id: str = Field(min_length=1)
    doc_text_digest: str = Field(min_length=1)
    genre: str = Field(min_length=1, description="The genre VALUE; open string.")
    flow_id: str = Field(min_length=1)
    flow_sha: str = Field(min_length=1)
    bundle_id: str = Field(min_length=1)
    bundle_sha: str = Field(min_length=1)
    core_sha: str = Field(min_length=1, description="The engine commit that ran.")
    tier: RunTier
    model: str | None = Field(default=None, description="Agentic runs only.")
    provider: str | None = Field(default=None, description="Agentic runs only.")
    created_at: Timestamp
    cache_key: CacheKeyParts
    master_version: str | None = Field(
        default=None,
        description="The MasterSnapshot id (64 lowercase hex) the run extracted against; "
        "never @current. The idempotency key must cover it when set.",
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

    @model_validator(mode="after")
    def _check_tier_and_key(self) -> RunHeader:
        if self.tier is RunTier.AGENTIC:
            if not self.model or not self.provider:
                raise ValueError(
                    "an agentic run header must name its model and provider"
                )
        elif self.model is not None or self.provider is not None:
            raise ValueError(
                "a deterministic run header carries no model or provider"
            )
        key = self.cache_key
        mismatched = [
            name
            for name, header_value, key_value in (
                ("flow_id", self.flow_id, key.flow_id),
                ("doc_text_digest", self.doc_text_digest, key.doc_text_digest),
                ("model", self.model, key.model),
            )
            if header_value != key_value
        ]
        if mismatched:
            raise ValueError(
                f"cache_key disagrees with the run header on {mismatched}; the "
                f"key must be cut from the run it names"
            )
        return self


class TypingVerdict(BaseModel):
    """The engine's typing decision for one entity.

    ``state_label`` is the engine's typing state (its name in the engine's
    output); ``distribution`` is the mass per candidate type. ``dominance``
    is finite or null — never the string ``"Infinity"`` a producer may hold
    for "one candidate only"; the producer writes null for that case.
    """

    model_config = _RECORD_CONFIG

    state_label: str | None = None
    reason: str | None = None
    dominance: float | None = None
    active_families: tuple[str, ...] = ()
    distribution: dict[str, float] = Field(default_factory=dict)


class EntityMention(BaseModel):
    """One occurrence of an entity: a character span, and its sentence."""

    model_config = _RECORD_CONFIG

    span: SourceSpan
    sentence: str | None = None


class ExtractedEntity(BaseModel):
    """One entity as the engine emitted it.

    ``id`` is the engine's object id — the ONE id key.
    Relationships refer to entities by it, never by surface.
    """

    model_config = _RECORD_CONFIG

    id: str = Field(min_length=1, description="The engine's object id.")
    surface: str
    entity_type: str = Field(description="The type VALUE; open string.")
    parent_type: str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    typing_verdict: TypingVerdict | None = None
    mentions: tuple[EntityMention, ...] = ()


class RelationshipEvidence(BaseModel):
    """One piece of evidence for a relationship.

    ``span`` is set when known (the engine emits the sentence; the span may
    be re-derived downstream). ``origin`` says where the evidence came from
    (an open string, e.g. emitted vs. re-derived).
    """

    model_config = _RECORD_CONFIG

    sentence: str
    span: SourceSpan | None = None
    origin: str | None = None


class ExtractedRelationship(BaseModel):
    """One relationship as the engine emitted it. Endpoints are entity ids."""

    model_config = _RECORD_CONFIG

    id: str = Field(min_length=1)
    subject_id: str = Field(min_length=1, description="An ExtractedEntity.id.")
    predicate: str = Field(min_length=1, description="The predicate VALUE; open string.")
    object_id: str = Field(min_length=1, description="An ExtractedEntity.id.")
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    extraction_method: str | None = Field(
        default=None,
        description=(
            "Open string; values follow kgspin_interface.extraction_method."
            "ExtractionMethod. Not the enum itself, so a method added in a "
            "later release does not make an older reader refuse the record."
        ),
    )
    evidence: tuple[RelationshipEvidence, ...] = ()
    metadata: dict[str, ScalarValue] = Field(default_factory=dict)


class ExtractionRecord(BaseModel):
    """The ONE graph record: one document's extraction.

    Construct it through pydantic (``model_validate`` /
    ``model_validate_json``); an unknown ``format_version`` raises
    :class:`ExtractionRecordFormatError` before any other field is read.
    Referential integrity (every endpoint resolves to an entity; ids are
    unique and non-blank) is a PRODUCER obligation: a writer MUST run
    :func:`kgspin_interface.testing.assert_extraction_record` on a record
    before it stores it. A reader MUST NOT refuse a record only for a broken
    edge: it keeps a stored document readable even when one of its edges is
    damaged, so the damage can be seen and repaired rather than lost.
    """

    model_config = _RECORD_CONFIG

    format_version: int = Field(
        description="The format major version, as a value."
    )
    header: RunHeader
    entities: tuple[ExtractedEntity, ...] = ()
    relationships: tuple[ExtractedRelationship, ...] = ()

    @model_validator(mode="before")
    @classmethod
    def _refuse_unknown_major(cls, data: Any) -> Any:
        declared = (
            data.get("format_version")
            if isinstance(data, Mapping)
            else getattr(data, "format_version", None)
        )
        # bool is an int subclass; True is not a format major.
        if (
            isinstance(declared, bool)
            or not isinstance(declared, int)
            or declared not in SUPPORTED_RECORD_FORMAT_VERSIONS
        ):
            raise ExtractionRecordFormatError(
                declared, SUPPORTED_RECORD_FORMAT_VERSIONS
            )
        return data

    def canonical_dict(self) -> dict[str, Any]:
        """The canonical JSON-ready dict: default-valued fields omitted,
        ``-0.0`` normalised to ``0.0``, every float checked finite."""
        return _normalise(self.model_dump(mode="json", exclude_defaults=True))

    def to_canonical_json(self) -> str:
        """The canonical JSON text (see the module docstring)."""
        return canonical_bytes(self.canonical_dict()).decode("utf-8")

    def sha256(self) -> str:
        """SHA-256 hex digest of :meth:`to_canonical_json`'s UTF-8 bytes."""
        return hashlib.sha256(canonical_bytes(self.canonical_dict())).hexdigest()


def _normalise(value: Any) -> Any:
    if isinstance(value, float):
        if not math.isfinite(value):
            # Unreachable through validation (allow_inf_nan=False); guards a
            # record built with model_construct.
            raise ValueError(f"non-finite float {value!r} in an extraction record")
        return 0.0 if value == 0.0 else value
    if isinstance(value, dict):
        return {k: _normalise(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_normalise(v) for v in value]
    return value


#: Every model of the record family — the models the ``extra="ignore"``
#: exception covers and the forbidden-field schema test walks.
RECORD_FAMILY: tuple[type[BaseModel], ...] = (
    CacheKeyParts,
    RunHeader,
    TypingVerdict,
    EntityMention,
    ExtractedEntity,
    RelationshipEvidence,
    ExtractedRelationship,
    ExtractionRecord,
)
