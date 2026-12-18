"""``GraphStore`` port + typed ``GraphQuery``.

The graph backend is a **registered, swappable, DB-agnostic
dependency**: admin resolves a ``graph_backend`` registry kind to a
concrete implementation, and every consumer — the demo's World-Graph
UI, core's persistence path, the resolver — programs against the
Protocol declared here, never against a database.

The design is **moot if the port leaks the engine**. So this module
is held to one hard rule:

    Nothing in this file — no import, no field, no method parameter —
    may name or assume any database engine or query language. The
    module source contains zero engine/query-language tokens *by
    construction*, asserted in ``tests/test_graph_store_contract.py``.
    There is **no passthrough query string** anywhere in the surface.
    A caller expresses what it wants as a typed :class:`GraphQuery`;
    the adapter is the only layer that knows a query *language* exists.

This module defines the port and proves it watertight; it contains zero
persistence I/O.

Style note: this mirrors ``backend_factory.py`` (a ``ModelBackend`` /
``BackendFactory`` Protocol pair plus their plain-data DTOs in one
module) and ``registry_client.py`` (a single ``@runtime_checkable``
Protocol). The result DTOs and the query are pydantic wire shapes —
frozen + ``extra="forbid"`` — exactly like ``provenance.py`` and
``resources.py``.

## What lives here

- :class:`GraphStore` — the ``@runtime_checkable`` Protocol (the port).
- :class:`GraphQuery` — the typed query object (the load-bearing
  constraint: a typed model, never a raw backend query string).
- The read/write DTOs the Protocol traffics in: :class:`Entity`,
  :class:`Relationship`, :class:`RelationshipDetail`,
  :class:`EvidenceProvenance`, :class:`SourceSpan`, :class:`GraphView`,
  :class:`GraphWithProvenance`.
- The mention-incidence collection shapes (the document is the hidden
  entity): :class:`MentionIncidence` (the ``(doc_id,
  canonical_id)``-keyed record), :class:`MentionOccurrence` +
  :class:`MentionVoteProvenance` (its span provenance payload), and
  :class:`DocumentReferenceSet` (the single-sanctioned-accessor result:
  membership ∪ incidence). A SEPARATE collection, never the ent/rel tables;
  its write/read/accessor surface is on :class:`GraphStore` below.
- The typed query enums: :class:`TrustFilter`, :class:`EdgeDirection`.
- The entity-grain trust ladder: :class:`CorroborationStatus`
  (the identity-corroboration tier on :class:`Entity` and
  the :attr:`GraphQuery.corroboration_floor` filter).
- The admin-resolution layer (mirroring ``LLMAliasResolver``): :class:`GraphBackendRecord`,
  :class:`GraphStoreResolver`, :func:`build_graph_store`, and the
  no-null-contract errors :class:`GraphBackendNotFoundError` /
  :class:`GraphBackendRegistryUnreachableError` /
  :class:`GraphBackendAdapterError`. The resolver is **engine-agnostic
  by construction**: it imports an adapter named by a ``python-module``
  pointer string and reads connection secrets by env-var *name* — it
  never names a database engine or query language, preserving the
  zero-engine-leakage rule the contract test pins.

## What is present and what is deferred

The by-id relationship detail returns the provenance-evidence envelope
(``provenance`` + ``trusted``), the master-data + temporal set and
``confidence`` (see below).

``confidence`` (``RelationshipDetail.confidence``) is the edge's **raw
extraction confidence** — the float core already emits per edge (the
first-class ``confidence`` column). It is **present** on the persisted
edge shape so the adapter has a field to round-trip it through. What
remains a **named future deferral** is the *calibrated confidence-floor
filter* — a
``GraphQuery`` trust axis that would let a caller drop edges below a score
threshold; that is a query-surface concern, deferred like the
``RankingStrategy`` enum, not a DTO field.

Still **reserved** (deliberately *not* present, kept out by
``extra="forbid"``): the **edge-grain** ``verification_status`` — the
*claim-outcome* axis (``{UNVERIFIED, VERIFIED_SUPPORTED,
VERIFIED_INCORRECT}``) reserved for :class:`RelationshipDetail`'s
provenance block, pending a gold-set evaluation protocol. It lands
additively when that protocol does. (The old conflated
``verification_status`` was split into two orthogonal axes: this reserved
**edge-grain** claim-outcome one, and the present **entity-grain**
:class:`CorroborationStatus` identity-corroboration tier on :class:`Entity`.)

## Cross-references

- ``kgspin_interface.join_spec`` — the portable, backend-agnostic *lens*
  contract a :class:`GraphQuery.lens` reference resolves to.
- ``kgspin_interface.provenance.ProvenanceTriple`` — the artifact-identity
  triple stamped onto a :class:`GraphWithProvenance` at persist time.
"""

from __future__ import annotations

import importlib
import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from enum import StrEnum
from typing import Any, Literal, Protocol, get_args, runtime_checkable

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    field_serializer,
    model_serializer,
    model_validator,
)

from kgspin_interface.exceptions import KGSpinInterfaceError
from kgspin_interface.extraction_batch import (
    AssertionSemantics,
    JsonMetadataContainer,
    ProvenanceStamp,
)
from kgspin_interface.provenance import ProvenanceTriple
from kgspin_interface.resources import CustomPointer, Pointer
from kgspin_interface.temporal import Timestamp

# ---------------------------------------------------------------------------
# Master-data + temporal scaffolding (tri-temporal times, master_type,
# bitemporal state)
# ---------------------------------------------------------------------------
#
# These types are reused, by reference, across every read/write DTO that
# carries the temporal set (Entity, the light Relationship, RelationshipDetail,
# EvidenceProvenance). Defining them ONCE — rather than copy-pasting a field
# block across ~24 sites — keeps one shared timestamp type, one validator.
#
# `Timestamp` itself now lives in `kgspin_interface.temporal` and is
# re-exported here unchanged. It moved in 0.33.0 so
# that `kgspin_interface.extraction_batch` (imported below for the per-field
# provenance, assertion-semantics and typed-metadata containers) can share
# the SAME type object without an import cycle.
# The one-type rule is preserved: there is still exactly one
# `Timestamp`, and `graph_store.Timestamp` still resolves to it.


class RecordStatus(StrEnum):
    """The bitemporal record state of a node/edge/evidence span.

    **One enum, grain-neutral**. Its two members are
    sensible on *every* grain the temporal set lands on — an
    :class:`Entity`, the light :class:`Relationship`, a
    :class:`RelationshipDetail`, an :class:`EvidenceProvenance`:

    - ``ACTIVE`` — the currently-valid version of the record.
    - ``SUPERSEDED`` — a closed-out prior version; a newer record (pointed
      to by ``superseded_by``) replaced it.

    Domain-shaped lifecycle statuses (whatever "no longer part of the
    business" means for a given corpus)
    are **not** members here — they would leak a domain vocabulary onto
    evidence spans and edges where it is meaningless. Those live in
    :attr:`Entity.metadata` instead. A ``StrEnum`` so the wire value is a
    plain lowercase string."""

    ACTIVE = "active"
    """The currently-valid version of the record."""

    SUPERSEDED = "superseded"
    """A closed-out prior version; ``superseded_by`` points at its replacement."""


class CorroborationStatus(StrEnum):
    """The entity-grain identity-corroboration tier — an ORDERED ladder.

    The conflated ``verification_status`` was split into two
    orthogonal trust axes. This is the **entity-grain** one: *how
    corroborated is this node's identity?* — the real, queryable trust field
    that **replaces the interim ``extraction_method LIKE
    'llm_derived:%'`` gate**. (The **edge-grain** ``verification_status`` —
    *did this claim turn out true?* — is a separate, still-RESERVED axis on
    :class:`RelationshipDetail`'s provenance block; see that class.)

    Unlike :class:`TrustFilter` (a flag) or the edge verification axis (an
    *unordered* outcome), corroboration is a **monotone ladder**, low→high::

        UNCORROBORATED  <  CORROBORATED  <  AUTHORITATIVE

    - ``UNCORROBORATED`` — no independent corroboration of the identity
      (e.g. an ``llm_derived:<provider>`` node at birth, before it snaps).
    - ``CORROBORATED`` — corroborated against at least one independent
      source (loom promotes a node here on snap).
    - ``AUTHORITATIVE`` — backed by a curated authority (a node born from a
      deployment's authoritative source of record).

    **Ordering is by an explicit RANK, never native StrEnum comparison.**
    A bare ``StrEnum`` compares by *string value*, and the wire values sort **alphabetically** —
    ``"uncorroborated" < "corroborated"`` is ``False`` (inverted: ``'u'`` >
    ``'c'``). That is exactly backwards. So this enum carries an explicit
    :attr:`rank` (``UNCORROBORATED=0 < CORROBORATED=1 < AUTHORITATIVE=2``)
    and its ``<``/``<=``/``>``/``>=`` operators are **rank-based**, not
    string-based. :attr:`rank` is the **single shared ordering source of
    truth**: the adapter (the ``corroboration_floor`` filter), loom (the
    snap-promotion), and the demo application import and use it — they MUST NOT
    re-derive an ordering. Equality stays value-based (``StrEnum`` wire
    compat: ``AUTHORITATIVE == "authoritative"`` is still ``True``).

    **Lowercase wire values, aligned with loom's migration.** The
    migration mapping from the old conflated vocabulary onto this
    ladder is::

        unverified   -> UNCORROBORATED
        corroborated -> CORROBORATED
        verified     -> AUTHORITATIVE

    A ``StrEnum`` so the member *is* its lowercase wire string and
    ``json.dumps`` emits the bare value, not ``"CorroborationStatus.X"``.
    """

    UNCORROBORATED = "uncorroborated"
    """No independent corroboration of the identity (rank 0 — the floor)."""

    CORROBORATED = "corroborated"
    """Corroborated against ≥1 independent source (rank 1)."""

    AUTHORITATIVE = "authoritative"
    """Backed by a curated authority (rank 2 — the ceiling)."""

    @property
    def rank(self) -> int:
        """The 0-based ladder position — the single shared ordering source of
        truth. ``UNCORROBORATED`` 0 < ``CORROBORATED`` 1
        < ``AUTHORITATIVE`` 2. Consumers (adapter floor-filter, loom
        promotion, demo) compare THIS, never the alphabetical wire string."""
        return _CORROBORATION_RANK[self]

    # Rank-based ordering — NOT str's alphabetical comparison.
    # Equality / hashing stay str-based (StrEnum wire compat).
    def __lt__(self, other: object) -> bool:
        if isinstance(other, CorroborationStatus):
            return self.rank < other.rank
        return NotImplemented

    def __le__(self, other: object) -> bool:
        if isinstance(other, CorroborationStatus):
            return self.rank <= other.rank
        return NotImplemented

    def __gt__(self, other: object) -> bool:
        if isinstance(other, CorroborationStatus):
            return self.rank > other.rank
        return NotImplemented

    def __ge__(self, other: object) -> bool:
        if isinstance(other, CorroborationStatus):
            return self.rank >= other.rank
        return NotImplemented


_CORROBORATION_RANK: dict[CorroborationStatus, int] = {
    CorroborationStatus.UNCORROBORATED: 0,
    CorroborationStatus.CORROBORATED: 1,
    CorroborationStatus.AUTHORITATIVE: 2,
}
"""The ladder ranks, defined once. :attr:`CorroborationStatus.rank` reads
this; nothing else should re-derive an ordering."""


# ---------------------------------------------------------------------------
# Provenance-evidence envelope (the edge-click → evidence shape)
# ---------------------------------------------------------------------------


class SourceSpan(BaseModel):
    """A character span ``[char_start, char_end)`` back into source text.

    Half-open interval, zero-based ``char_start``. This is the
    graph-read projection of a world-graph element's ``SpanRef``
    — it carries only the offsets the evidence popover needs,
    not the engine's full span record. Distinct from
    ``kgspin_interface.models.SpanRef`` (the extraction-time
    offset+length+text shape): this one is the *by-id evidence* view and
    is named for the port's contract field
    (``source_span: {char_start, char_end}``).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    char_start: int = Field(ge=0)
    char_end: int = Field(ge=0)

    @model_validator(mode="after")
    def _check_ordering(self) -> SourceSpan:
        if self.char_end < self.char_start:
            raise ValueError(
                f"SourceSpan char_end ({self.char_end}) must be >= "
                f"char_start ({self.char_start}) — spans are half-open "
                f"[start, end) intervals."
            )
        return self


class SpanStatus(StrEnum):
    """How an :class:`EvidenceProvenance` span was located in its document
    (0.45.0).

    ``source_span`` is meant to be document-absolute, but a producer cannot
    always place the evidence sentence in the document text. This says what
    the span is worth:

    - ``LOCATED`` — the sentence was found once; ``source_span`` is its
      document-absolute span in the prepared text.
    - ``AMBIGUOUS`` — the sentence occurs more than once; ``source_span`` is
      the FIRST occurrence and ``occurrences`` (≥ 2) says how many there are.
    - ``UNLOCATED`` — no document position is claimed; ``source_span`` is
      the ``0–0`` sentinel.

    A record with ``span_status=None`` predates this enum (legacy). Readers
    MUST treat its ``source_span`` as NOT document-absolute: before 0.45.0
    the demo landing wrote offsets inside the sentence.
    A ``StrEnum`` so the wire value is a plain lowercase string."""

    LOCATED = "located"
    """Found once; ``source_span`` is the document-absolute sentence span."""

    AMBIGUOUS = "ambiguous"
    """Found ≥ 2 times; ``source_span`` is the first occurrence."""

    UNLOCATED = "unlocated"
    """Not found; ``source_span`` is the ``0–0`` sentinel."""


_SPAN_STATUS_FIELDS = ("span_status", "surface_span", "occurrences", "doc_text_digest")
"""The 0.45.0 fields; omitted from a dump while None."""


EvidenceStatus = Literal["verified", "unverified"]
"""Whether an edge's evidence was validated against its source text
(0.46.0).

``verified`` = the stored sentence occurs verbatim (after NFC +
whitespace normalisation) in the prepared text and contains both endpoint
surfaces. It is text containment, NOT truth: it says nothing about whether
the sentence supports the predicate. ``unverified`` edges are
kept, never dropped; :data:`EvidenceReason` says why."""

EvidenceReason = Literal[
    "located",
    "quote_not_found",
    "surface_missing",
    "position_out_of_bounds",
    "no_evidence_returned",
    "ambiguous",
    "digest_mismatch",
]
"""Why an edge's evidence is ``verified`` / ``unverified`` (0.46.0).
Exactly one reason means ``verified``:

- ``located`` — the evidence was found and contains both surfaces
  (``verified``; every deterministic edge by construction).

Every other reason means ``unverified``:

- ``quote_not_found`` — the asserted quote is not in the prepared text
  verbatim after normalisation (nothing is repaired or truncated).
- ``surface_missing`` — the evidence was found but does not contain the
  subject and/or object surface.
- ``position_out_of_bounds`` — asserted positions fall outside the prepared
  text.
- ``no_evidence_returned`` — the model asserted neither positions nor quote.
- ``ambiguous`` — the quote occurs more than once and no occurrence contains
  both surfaces.
- ``digest_mismatch`` — the evidence was asserted against a text whose
  digest is not the prepared text's ``doc_text_digest``."""

EVIDENCE_STATUSES: tuple[str, ...] = get_args(EvidenceStatus)
"""The :data:`EvidenceStatus` wire values, in declaration order."""

EVIDENCE_REASONS: tuple[str, ...] = get_args(EvidenceReason)
"""The :data:`EvidenceReason` wire values, in declaration order."""

_EVIDENCE_STATUS_FIELDS = (
    "evidence_status",
    "evidence_reason",
    "subject_span",
    "object_span",
    "cue_span",
)
"""The 0.46.0 fields; omitted from a dump while None."""


class EvidenceProvenance(BaseModel):
    """The source-text evidence for a relationship — what backs the edge.

    Returned (wrapped in :class:`RelationshipDetail`) when the UI clicks
    an edge to see *why* it exists. Three fields, exactly the
    port's ``provenance`` block:

    - ``source_span`` — the document-absolute span of the evidence
      sentence, ``[char_start, char_end)`` in the PREPARED text (the exact
      text the extractor read, whose SHA-256 is ``doc_text_digest``). How
      far to trust it is :attr:`span_status`; see below.
    - ``source_sentence`` — the verbatim sentence the edge was extracted
      from (the human-readable evidence quote).
    - ``source_doc_id`` — which document it came from.

    This is the *evidence* sense of provenance — distinct from
    ``resources.Provenance`` (who/when registered a resource) and from
    ``provenance.ExtractionProvenance`` (the reproducibility hash
    bundle). All three coexist; this one answers "show me the sentence."

    **Temporal set.** Carries the *evidence/span*
    temporal grain: ``document_time`` (when the source document is dated)
    and ``ingestion_time`` (when we ingested it) are the meaningful ones on
    a span; the bitemporal ``valid_*``/``status``/``superseded_by`` ride
    along so the evidence can itself be versioned. ``event_time`` is
    present for shape-uniformity but is **inert** on a bare span (an event
    happens to an entity/edge, not to a quote). All
    nullable; ``SourceSpan`` itself stays char-offsets only. Null
    temporal is trimmed on the wire by ``exclude_none``.

    **Span status (0.45.0).** Four optional fields say how
    ``source_span`` was located. All default to None, so every earlier
    payload validates unchanged:

    - ``span_status`` — :class:`SpanStatus`. ``None`` marks a LEGACY record:
      its ``source_span`` is NOT document-absolute. Before 0.45.0 the demo
      landing persisted offsets inside the sentence (the surface span, or
      ``0–len(sentence)``), so a reader must not slice the document with it.
    - ``surface_span`` — the subject/object surfaces' span RELATIVE TO
      ``source_sentence``, for highlighting inside the sentence. Allowed
      only with ``located`` / ``ambiguous``.
    - ``occurrences`` — how many times the sentence occurs; ≥ 2 and required
      when ``ambiguous``, None or 1 when ``located``.
    - ``doc_text_digest`` — SHA-256 of the prepared text ``source_span``
      indexes, so a viewer can refuse a different text.

    ``unlocated`` requires ``source_span`` to be exactly ``0–0`` (a sentinel;
    the field stays required). The consumer-side check that the span slices
    back to the sentence is
    :func:`kgspin_interface.testing.assert_evidence_span`.

    **Evidence status (0.46.0).** Five more optional fields,
    all default None, say whether the evidence was validated against the
    source and where its parts are:

    - ``evidence_status`` — :data:`EvidenceStatus`, ``verified`` /
      ``unverified``. None = not validated (every record before 0.46.0).
    - ``evidence_reason`` — :data:`EvidenceReason`. Required with a status;
      ``located`` if and only if ``verified``.
    - ``subject_span`` / ``object_span`` / ``cue_span`` — the subject
      surface, the object surface and the relation cue, each a
      :class:`SourceSpan` with the SAME convention as ``source_span``:
      document-absolute ``[char_start, char_end)`` in the prepared text
      ``doc_text_digest`` names. None = unknown. ``cue_span`` is set only
      when the caller's bundle declares relation cues for the predicate (the
      engine ships none). On a ``verified`` record each span that is set lies
      inside ``source_span``.

    **Deterministic edges are ``verified`` / ``located`` by construction**
    (the engine located them) — the PRODUCER sets that; the contract does
    not default it, so an unset status still means "not validated".

    **``doc_text_digest`` convention.** ``sha256:<64 lowercase hex>`` — the
    SHA-256 of the UTF-8 prepared text, algorithm-prefixed — is CANONICAL
    for every new write. A bare 64-hex value (the form 0.45.0 producers
    wrote) is retained for backward compatibility only and is read as
    SHA-256; a consumer comparing digests strips the ``sha256:`` prefix.
    Both forms are accepted on the wire and by the contract-test kit.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_span: SourceSpan
    source_sentence: str
    source_doc_id: str

    # --- temporal set (all nullable) ---
    event_time: Timestamp | None = Field(
        default=None,
        description=(
            "Tri-temporal: when the described event occurred. "
            "Inert on a bare evidence span; present for shape-uniformity."
        ),
    )
    document_time: Timestamp | None = Field(
        default=None,
        description="Tri-temporal: the source document's own date.",
    )
    ingestion_time: Timestamp | None = Field(
        default=None,
        description="Tri-temporal: when this evidence was ingested.",
    )
    valid_from: Timestamp | None = Field(
        default=None,
        description=(
            "Bitemporal: inclusive start of the valid "
            "interval; None ⇒ unbounded-below."
        ),
    )
    valid_to: Timestamp | None = Field(
        default=None,
        description=(
            "Bitemporal: exclusive end of the valid "
            "interval; None ⇒ still valid / unbounded-above."
        ),
    )
    superseded_by: str | None = Field(
        default=None,
        description=(
            "Bitemporal: id of the record that superseded "
            "this one, or None. An id reference — NOT a timestamp."
        ),
    )
    status: RecordStatus | None = Field(
        default=None,
        description=(
            "Bitemporal record state: ACTIVE / SUPERSEDED, "
            "or None when the adapter does not track it."
        ),
    )

    # --- tri-temporal completion (0.33.0) ---
    # These EXTEND the temporal set above; they do not mint a parallel
    # representation. The "valid_time" axis IS the `valid_from`/`valid_to`
    # interval above and is deliberately not re-declared under a new name.
    # Gated by `extraction.wg9_temporal` — absent from the payload when OFF.
    transaction_time: Timestamp | None = Field(
        default=None,
        description=(
            "When this record was committed to the store — the "
            "transaction-time axis of the bitemporal model. "
            "Distinct from `ingestion_time`, which is when the source "
            "evidence entered the pipeline: a record can be rewritten (new "
            "transaction_time) from evidence ingested long before. "
            "Gated by `extraction.wg9_temporal`."
        ),
    )
    assertion_time: Timestamp | None = Field(
        default=None,
        description=(
            "When the source ASSERTED the fact, as opposed to when "
            "the fact held (`event_time`) or when the carrying document was "
            "dated (`document_time`). A 2026 filing asserting a 2019 event "
            "has assertion_time 2026 and event_time 2019. "
            "Gated by `extraction.wg9_temporal`."
        ),
    )

    # --- per-field provenance (0.33.0) ---
    provenance_stamp: dict[str, ProvenanceStamp] | None = Field(
        default=None,
        description=(
            "Field-grain provenance, keyed by the name of the field "
            "on THIS DTO that each stamp describes. Run-grain provenance "
            "stays in `ExtractionProvenance`; a stamp references its run by "
            "`extraction_job_id` rather than re-carrying the hashes. "
            "Gated by `extraction.wg10_provenance`."
        ),
    )

    # --- span status (0.45.0) ----------------------------------------------
    span_status: SpanStatus | None = Field(
        default=None,
        description=(
            "How `source_span` was located: located / ambiguous / "
            "unlocated. None = a legacy record whose `source_span` is NOT "
            "document-absolute (sentence-relative before 0.45.0)."
        ),
    )
    surface_span: SourceSpan | None = Field(
        default=None,
        description=(
            "Span of the subject/object surfaces RELATIVE TO "
            "`source_sentence`, for in-sentence highlighting. Only with "
            "span_status located / ambiguous."
        ),
    )
    occurrences: int | None = Field(
        default=None,
        ge=1,
        description=(
            "How many times `source_sentence` occurs in the prepared text. "
            "Required (>= 2) when ambiguous; None or 1 when located."
        ),
    )
    doc_text_digest: str | None = Field(
        default=None,
        min_length=1,
        description=(
            "SHA-256 of the prepared text that `source_span` indexes, so a "
            "viewer can refuse to slice a different text. Canonical for new "
            "writes: `sha256:<64 lowercase hex>`; a bare 64-hex value "
            "(0.45.0) is accepted for back-compat and read as SHA-256."
        ),
    )

    # --- evidence status (0.46.0) ------------------------------------------
    evidence_status: EvidenceStatus | None = Field(
        default=None,
        description=(
            "verified / unverified: whether the evidence was validated "
            "against the prepared text (text containment, not truth). "
            "None = not validated. Deterministic edges are `verified` by "
            "construction; the producer sets it."
        ),
    )
    evidence_reason: EvidenceReason | None = Field(
        default=None,
        description=(
            "Why: `located` (verified) or quote_not_found / surface_missing "
            "/ position_out_of_bounds / no_evidence_returned / ambiguous / "
            "digest_mismatch (unverified). Required with evidence_status."
        ),
    )
    subject_span: SourceSpan | None = Field(
        default=None,
        description=(
            "Document-absolute span of the subject surface (same convention "
            "as `source_span`). None = unknown."
        ),
    )
    object_span: SourceSpan | None = Field(
        default=None,
        description=(
            "Document-absolute span of the object surface (same convention "
            "as `source_span`). None = unknown."
        ),
    )
    cue_span: SourceSpan | None = Field(
        default=None,
        description=(
            "Document-absolute span of the relation cue (same convention as "
            "`source_span`); only when the bundle declares cues for the "
            "predicate. None = unknown / no cue."
        ),
    )

    # No return annotation on purpose: pydantic then keeps this model's own
    # serialization JSON schema instead of collapsing it to a bare dict.
    @model_serializer(mode="wrap")
    def _omit_unset_span_fields(self, handler: SerializerFunctionWrapHandler):
        """Drop the 0.45.0 span-status and 0.46.0 evidence keys from the dump while None.

        A plain ``model_dump()`` of a record that never sets them must stay
        byte-identical to the version before them: a reader on an older
        interface is ``extra="forbid"`` and would reject even
        ``"span_status": null`` (< 0.45.0) or ``"evidence_status": null``
        (< 0.46.0).
        """
        data = handler(self)
        if isinstance(data, dict):
            for key in _SPAN_STATUS_FIELDS + _EVIDENCE_STATUS_FIELDS:
                if key in data and data[key] is None:
                    del data[key]
        return data

    @model_validator(mode="after")
    def _check_evidence_status(self) -> EvidenceProvenance:
        status, reason = self.evidence_status, self.evidence_reason
        if status is None:
            if reason is not None:
                raise ValueError(
                    "EvidenceProvenance evidence_reason requires "
                    f"evidence_status; got reason {reason!r} with no status."
                )
            return self
        if reason is None:
            raise ValueError(
                f"EvidenceProvenance evidence_status={status!r} requires an "
                "evidence_reason."
            )
        if status == "verified":
            if reason != "located":
                raise ValueError(
                    "EvidenceProvenance evidence_status='verified' requires "
                    f"evidence_reason='located'; got {reason!r}."
                )
            if self.span_status is SpanStatus.UNLOCATED:
                raise ValueError(
                    "EvidenceProvenance evidence_status='verified' "
                    "contradicts span_status='unlocated'."
                )
            outer = self.source_span
            for name in ("subject_span", "object_span", "cue_span"):
                inner = getattr(self, name)
                if inner is not None and not (
                    outer.char_start <= inner.char_start
                    and inner.char_end <= outer.char_end
                ):
                    raise ValueError(
                        f"EvidenceProvenance {name} "
                        f"{inner.char_start}-{inner.char_end} lies outside "
                        f"source_span {outer.char_start}-{outer.char_end} on "
                        "a 'verified' record."
                    )
        elif reason == "located":
            raise ValueError(
                "EvidenceProvenance evidence_reason='located' is the "
                "'verified' reason; an 'unverified' record needs one of "
                f"{EVIDENCE_REASONS[1:]}."
            )
        return self

    @model_validator(mode="after")
    def _check_span_status(self) -> EvidenceProvenance:
        status = self.span_status
        if status is None:
            # Legacy record: no new restriction (pre-0.45.0 back-compat).
            return self
        if status is SpanStatus.UNLOCATED:
            span = self.source_span
            if span.char_start != 0 or span.char_end != 0:
                raise ValueError(
                    "EvidenceProvenance span_status='unlocated' requires "
                    "source_span 0-0 (no document position is claimed); got "
                    f"{span.char_start}-{span.char_end}."
                )
            if self.surface_span is not None:
                raise ValueError(
                    "EvidenceProvenance surface_span is allowed only with "
                    "span_status 'located' or 'ambiguous', not 'unlocated'."
                )
        elif status is SpanStatus.AMBIGUOUS:
            if self.occurrences is None or self.occurrences < 2:
                raise ValueError(
                    "EvidenceProvenance span_status='ambiguous' requires "
                    f"occurrences >= 2; got {self.occurrences!r}."
                )
        elif status is SpanStatus.LOCATED:
            if self.occurrences not in (None, 1):
                raise ValueError(
                    "EvidenceProvenance span_status='located' allows "
                    f"occurrences None or 1; got {self.occurrences!r} "
                    "(use 'ambiguous' for a repeated sentence)."
                )
        return self


# ---------------------------------------------------------------------------
# Rule provenance summary (0.47.0) — which ledger event admitted it
# ---------------------------------------------------------------------------


class RuleProvenanceSummary(BaseModel):
    """The stored half of an atom's rule provenance (0.47.0).

    Core stamps every admitted edge and entity with a ``rule_provenance``
    record at ``admit``: the admitting ledger event's content identity
    (``event_id``), its ``mechanism`` and ``step``, the producing capability
    (``formation_step``, edges only), the bundle field paths the decision read
    (``reads``) and how the edge's seats were oriented (``direction``). This
    is the part a store keeps on the row. ``event_id`` is the join key: it
    recomputes from the run's ``-ledger.jsonl`` record, so the full record,
    ``reads`` included, is found from it.

    ``reads`` is deliberately NOT here: it is an
    unbounded list of field paths, it belongs with the ledger, and a store row
    that carried it would grow with the bundle. ``direction`` is flattened to
    the two values a reader filters on (``direction_basis``,
    ``direction_determined``).

    Every value is an opaque string the engine wrote (mechanism and step names
    are engine vocabulary, not domain content). Only ``event_id`` is required:
    a summary without the anchor joins nothing. Frozen + ``extra="forbid"``
    like every wire shape in this module. Build one from core's record with
    :meth:`from_record`.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    event_id: str = Field(
        min_length=1,
        description=(
            "Content identity of the admitting ledger event (core's "
            "`event_id()`: a digest of step, mechanism, outcome, object id "
            "and inputs). Recomputable from the ledger line; never a sequence "
            "number or position."
        ),
    )
    mechanism: str | None = Field(
        default=None,
        description="The admitting event's mechanism (an edge: `edge_admission`).",
    )
    step: str | None = Field(
        default=None, description="The flow step that emitted the admitting event."
    )
    formation_step: str | None = Field(
        default=None,
        description="The capability that produced the edge. None on an entity.",
    )
    direction_basis: str | None = Field(
        default=None,
        description=(
            "How the edge's two seats were oriented (core's "
            "`direction.basis`). None on an entity or a pre-direction record."
        ),
    )
    direction_determined: bool | None = Field(
        default=None,
        description=(
            "True when evidence fixed the orientation, False when it is a "
            "fallback (core's `direction.determined`). None when absent."
        ),
    )

    @classmethod
    def from_record(cls, record: Any) -> RuleProvenanceSummary | None:
        """Project core's full ``rule_provenance`` record onto the summary.

        Drops ``reads`` and flattens ``direction``. Returns None for a falsy
        record (an atom admitted by an engine that predates rule provenance); a record
        without ``event_id`` raises, like any invalid summary.
        """
        if not record:
            return None
        direction = record.get("direction") or {}
        return cls(
            event_id=record.get("event_id"),
            mechanism=record.get("mechanism"),
            step=record.get("step"),
            formation_step=record.get("formation_step"),
            direction_basis=direction.get("basis"),
            direction_determined=direction.get("determined"),
        )


# ---------------------------------------------------------------------------
# Read DTOs — the typed projections the port returns
# ---------------------------------------------------------------------------


class Alias(BaseModel):
    """A single alternate surface name a node resolved from — kinded, additive.

    The element type of :attr:`Entity.alias_entries`. Two fields:

    - ``surface`` — the alternate surface string itself: an abbreviation, a
      punctuated variant, a registry identifier. What an alias-resolution
      :attr:`GraphQuery.surface` is matched against (exact-after-normalization,
      adapter-side; this VO carries the raw surface, the adapter owns the
      normalized index).
    - ``kind`` — an **open string** classifying *what kind* of alias the
      surface is. Alias kinds are **domain values**, NOT enum members: the
      port stays domain-agnostic, so ``kind`` is a free string the way
      ``master_type`` / ``entity_type`` /
      ``extraction_method`` are — a bundle/domain supplies the vocabulary, the
      contract names none of it. Defaults to the generic ``"alias"``.

    **Why a kinded VO and not a bare ``str``.** The bare-string surface list
    (:attr:`Entity.aliases`, 0.24.0) cannot say *why* an abbreviation and a
    registry identifier are both aliases — one is an informal aka, one an
    authoritative external key. A consumer that wants to resolve by one
    specific kind of identifier needs the
    kind. ``alias_entries`` is the richer, kinded source of truth;
    :attr:`Entity.aliases` is its bare-surface projection (see the projection
    invariant on :class:`Entity`).

    Frozen + ``extra="forbid"`` like every wire shape in this module.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    surface: str = Field(
        description="The alternate surface string this node resolved from."
    )
    kind: str = Field(
        default="alias",
        description=(
            "Open-string classification of the alias — which flavour of "
            "alternate surface this is (informal short form, punctuated "
            "variant, external registry identifier, legal name, …). A "
            "domain VALUE, never an enum — the vocabulary is supplied by "
            "the bundle/domain; "
            "the port names no domain vocabulary. Defaults to 'alias'."
        ),
    )


class Entity(BaseModel):
    """A node in the world graph, as the port returns it.

    The read projection of a world-graph ``WorldGraphNode``: a stable
    cross-corpus ``entity_id``, its bundle-defined ``entity_type``, and
    the canonical display ``name``. ``trusted`` is the node-level trust
    flag the World-Graph palette/badge reads; provenance evidence for a
    node, when the UI needs it, rides the same envelope shape edges use.

    **Identity note.** ``entity_id`` is the **MASTERED cross-corpus
    identity** of the node — the single canonical id a real-world entity
    resolves to across every source document. Entity resolution (ER) is
    **upstream** of this port: by the time a node reaches
    the graph store it has already been mastered, so a consumer may treat
    ``entity_id`` as a stable join key across source-graphs and **must
    not** re-resolve or merge entities itself. (Contrast
    :attr:`Relationship.source_doc_id`, which records *which document* an
    edge came from — the mastered node is shared, the edge provenance is
    per-document.)

    **Render-time collapse carve-out.** The "must not
    re-resolve or merge" invariant governs the **store**: a consumer must
    never rewrite persisted identity. It does **not** forbid a consumer from
    building an ephemeral, *view-only* representative map. Not every node is
    mastered — **non-master types** (``master_type is None``) are *not*
    mastered upstream, so a consumer (loom) MAY collapse them **at VIEW
    time** into a representative for a single render (a display-layer
    graph-of-graphs projection), **NEVER by rewriting the store** or
    re-persisting a merged ``entity_id``. Mastered nodes stay a stable join
    key; the carve-out is strictly a render-layer convenience, discarded when
    the view is torn down.

    **Document-membership SET.**
    ``source_doc_ids`` is the per-entity set of source-document ids this node
    appears in — a **SET** because a mastered/shared node legitimately occurs
    in MANY documents (``node → {doc_ids}``), never a scalar. It is the
    node-grain counterpart of the edge-grain
    :attr:`Relationship.source_doc_id` (which STAYS scalar — the source-graph
    partition key). It lets loom attribute a **relationship-less (orphan)**
    entity to its document(s): without it, an ent with no edge carries no doc
    linkage at all, so orphans are dropped on resolve and doc-click cannot
    highlight them. It is a **bound/lazy** field: ``None`` by default and only
    populated when a caller opts in via
    :attr:`GraphQuery.include_membership`, so the sanctioned whole-graph
    light-read (``GraphQuery()``) pays ~zero for it (trimmed by
    ``exclude_none``) and the port's light-read guarantee holds on a
    ~10k-node store. ``None`` ≡ *not populated / not requested*; an empty
    ``frozenset`` ≡ *populated, no known document* (distinct senses).

    **Master-data.** ``master_type``
    classifies a mastered node (the "Master entities" axis — e.g. a curated
    authority kind); ``aliases`` are the alternate surface names the node
    resolved from; ``metadata`` is the open per-node key/value bag (a
    **``dict``**, not a ``Mapping``) for domain-shaped attributes that
    do not warrant a typed field (this is also where domain-specific lifecycle
    statuses live, *not* on :class:`RecordStatus`). All
    additive + defaulted.

    **Kinded aliases + the projection invariant.** ``alias_entries`` is a tuple of kinded
    :class:`Alias` VOs and is the **source of truth** for the node's alternate
    surfaces; ``aliases`` (the 0.24.0 bare-``str`` tuple) is its **projection**
    — ``tuple(a.surface for a in alias_entries)``. A ``mode="before"``
    validator pins the dual-source invariant so there is no two-source
    ambiguity:

    - ``alias_entries`` set, ``aliases`` empty/absent ⇒ ``aliases`` is
      **derived** before the model freezes.
    - both set ⇒ ``aliases`` MUST equal the derived projection, else
      ``ValidationError``.
    - ``alias_entries`` empty ⇒ ``aliases`` stands alone (the bare 0.24.0
      case, unchanged).

    The richer kinded set is what an alias-resolution :attr:`GraphQuery.surface`
    seed-source resolves against (adapter-side, exact-after-normalization).

    **Birth-label.** ``extraction_method`` is the open
    string recording *how this node was born* — an authoritative-source label
    supplied by the deployment, or ``"llm_derived:<provider>"`` (for
    example ``"llm_derived:deepseek"``). It is the
    **immutable birth-label**.

    **Identity-corroboration tier.**
    ``corroboration_status`` is the *mutable* entity-grain trust field — the
    ordered :class:`CorroborationStatus` ladder
    (``UNCORROBORATED<CORROBORATED<AUTHORITATIVE``). It is distinct from the
    immutable ``extraction_method`` birth-label: the birth-label says *how*
    the node was born and never changes; the corroboration tier says *how
    trusted its identity is now* and **promotes over time** (loom snaps an
    ``llm_derived`` node from ``UNCORROBORATED`` to ``CORROBORATED``).
    "Mutable" here means *across re-persist / new versions* — ``Entity`` is
    ``frozen=True``, so loom writes a **new** ``Entity`` carrying the promoted
    value rather than mutating this instance in place. ``None ≡
    UNCORROBORATED`` (fail-safe). This is the queryable trust field
    (:attr:`GraphQuery.corroboration_floor`) that **replaces the
    interim ``extraction_method LIKE 'llm_derived:%'`` gate**. The *edge*-grain
    ``verification_status`` (claim outcome) is a separate, still-reserved axis
    — see :class:`RelationshipDetail`.

    **Temporal set.** All seven grains
    (``event_time``/``document_time``/``ingestion_time`` tri-temporal,
    ``valid_from``/``valid_to``/``superseded_by``/``status`` bitemporal),
    all nullable. Meaningful on a node; null temporal is trimmed on the
    wire by ``exclude_none``.

    **Hashability note.** ``metadata: dict`` makes a populated ``Entity``
    unhashable even though the model is ``frozen=True`` — a deliberate,
    verified trade: no consumer set-members an
    ``Entity`` DTO (loom / core / the graph-store adapter all key by the ``str``
    ``entity_id``), so losing instance-hashability costs nothing.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    entity_id: str
    entity_type: str = Field(
        description=(
            "Bundle-defined entity-type name (a value from the active "
            "bundle's type vocabulary; this layer enumerates none of "
            "it). A typed filter value, never a query."
        ),
    )
    name: str = Field(description="Canonical display name for the node.")
    trusted: bool = Field(
        default=True,
        description=(
            "Node-level trust flag (provenance gating). Drives "
            "the World-Graph trust badge and the TRUSTED_ONLY filter."
        ),
    )

    # --- master-data (additive, defaulted) ---
    master_type: str | None = Field(
        default=None,
        description=(
            "Mastered-node classification (the 'Master entities' axis), "
            "or None for a non-master node. A typed filter "
            "value, never a query."
        ),
    )
    aliases: tuple[str, ...] = Field(
        default=(),
        description=(
            "Alternate surface names this node resolved from (bare strings). "
            "The PROJECTION of `alias_entries` when that is set "
            "(tuple(a.surface for a in alias_entries)); stands alone in the "
            "bare 0.24.0 case. Pinned by the projection invariant."
        ),
    )
    alias_entries: tuple[Alias, ...] = Field(
        default=(),
        description=(
            "Kinded aliases — the SOURCE OF TRUTH for the node's alternate "
            "surfaces (each an `Alias(surface, kind)`); `aliases` is its "
            "bare-surface projection. Empty ⇒ the bare `aliases` case. What "
            "an alias-resolution GraphQuery.surface seed-source resolves "
            "against (adapter-side)."
        ),
    )
    extraction_method: str | None = Field(
        default=None,
        description=(
            "Immutable birth-label: HOW this node was born. Open string — "
            "either a deployment-supplied authoritative-source label, or "
            "the `llm_derived:<provider>` convention. "
            "A domain VALUE, never an enum. "
            "Distinct from the MUTABLE identity-corroboration tier "
            "`corroboration_status`: birth-label vs current "
            "trust. No GraphQuery filter on extraction_method; the trust "
            "filter is GraphQuery.corroboration_floor."
        ),
    )
    corroboration_status: CorroborationStatus | None = Field(
        default=None,
        description=(
            "Entity-grain identity-corroboration tier: the "
            "ordered ladder UNCORROBORATED<CORROBORATED<AUTHORITATIVE. The "
            "MUTABLE current-trust field (mutable across re-persist/versions — "
            "loom writes a NEW Entity with the promoted value; this frozen "
            "instance never changes in place), distinct from the immutable "
            "`extraction_method` birth-label. Convention: born from an "
            "authoritative source ⇒ "
            "AUTHORITATIVE; llm_derived-born ⇒ UNCORROBORATED (loom promotes to "
            "CORROBORATED on snap). None ≡ UNCORROBORATED (fail-safe: below "
            "any GraphQuery.corroboration_floor ⇒ excluded). Replaces the "
            "interim extraction_method LIKE 'llm_derived:%' gate."
        ),
    )
    metadata: dict[str, object] | None = Field(
        default=None,
        description=(
            "Open per-node key/value bag for domain-shaped attributes "
            "(dict, not Mapping). Domain statuses (e.g. 'divested') "
            "live here, not on RecordStatus."
        ),
    )

    # --- document-membership SET (additive, bound/lazy) ---
    source_doc_ids: frozenset[str] | None = Field(
        default=None,
        description=(
            "Per-entity source-document membership as a SET (node → {doc_ids}). "
            "A mastered/shared node legitimately appears in "
            "MANY documents ⇒ a SET, never a scalar. The node-grain counterpart "
            "of the edge-grain Relationship.source_doc_id (which STAYS scalar — "
            "the source-graph partition key). Lets loom attribute a relationship-less "
            "(orphan) entity to its document(s). BOUND/LAZY: None by default and "
            "populated ONLY when a caller opts in via "
            "GraphQuery.include_membership, so the whole-graph light-read "
            "(GraphQuery()) pays ~zero (trimmed by exclude_none) and the "
            "light-read guarantee holds on a ~10k-node store. "
            "None ≡ NOT populated/requested; an empty frozenset ≡ populated with "
            "no known document (distinct senses). frozenset (not set) so a "
            "membership-bearing Entity stays hashable when metadata is None."
        ),
    )

    @field_serializer("source_doc_ids")
    def _serialize_source_doc_ids(
        self, value: frozenset[str] | None
    ) -> list[str] | None:
        """Serialize the membership SET sorted. A frozenset dumps in iteration order, which varies
        with PYTHONHASHSEED — the same Entity produced 4 different
        ``hashing.sha256_hex`` digests across 4 hash seeds. Canonical
        hashing sorts dict KEYS but cannot reorder a list value, so
        determinism must be established here, at serialization."""
        if value is None:
            return None
        return sorted(value)

    @model_validator(mode="before")
    @classmethod
    def _pin_alias_projection(cls, data: Any) -> Any:
        """Derive / enforce ``aliases`` as the projection of ``alias_entries``.

        ONE rule, run **before** the model freezes
        (``Entity`` is ``frozen=True``, so the derived ``aliases`` must be set
        here, not in an ``after`` validator). ``alias_entries`` is the source
        of truth:

        - ``aliases`` empty/absent ⇒ set ``aliases`` to the derived projection.
        - ``aliases`` provided AND ``alias_entries`` non-empty ⇒ it MUST equal
          the derived projection, else ``ValueError`` (→ ``ValidationError``).

        Only fires when the input is a mapping carrying ``alias_entries``; a
        malformed ``alias_entries`` is left for field validation to reject with
        a precise per-item error rather than masked here.
        """
        if not isinstance(data, dict):
            return data
        entries = data.get("alias_entries")
        if not entries:
            return data
        try:
            derived = tuple(
                e.surface if isinstance(e, Alias) else e["surface"]
                for e in entries
            )
        except (TypeError, KeyError, AttributeError):
            # Malformed entries — let Alias field validation raise the precise
            # error instead of masking it as a projection mismatch.
            return data
        provided = data.get("aliases")
        if not provided:
            return {**data, "aliases": derived}
        if tuple(provided) != derived:
            raise ValueError(
                "Entity.aliases must equal the projection of alias_entries "
                "(tuple(a.surface for a in alias_entries)) — alias_entries is "
                f"the source of truth. Derived {derived!r} != provided "
                f"{tuple(provided)!r}. Omit `aliases` to derive it, or align "
                "the two."
            )
        return data

    # --- temporal set (all nullable) ---
    event_time: Timestamp | None = Field(
        default=None,
        description="Tri-temporal: when the described event occurred.",
    )
    document_time: Timestamp | None = Field(
        default=None,
        description="Tri-temporal: source document date.",
    )
    ingestion_time: Timestamp | None = Field(
        default=None,
        description="Tri-temporal: when this node was ingested.",
    )
    valid_from: Timestamp | None = Field(
        default=None,
        description=(
            "Bitemporal: inclusive start of the valid "
            "interval; None ⇒ unbounded-below."
        ),
    )
    valid_to: Timestamp | None = Field(
        default=None,
        description=(
            "Bitemporal: exclusive end of the valid "
            "interval; None ⇒ still valid / unbounded-above."
        ),
    )
    superseded_by: str | None = Field(
        default=None,
        description=(
            "Bitemporal: id of the entity that superseded "
            "this one, or None. An entity_id reference — NOT a timestamp."
        ),
    )
    status: RecordStatus | None = Field(
        default=None,
        description=(
            "Bitemporal record state: ACTIVE / SUPERSEDED, "
            "or None when the adapter does not track it."
        ),
    )

    # --- tri-temporal completion (0.33.0) ---
    # Extends the temporal set; the
    # "valid_time" axis IS `valid_from`/`valid_to` above. See the identical
    # block on EvidenceProvenance for the full rationale.
    transaction_time: Timestamp | None = Field(
        default=None,
        description=(
            "When this node was committed to the store — the "
            "transaction-time axis. Distinct from "
            "`ingestion_time` (when the source evidence entered the "
            "pipeline): re-mastering a node writes a new transaction_time "
            "over unchanged evidence. Gated by `extraction.wg9_temporal`."
        ),
    )
    assertion_time: Timestamp | None = Field(
        default=None,
        description=(
            "When the source asserted this node's existence, as "
            "opposed to when it held (`event_time`) or the document's own "
            "date (`document_time`). Gated by `extraction.wg9_temporal`."
        ),
    )

    # --- per-field provenance (0.33.0) ---
    provenance_stamp: dict[str, ProvenanceStamp] | None = Field(
        default=None,
        description=(
            "Field-grain provenance, keyed by the name of the field "
            "on THIS DTO that each stamp describes (e.g. `{'name': {...}, "
            "'master_type': {...}}`). A mastered cross-corpus node "
            "legitimately draws different fields from different source "
            "records, so provenance is per field, not per node. "
            "Gated by `extraction.wg10_provenance`."
        ),
    )

    # --- typed metadata container (0.33.0) ---------------------------------
    typed_metadata: JsonMetadataContainer | None = Field(
        default=None,
        description=(
            "The TYPED sibling of the open `metadata` bag above — "
            "a per-entity-type container naming the type it describes and, "
            "optionally, the registered schema its payload conforms to. "
            "Append-only: `metadata` is unchanged and nothing migrates. "
            "Unrelated to the `typed_metadata()` helper "
            "in `kgspin_interface.resources`, which resolves a Resource's "
            "metadata class. Gated by `extraction.prd057_metadata`."
        ),
    )

    # --- rule provenance (0.47.0) ---------------------------------------
    rule_provenance: RuleProvenanceSummary | None = Field(
        default=None,
        description=(
            "Which ledger event admitted this node (its "
            "`graduation_gate` event), as a RuleProvenanceSummary. None = "
            "not carried (every record before 0.47.0)."
        ),
    )

    # --- master binding (0.50.0) --------------------------------------------
    # The compound key is DERIVED from ``entity_id`` — the node id
    # stays the external master key, so no id migration. The full per-document
    # ``MasterBinding`` lives in the decision sidecar, never inline on the node; the
    # store holds counts, never a mentions array. All defaulted None:
    # every pre-0.50 row validates unchanged.
    authority: str | None = Field(
        default=None,
        description=(
            "The authority half of the compound key (authority, local_id): the "
            "prefix of `entity_id` (`<authority>:<local_id>`), or `prov` for a "
            "provisional node. An open string the coverage declaration names. "
            "None = a pre-0.50 row or an id under no authority."
        ),
    )
    local_id: str | None = Field(
        default=None,
        description=(
            "The authority's own key: the remainder of `entity_id` after "
            "`<authority>:`; for a provisional node, its full-SHA-256 bridge key "
            "(kgspin_interface.master_binding.provisional_local_id). Set together "
            "with `authority`."
        ),
    )
    binding_state: str | None = Field(
        default=None,
        description=(
            "The stored binding summary: `bound:<rule>` or a provisional state "
            "(`ambiguous`, `unmastered:no_match`, `unmastered:out_of_coverage`). "
            "None only on pre-0.50 rows."
        ),
    )
    identity_status: Literal["mastered", "provisional"] | None = Field(
        default=None,
        description=(
            "`provisional` for every non-bound binding state; readers must never "
            "present a provisional node as mastered. None only on pre-0.50 rows."
        ),
    )
    binding_master_version: str | None = Field(
        default=None,
        description=(
            "0.57.0: the MasterSnapshot id an INGEST-TIME binding bound this node "
            "against (the ingest's `IngestResult.bound_with`). Set only beside "
            "`binding_state`; None on an extract-time or pre-0.57 row. Omitted from "
            "the dump while None, so a 0.56.x row re-dumps byte-equal."
        ),
    )
    mention_count: int | None = Field(
        default=None,
        ge=0,
        description=(
            "Stored count of this node's occurrences. The occurrences themselves "
            "are SourceLink rows (target_kind='entity'), never an inline array."
        ),
    )
    doc_count: int | None = Field(
        default=None, ge=0, description="Stored count of documents this node occurs in."
    )

    @model_validator(mode="after")
    def _master_binding_fields_agree(self) -> Entity:
        """The 0.50.0 fields agree with the id and with each other.

        - ``authority`` and ``local_id`` are set together, and are exactly what the
          id derives to (``<authority>:<local_id>``; for ``prov`` the bridge key);
        - ``binding_state`` is a valid summary, and ``identity_status`` matches it
          (``mastered`` iff ``bound:<rule>``);
        - a ``prov`` node is never ``mastered``.
        """
        from kgspin_interface.master_binding import (
            PROVISIONAL_AUTHORITY,
            compound_key,
            is_binding_state_summary,
        )

        if (self.authority is None) != (self.local_id is None):
            raise ValueError("Entity.authority and local_id are set together or not at all")
        if self.authority is not None:
            derived = compound_key(self.entity_id, {self.authority})
            if derived != (self.authority, self.local_id):
                raise ValueError(
                    f"Entity.(authority, local_id) must be derived from entity_id "
                    f"{self.entity_id!r}: got {(self.authority, self.local_id)!r}, "
                    f"derived {derived!r}"
                )
        if self.binding_state is not None:
            if not is_binding_state_summary(self.binding_state):
                raise ValueError(f"Entity.binding_state {self.binding_state!r} is not a summary")
            expected = "mastered" if self.binding_state.startswith("bound:") else "provisional"
            if self.identity_status != expected:
                raise ValueError(
                    f"Entity.identity_status must be {expected!r} for binding_state "
                    f"{self.binding_state!r}; got {self.identity_status!r}"
                )
        if self.authority == PROVISIONAL_AUTHORITY and self.identity_status == "mastered":
            raise ValueError("a provisional node is never presented as mastered")
        if self.binding_master_version is not None:
            from kgspin_interface.provenance import master_version_problem

            if self.binding_state is None:
                raise ValueError(
                    "Entity.binding_master_version is set only beside binding_state "
                    f"(got {self.binding_master_version!r} with no binding_state)"
                )
            problem = master_version_problem(self.binding_master_version)
            if problem:
                raise ValueError(f"Entity.binding_master_version: {problem}")
        return self

    # No return annotation on purpose (see EvidenceProvenance above).
    @model_serializer(mode="wrap")
    def _omit_unset_binding_master_version(self, handler: SerializerFunctionWrapHandler):  # type: ignore[no-untyped-def]
        """0.57.0: ``binding_master_version`` is absent from the dump while None, never null,
        so a 0.56.x reader (``extra="forbid"`` on a copy of this model) still reads the row."""
        data = handler(self)
        if isinstance(data, dict) and data.get("binding_master_version", ...) is None:
            del data["binding_master_version"]
        return data


class Relationship(BaseModel):
    """A directed edge in a :class:`GraphView` — light, no evidence body.

    The view carries the edge *identity* (``subject_id``, ``predicate``,
    ``object_id``) plus ``rel_id``, the ``trusted`` flag, and
    ``source_doc_id`` — which is all the graph render *and the
    source-graph partition* need. The full evidence (sentence + span) is
    fetched lazily on edge-click via :meth:`GraphStore.get_relationship`,
    which returns the heavier :class:`RelationshipDetail`. Keeping the
    view edge light is what lets a large subgraph render without dragging
    every evidence quote across the port.

    **Why ``source_doc_id`` is on the light edge.** loom
    partitions a :class:`GraphView` into per-document *source-graphs* to
    build its graph-of-graphs. Without the document id on the view edge,
    loom would have to call :meth:`GraphStore.get_relationship` once per
    edge to recover it — an N+1 across the port, which the contract
    forbids. So the **doc id** (and only the doc id — an id reference, not
    the sentence/span body) is promoted from
    :class:`EvidenceProvenance.source_doc_id` onto the light edge. The
    edge stays light and IDs-as-comms compliant; the full evidence body
    remains a lazy by-id fetch.

    **Temporal set.** Carries the same seven nullable
    temporal grains as the other shapes so the *valid-time* read
    (``GraphQuery.as_of``) can be answered against the light view edge
    without an N+1 back to :class:`RelationshipDetail`. All default to
    ``None`` and are trimmed on the wire by ``exclude_none``: a
    null-temporal whole-graph bulk read (``GraphQuery()``) pays ~zero for
    these fields, keeping the light edge light.

    **No ``confidence`` here.** ``confidence`` lives on
    :class:`RelationshipDetail` only. As a non-null float it could not be
    trimmed by ``exclude_none`` from the whole-graph bulk read, and no
    light-edge consumer needs it yet; it is re-added to the light edge
    later *with* a named consumer (render-weight / the deferred calibrated
    floor-filter).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    rel_id: str
    subject_id: str
    predicate: str = Field(
        description=(
            "Bundle-defined predicate name. A domain VALUE, never an "
            "enum — the vocabulary is declared by the bundle that "
            "produced the edge, not by this contract layer. A typed "
            "filter value, never a query."
        ),
    )
    object_id: str
    trusted: bool = Field(
        default=True,
        description="Edge-level trust flag (provenance gating).",
    )
    source_doc_id: str | None = Field(
        default=None,
        description=(
            "Id of the source document this edge was extracted from — the "
            "source-graph partition key loom needs to assemble its "
            "graph-of-graphs without an N+1. An id "
            "reference only (the doc id promoted from "
            "EvidenceProvenance.source_doc_id); the sentence/span body "
            "stays in the lazy by-id RelationshipDetail. None when the "
            "adapter cannot attribute the edge to a single document. "
            "STAYS SCALAR: this is the source-graph "
            "partition key — one extracted edge belongs to exactly one "
            "document, so loom assembles its graph-of-graphs without an N+1. A "
            "multi-doc relationship is a VIEW-EMERGENT property that surfaces "
            "after rel-aggregation at render time, NOT a contract change; the "
            "SET lives on the NODE (Entity.source_doc_ids), never on the edge."
        ),
    )

    # --- temporal set (all nullable) ---
    event_time: Timestamp | None = Field(
        default=None,
        description="Tri-temporal: when the related event occurred.",
    )
    document_time: Timestamp | None = Field(
        default=None,
        description="Tri-temporal: source document date.",
    )
    ingestion_time: Timestamp | None = Field(
        default=None,
        description="Tri-temporal: when this edge was ingested.",
    )
    valid_from: Timestamp | None = Field(
        default=None,
        description=(
            "Bitemporal: inclusive start of the valid "
            "interval; None ⇒ unbounded-below."
        ),
    )
    valid_to: Timestamp | None = Field(
        default=None,
        description=(
            "Bitemporal: exclusive end of the valid "
            "interval; None ⇒ still valid / unbounded-above."
        ),
    )
    superseded_by: str | None = Field(
        default=None,
        description=(
            "Bitemporal: id of the relationship that "
            "superseded this one, or None. A rel_id reference — NOT a "
            "timestamp."
        ),
    )
    status: RecordStatus | None = Field(
        default=None,
        description=(
            "Bitemporal record state: ACTIVE / SUPERSEDED, "
            "or None when the adapter does not track it."
        ),
    )

    # --- tri-temporal completion (0.33.0) ---
    transaction_time: Timestamp | None = Field(
        default=None,
        description=(
            "When this edge was committed to the store — the "
            "transaction-time axis. Distinct from "
            "`ingestion_time`. Gated by `extraction.wg9_temporal`."
        ),
    )
    assertion_time: Timestamp | None = Field(
        default=None,
        description=(
            "When the source asserted this edge, as opposed to when "
            "the described relation held (`event_time`) or the document's "
            "own date (`document_time`). Gated by "
            "`extraction.wg9_temporal`."
        ),
    )

    # --- per-field provenance (0.33.0) ---
    provenance_stamp: dict[str, ProvenanceStamp] | None = Field(
        default=None,
        description=(
            "Field-grain provenance, keyed by the name of the field "
            "on THIS DTO that each stamp describes. "
            "Gated by `extraction.wg10_provenance`."
        ),
    )

    # --- assertion semantics (0.33.0) ---
    assertion_semantics: AssertionSemantics | None = Field(
        default=None,
        description=(
            "Polarity / quantification / modality qualifying this "
            "edge AS AN ASSERTION — a negated, hedged, conditional or "
            "class-scoped claim is not the same fact as a flat one. None ⇒ "
            "not assessed, which consumers must NOT collapse into "
            "'positive, actual, specific'. Gated by "
            "`extraction.wg11_assertion`."
        ),
    )

    # --- typed metadata container (0.33.0) ---------------------------------
    typed_metadata: JsonMetadataContainer | None = Field(
        default=None,
        description=(
            "Per-relation-type typed metadata container, naming "
            "the relation type it describes and, optionally, the registered "
            "schema its payload conforms to. Append-only sibling — no "
            "existing field is renamed or mutated. Gated by "
            "`extraction.prd057_metadata`."
        ),
    )

    @model_validator(mode="after")
    def _rollup_projection_has_its_shape(self) -> Relationship:
        # 0.60.0 (experimental): a container with the relationship-fields schema name is a
        # projection of the fact's roll-up; a malformed one is refused.
        if self.typed_metadata is not None:
            from kgspin_interface.relationship_fields import check_rollup_container

            check_rollup_container(self.typed_metadata)
        return self


class FactAssertion(BaseModel):
    """One assertion of a fact: one admitted extraction row behind a :class:`RelationshipDetail`.

    0.53.0. Under the world-store model the fact is the
    identity (``rel_id``) and each admitted row that asserts it is an assertion with its own
    evidence. A document can assert one fact several times, in different sentences; every
    assertion's evidence is on the wire, and a store links each one.

    ``provenance`` is the row's evidence (``None`` when it has no quotable sentence, as on the
    fact); ``confidence`` its raw extraction confidence; ``ledger_event_id`` the decision that
    admitted it, a key of :attr:`kgspin_interface.ingest.ExtractDocument.decisions` (``None`` when
    the producer recorded none). Several assertions may share one event.

    ``typed_metadata`` (0.60.0, experimental) holds the relationship fields this sentence states;
    see :mod:`kgspin_interface.relationship_fields`. Each field's raw text must slice out of this
    assertion's own located sentence.
    An empty slot is omitted under ``exclude_none`` and is ``None`` in a plain dump.
    ``model_copy(update=...)`` skips this validation; re-validate a copied assertion.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    provenance: EvidenceProvenance | None = Field(
        default=None,
        description="Source-text evidence for this assertion, or None (no quotable sentence).",
    )
    confidence: float | None = Field(
        default=None,
        description="Raw extraction confidence of this assertion, or None.",
    )
    ledger_event_id: str | None = Field(
        default=None,
        min_length=1,
        description="The ledger event that admitted this assertion, or None.",
    )
    # --- relationship fields (0.60.0, experimental) -------------------------
    typed_metadata: JsonMetadataContainer | None = Field(
        default=None,
        description=(
            "Experimental: the relationship fields this sentence states (when, tense, "
            "version, amount, title), as a container with schema_ref "
            "`kgspin.rel_fields.v0-experimental` and an `AssertionFields` payload. Each "
            "entry's raw text must slice out of this assertion's own located sentence. "
            "None = no fields. Gated by the same metadata flag as the fact's own slot."
        ),
    )

    @model_validator(mode="after")
    def _fields_read_from_the_sentence(self) -> FactAssertion:
        if self.typed_metadata is not None:
            from kgspin_interface.relationship_fields import check_assertion_fields

            check_assertion_fields(self)
        return self


class RelationshipDetail(BaseModel):
    """The by-id provenance envelope for a single edge (edge-click → evidence).

    Returned by :meth:`GraphStore.get_relationship` and
    :meth:`GraphStore.get_relationship_by_edge`. Carries the edge
    identity plus the port's provenance envelope:
    ``{ provenance: EvidenceProvenance | None, trusted: bool }``.

    ``provenance is None`` is a legitimate value — an edge may be trusted
    on structural grounds (e.g. an authority-list anchor) without a
    single quotable sentence. ``None`` therefore means "no source
    sentence to show," NOT "untrusted"; the two are independent, which is
    why ``trusted`` is its own field.

    **``confidence`` is present.** It is the edge's **raw extraction confidence** — the
    float core already emits per edge (the first-class ``confidence``
    column). It lives on this *persisted* shape (and only here, not on the
    light :class:`Relationship`) so the adapter has a
    field to round-trip it through. The *calibrated
    confidence-floor filter* — a future ``GraphQuery`` trust axis — remains
    a **named deferral**.

    **Temporal set.** The same seven nullable grains
    the other shapes carry — this is the *persisted* edge shape, so the
    temporal grains are recorded here at persist time and round-trip
    through the adapter. Null temporal is trimmed on the wire by
    ``exclude_none``.

    **Still reserved (NOT present): the edge-grain
    ``verification_status``.** Its future enum
    ``{UNVERIFIED, VERIFIED_SUPPORTED, VERIFIED_INCORRECT}`` is pinned onto this edge's
    provenance block — the *claim-outcome* axis (did this relationship turn
    out true?), pending a gold-set evaluation protocol. It is **not**
    the entity-grain identity-corroboration tier (that is the now-present
    :class:`CorroborationStatus` on :class:`Entity` — the two axes are
    orthogonal; splitting them resolved an earlier collision).
    ``extra="forbid"`` rejects ``verification_status`` until that protocol
    adds it to the contract on purpose.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    rel_id: str
    subject_id: str
    predicate: str
    object_id: str
    provenance: EvidenceProvenance | None = Field(
        default=None,
        description=(
            "Source-text evidence for the edge, or None when the edge "
            "has no single quotable sentence. None != untrusted."
        ),
    )
    trusted: bool = Field(
        default=True,
        description="Edge-level trust flag (provenance gating).",
    )
    confidence: float | None = Field(
        default=None,
        description=(
            "Raw per-edge extraction confidence (the first-class "
            "`confidence` column), or None when the adapter has none. NOT "
            "the calibrated score — that floor-filter is a named "
            "deferred GraphQuery trust axis. Persisted-shape only (not on "
            "the light Relationship)."
        ),
    )

    # --- temporal set (all nullable) ---
    event_time: Timestamp | None = Field(
        default=None,
        description="Tri-temporal: when the related event occurred.",
    )
    document_time: Timestamp | None = Field(
        default=None,
        description="Tri-temporal: source document date.",
    )
    ingestion_time: Timestamp | None = Field(
        default=None,
        description="Tri-temporal: when this edge was ingested.",
    )
    valid_from: Timestamp | None = Field(
        default=None,
        description=(
            "Bitemporal: inclusive start of the valid "
            "interval; None ⇒ unbounded-below."
        ),
    )
    valid_to: Timestamp | None = Field(
        default=None,
        description=(
            "Bitemporal: exclusive end of the valid "
            "interval; None ⇒ still valid / unbounded-above."
        ),
    )
    superseded_by: str | None = Field(
        default=None,
        description=(
            "Bitemporal: id of the relationship that "
            "superseded this one, or None. A rel_id reference — NOT a "
            "timestamp."
        ),
    )
    status: RecordStatus | None = Field(
        default=None,
        description=(
            "Bitemporal record state: ACTIVE / SUPERSEDED, "
            "or None when the adapter does not track it."
        ),
    )

    # --- tri-temporal completion (0.33.0) ---
    transaction_time: Timestamp | None = Field(
        default=None,
        description=(
            "When this edge was committed to the store — the "
            "transaction-time axis. Distinct from "
            "`ingestion_time`. Gated by `extraction.wg9_temporal`."
        ),
    )
    assertion_time: Timestamp | None = Field(
        default=None,
        description=(
            "When the source asserted this edge, as opposed to when "
            "the described relation held (`event_time`) or the document's "
            "own date (`document_time`). Gated by "
            "`extraction.wg9_temporal`."
        ),
    )

    # --- per-field provenance (0.33.0) ---
    provenance_stamp: dict[str, ProvenanceStamp] | None = Field(
        default=None,
        description=(
            "Field-grain provenance, keyed by the name of the field "
            "on THIS DTO that each stamp describes. Complements — never "
            "replaces — the evidence bodies this detail view already "
            "carries. Gated by `extraction.wg10_provenance`."
        ),
    )

    # --- assertion semantics (0.33.0) ---
    assertion_semantics: AssertionSemantics | None = Field(
        default=None,
        description=(
            "Polarity / quantification / modality qualifying this "
            "edge as an assertion. None ⇒ not assessed, NOT 'positive, "
            "actual, specific'. Gated by `extraction.wg11_assertion`."
        ),
    )

    # --- typed metadata container (0.33.0) ---------------------------------
    typed_metadata: JsonMetadataContainer | None = Field(
        default=None,
        description=(
            "Per-relation-type typed metadata container. "
            "Append-only sibling — no existing field is renamed or mutated. "
            "Gated by `extraction.prd057_metadata`."
        ),
    )

    # --- rule provenance (0.47.0) ---------------------------------------
    rule_provenance: RuleProvenanceSummary | None = Field(
        default=None,
        description=(
            "Which ledger event admitted this edge (its "
            "`edge_admission` event), as a RuleProvenanceSummary. Persisted "
            "shape only, like `confidence`. None = not carried (every record "
            "before 0.47.0)."
        ),
    )

    # --- fact assertions (0.53.0) -------------------------------------------
    assertions: tuple[FactAssertion, ...] | None = Field(
        default=None,
        min_length=1,
        description=(
            "Every assertion of this fact in the source document, each with "
            "its own evidence, confidence and decision event; the lead "
            "assertion first, and `provenance` is the lead's (kept for "
            "readers before 0.53.0). A store links every assertion. None = "
            "not carried (every record before 0.53.0)."
        ),
    )

    @model_validator(mode="after")
    def _lead_assertion_is_the_provenance(self) -> RelationshipDetail:
        if self.assertions and self.assertions[0].provenance != self.provenance:
            raise ValueError(
                f"relationship {self.rel_id!r}: assertions[0] is the lead assertion; its "
                "provenance must equal the relationship's `provenance`"
            )
        return self

    @model_validator(mode="after")
    def _fields_roll_up_from_the_assertions(self) -> RelationshipDetail:
        if self.assertions or self.typed_metadata is not None:
            from kgspin_interface.relationship_fields import check_fact_fields

            try:
                check_fact_fields(self)
            except ValueError as exc:
                raise ValueError(f"relationship {self.rel_id!r}: {exc}") from exc
        return self


class GraphView(BaseModel):
    """A subgraph projection — the result of a traversal or typed query.

    What ``neighbors`` and ``query`` return, and what the World-Graph
    canvas renders: a set of typed :class:`Entity` nodes and the light
    :class:`Relationship` edges among them. Evidence for any edge is one
    ``get_relationship`` call away — it is deliberately not inlined here
    (see :class:`Relationship`).

    **Wire-weight contract.** When an adapter serializes a
    :class:`GraphView` (or any DTO in this module) it MUST dump with
    ``exclude_none=True``. The seven temporal grains and the master-data
    fields all default to ``None``/empty, so a null-temporal whole-graph
    bulk read (``GraphQuery()``) carries ~zero extra bytes for them — the
    light edge stays light. This is a requirement *of the adapter*, asserted
    against the DTOs by the contract test's ``exclude_none`` round-trip.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    entities: tuple[Entity, ...] = Field(default=())
    relationships: tuple[Relationship, ...] = Field(default=())


class NeighborhoodView(BaseModel):
    """A BUDGETED subgraph projection — what :meth:`GraphStore.neighborhood_subgraph` returns.

    A :class:`GraphView` says what it contains. This says what it contains
    **and what it left out**, which is the whole reason it exists as a
    separate shape: an exploration surface renders a bounded window onto a
    graph that is larger than the window, and a window that cannot declare
    its own remainder is indistinguishable from a complete answer. The
    caller can therefore render "showing 2 hops · 69 nodes · 19 more beyond
    this view" from the read itself rather than inferring it — and a
    consumer that forgets to look still cannot mistake truncation for
    exhaustion, because ``complete`` states it in one boolean.

    The remainder is reported on three independent axes, because they are
    three different reasons a node is missing and an operator debugging a
    thin canvas needs to know which one bit:

    * ``nodes_beyond_hops`` — reachable, but further than ``hops``. Grows
      when the traversal depth is the binding constraint.
    * ``nodes_beyond_budget`` / ``edges_beyond_budget`` — within the hop
      bound and matched, but cut by ``node_budget``/``edge_budget``.
    * ``hops_traversed`` < the requested hops — the traversal ran out of
      graph before it ran out of budget (the neighborhood is genuinely
      finite), which is the one case where a smaller number is GOOD news.

    Nodes are ordered by hop proximity to the seeds (seeds first), so a
    budget cut keeps the closest neighborhood rather than an arbitrary
    slice — the truncation is deterministic and centre-preserving.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    entities: tuple[Entity, ...] = Field(default=())
    relationships: tuple[Relationship, ...] = Field(default=())
    seed_ids: tuple[str, ...] = Field(
        default=(),
        description=(
            "The seeds this neighborhood expanded from, echoed back so a "
            "rendered view can mark its centre without re-deriving it."
        ),
    )
    hops_requested: int = Field(
        default=0,
        ge=0,
        description="The hop bound asked for (after adapter clamping).",
    )
    hops_traversed: int = Field(
        default=0,
        ge=0,
        description=(
            "Hops that actually yielded new nodes. Less than hops_requested "
            "⇒ the neighborhood is fully enclosed within this view's depth."
        ),
    )
    nodes_beyond_hops: int = Field(
        default=0,
        ge=0,
        description=(
            "DISTINCT nodes adjacent to this view but further than the hop "
            "bound — the 'N more beyond this view' count. 0 ⇒ the rendered "
            "component has no unexplored frontier at this depth."
        ),
    )
    nodes_beyond_budget: int = Field(
        default=0,
        ge=0,
        description=(
            "Nodes inside the hop bound that node_budget cut. Reported "
            "separately from nodes_beyond_hops: one is a depth limit, the "
            "other a size limit, and conflating them hides which to raise."
        ),
    )
    edges_beyond_budget: int = Field(
        default=0,
        ge=0,
        description="Edges among the RETURNED nodes that edge_budget cut.",
    )
    complete: bool = Field(
        default=True,
        description=(
            "True ⇔ nothing was withheld on any axis (no frontier beyond the "
            "hops, no budget cut). The single boolean a renderer must honor "
            "before presenting this view as the whole neighborhood."
        ),
    )


# ---------------------------------------------------------------------------
# Write DTO — the persist payload
# ---------------------------------------------------------------------------


class GraphWithProvenance(BaseModel):
    """The persist payload: entities + relationships + the provenance triple.

    Passed to :meth:`GraphStore.persist`. Entities and relationships are
    the typed nodes/edges to write; ``provenance_triple`` is the
    fleet-wide artifact-identity triple (``ProvenanceTriple``) stamped on
    every graph artifact by fleet policy — "date timestamps lie,
    triples don't." Relationships carry their evidence envelope here
    (:class:`RelationshipDetail`) because persistence is exactly when the
    source sentence/span — and the edge ``confidence`` and temporal set —
    must be recorded.

    **Wire-weight contract.** Serialize with ``exclude_none=True``: the
    additive master-data + temporal fields default to ``None``/empty, so a
    persist payload that does not set them pays ~zero on the wire.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    entities: tuple[Entity, ...] = Field(default=())
    relationships: tuple[RelationshipDetail, ...] = Field(default=())
    provenance_triple: ProvenanceTriple


# ---------------------------------------------------------------------------
# Mention-incidence collection — the document is the hidden entity. A
# SEPARATE graph-store collection, parallel to the document-membership flow;
# NEVER the ent/rel tables (the entity-entity topology stays
# hard-extracted-relationships-only). These are the typed shapes the incidence
# write/read surface on :class:`GraphStore` traffics in.
# ---------------------------------------------------------------------------


class MentionVoteProvenance(BaseModel):
    """OPTIONAL per-occurrence vote/affirmation provenance.

    The vote-mode typer records *which typing-source components affirmed* an
    unattached mention's type. This is treatment-arm provenance:
    **baseline-arm mentions carry NONE** — the whole block is absent
    (:attr:`MentionOccurrence.vote_provenance` is ``None``), never
    present-and-empty. That ``None`` ≠ empty distinction is load-bearing:
    the contract pins ``typing_sources`` as *the sole difference
    between the two measurement arms*, so "no vote provenance at all"
    (baseline) and "voted, by these sources" (treatment) must be
    distinguishable at the type level — exactly the ``None`` ≠ empty
    discipline :attr:`Entity.source_doc_ids` uses.

    A nested model (rather than a bare field on the occurrence) is the
    additive extension point: further affirmation detail the core
    emission layer owns lands here later without touching the occurrence
    shape — the same reserved/additive posture the rest of this module uses.

    ``typing_sources`` are component references in the
    ``kgspin_interface.bundle`` typing-source grammar, carried
    here **as values**; the contract carries the attribution, it does not
    re-validate the grammar (the port stays domain-agnostic).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    typing_sources: tuple[str, ...] = Field(
        default=(),
        description=(
            "Typing-source components that affirmed this mention's type (the "
            "component-ref grammar, carried as VALUES). The vote "
            "attribution: typing_sources is the "
            "sole difference between arms. A PRESENT block with an empty "
            "tuple means 'voted, no source recorded'; ABSENCE of the whole "
            "block (vote_provenance is None) means 'baseline arm — no vote at "
            "all'. Two distinct senses."
        ),
    )


class MentionOccurrence(BaseModel):
    """One ``(surface, span, type)`` occurrence inside a :class:`MentionIncidence`.

    The provenance payload of an incidence is a list of these — the per-span
    evidence that a surface was mentioned. **The incidence key is the
    ``(doc_id, canonical_id)`` PAIR, never the span**: a
    document repeating one entity's name forty times in a boilerplate section
    is ONE incidence with forty occurrences, not forty incidences — the
    boilerplate-gaming surface is
    closed at the grain (shared-incidence density counts distinct
    ``(doc, canonical_id)`` pairs, never spans).

    - ``surface`` — the literal surface string mentioned, as it appears.
    - ``span`` — where in the document it sits, as the module's char-offset
      :class:`SourceSpan` VO (reused — not a new span type).
    - ``entity_type`` — the bundle-defined type the mention was typed as (the
      "type" of the ``(surface, span, type)`` triple). A domain VALUE, never a
      query — the same domain-agnostic posture as :attr:`Entity.entity_type`.
    - ``vote_provenance`` — OPTIONAL vote/affirmation provenance; ``None`` on
      the baseline arm (see :class:`MentionVoteProvenance`). Trimmed by
      ``exclude_none`` when absent.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    surface: str = Field(description="The literal surface string mentioned.")
    span: SourceSpan = Field(
        description=(
            "Char-offset span of the occurrence — the module's SourceSpan VO "
            "(reused, not a new span type)."
        ),
    )
    entity_type: str = Field(
        description=(
            "Bundle-defined type the mention was typed as (the 'type' of the "
            "(surface, span, type) triple). A domain VALUE, never a query."
        ),
    )
    vote_provenance: MentionVoteProvenance | None = Field(
        default=None,
        description=(
            "OPTIONAL vote/affirmation provenance. None ⇒ "
            "baseline-arm mention (no vote provenance at all); a present block "
            "⇒ treatment-arm, carrying the affirming typing_sources. Trimmed "
            "by exclude_none when absent."
        ),
    )


class MentionIncidence(BaseModel):
    """A resolved mention-incidence — the durable record of the SEPARATE
    collection. *The document is the hidden entity.*

    An entity that fails zero-orphan **survives as an incidence, not a node**,
    iff its surface resolved to a canonical identity — resolution, not
    confidence, is the admission gate. The co-mention structure is
    entity×document bipartite; an "edgeless entity" is only edgeless in the
    entity-entity projection. An incidence is one ``(doc_id, canonical_id)``
    pair together with the span evidence that produced it.

    **Key = (doc_id, canonical_id) — PER-PAIR, never per-span**. Spans
    live in :attr:`occurrences` (the provenance payload). Re-incorporation is
    **delete-and-rewrite per doc** (idempotent) via
    :meth:`GraphStore.materialize_incidences`; incidence cleanup is explicitly
    in the regenerate scope (the regenerate-regresses-graph defect lives in
    exactly this flow).

    - ``doc_id`` — the source document the mentions came from. Half the key.
    - ``canonical_id`` — the master / offering-alias canonical identity the
      surface resolved to (the *mastered* id, joinable to
      :attr:`Entity.entity_id`). Half the key. Unresolved mentions are dropped
      loom-side and never become incidences.
    - ``occurrences`` — the ``(surface, span, type)`` provenance payload; ≥1 by
      construction (an incidence exists because ≥1 mention resolved).
    - ``resolution_universe_fingerprint`` — the **universe-version stamp**: the
      content fingerprint of the FULL resolution universe (masters + offering
      aliases) the incidence was resolved under. Resolution is
      universe-relative — the same surface may resolve differently under a
      different universe — so an incidence is only meaningful paired with the
      fingerprint it was resolved against; a consumer gates on this (any
      universe delta invalidates a measurement run).

    **This is the RESOLVED, universe-versioned projection**. The durable
    cached artifact on the *extraction* side is the UNRESOLVED
    ``unattached_mentions`` (core-owned, universe-independent,
    fingerprint-stable); ``MentionIncidence`` is the DERIVED projection
    computed at incorporation (loom-side, where the resolution gate lives).
    This contract is the shape that projection materializes into and crosses
    the port as.

    Frozen + ``extra="forbid"`` like every wire shape in this module.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    doc_id: str = Field(
        description="Source document id — half the (doc_id, canonical_id) key.",
    )
    canonical_id: str = Field(
        description=(
            "The canonical identity the surface resolved to (mastered id, "
            "joinable to Entity.entity_id) — half the key. A typed value, "
            "never a query."
        ),
    )
    occurrences: tuple[MentionOccurrence, ...] = Field(
        min_length=1,
        description=(
            "The (surface, span, type) provenance payload — ≥1 occurrence (an "
            "incidence exists because ≥1 mention resolved). MANY occurrences ⇒ "
            "still ONE incidence: density counts distinct (doc, canonical_id) "
            "pairs, never spans."
        ),
    )
    resolution_universe_fingerprint: str = Field(
        min_length=1,
        description=(
            "Universe-version stamp: content "
            "fingerprint of the FULL resolution universe (masters + offering "
            "aliases) this incidence was resolved under. Resolution is "
            "universe-relative; a consumer gates on this (any universe delta "
            "invalidates a run). Non-empty — an incidence resolved under NO "
            "universe is a contradiction."
        ),
    )


class DocumentReferenceSet(BaseModel):
    """The answer to "which documents reference this canonical id" — the UNION
    of membership and incidence.

    Returned by the **single sanctioned accessor**
    :meth:`GraphStore.referencing_documents`. ``document_ids`` is the union of
    two populations that answer the same question for different node classes:

    - **membership** — :attr:`Entity.source_doc_ids` (docs where the
      canonical id appears as an in-graph, possibly edgeless entity), and
    - **incidence** — the mention-incidence collection (docs where it appears only
      as a resolved mention, keyed by ``canonical_id``).

    Consumers MUST read doc-reference truth through THIS accessor; **direct
    dual reads of the two sources are forbidden** — read separately they
    silently diverge (a doc present in one but not the other), and reconciling
    them at every call site is exactly the bug the single surface exists to
    prevent. The interface is where that rule becomes a type: there is no
    method that returns a membership-only or incidence-only doc set for this
    question.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    canonical_id: str = Field(
        description="The canonical id this document set answers for.",
    )
    document_ids: frozenset[str] = Field(
        description=(
            "UNION of membership (Entity.source_doc_ids) and incidence "
            "(MentionIncidence by canonical_id) doc ids — deduped. The "
            "sanctioned doc-reference truth; never assembled from dual reads."
        ),
    )

    @field_serializer("document_ids")
    def _serialize_document_ids(self, value: frozenset[str]) -> list[str]:
        """Serialize the union set SORTED for determinism. A frozenset dumps in
        PYTHONHASHSEED-varying order, so canonical hashing of an artifact carrying this set would be
        non-deterministic. Sort at serialization — exactly as
        :meth:`Entity._serialize_source_doc_ids` does for the membership SET."""
        return sorted(value)


class IncidenceStoreStats(BaseModel):
    """Store-wide aggregates over the incidence collection. Returned by
    :meth:`GraphStore.incidence_store_stats`.

    Stitch-candidate scoring ranks candidate joins by an
    inverse-document-frequency term ``idf(e) = ln(N / df(e))``, where ``df(e)``
    (an entity's document frequency) is
    ``len(referencing_documents({e}).document_ids)`` and **N** is the
    store-wide distinct-reference-doc count. ``df`` is per-entity and derivable
    from the 0.29.0 accessor; **N is a store aggregate that cannot be gotten
    without enumerating every doc — a forbidden collection scan — so it is
    surfaced here as a maintained value.**

    - ``n_reference_docs`` (**N**) — the count of **distinct ``doc_id``s in the
      unified membership ∪ incidence relation**: a document that references ≥1
      entity, whether through membership (:attr:`Entity.source_doc_ids`)
      or the incidence collection.

      **N is the SAME population ``df(e)`` is counted
      over** — the exact relation :meth:`GraphStore.referencing_documents`
      draws from, aggregated store-wide. It is **NOT** all-docs-ever-ingested
      and **NOT** the corpus document count. This is load-bearing: because
      ``referencing_documents({e}).document_ids`` is a subset of that same
      relation, ``df(e) ≤ N`` holds for every ``e``, which is exactly what
      keeps ``idf = ln(N / df) ≥ 0`` across its whole domain. If N
      and ``df`` were drawn from different populations, ``df ≤ N`` could break
      and ``idf`` could go negative — defeating the guarantee.

    - ``store_revision`` — the incidence-store revision stamp. Shipped
      here so a stitch-candidate score payload and the N it was computed against carry
      the **same** revision (a stale N vs a fresh score is a silent skew).

    **Maintenance obligation (stated for contract honesty; implemented by the
    adapter, not here):** the adapter maintains ``n_reference_docs``
    **incrementally on the delete-and-rewrite write path**
    (:meth:`GraphStore.materialize_incidences`) — this read returns the
    maintained aggregate, **never a scan**. The in-memory fake computes it
    honestly from its relation so the ``df ≤ N`` invariant is testable at the
    interface without the adapter.

    Frozen + ``extra="forbid"`` like every wire shape in this module.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    n_reference_docs: int = Field(
        ge=0,
        description=(
            "N — count of DISTINCT doc_ids in the unified membership ∪ "
            "incidence relation (a doc referencing ≥1 entity via "
            "Entity.source_doc_ids or the incidence collection). The "
            "SAME population df(e) is counted over — NOT "
            "all-docs-ever-ingested, NOT the corpus doc count. Guarantees "
            "df(e) ≤ N ⇒ idf = ln(N/df) ≥ 0. Maintained "
            "incrementally at incorporation time by the adapter — never a scan."
        ),
    )
    store_revision: str = Field(
        min_length=1,
        description=(
            "The incidence-store revision stamp. Shipped alongside N "
            "so a stitch-candidate score payload and the N it used carry the same "
            "revision. Non-empty."
        ),
    )


# ---------------------------------------------------------------------------
# Typed query enums
# ---------------------------------------------------------------------------


class TrustFilter(StrEnum):
    """How a query treats edge/node trust (provenance gating).

    This is the binary the World-Graph "trusted only" toggle needs. The
    edge's *raw* extraction confidence is carried on
    :attr:`RelationshipDetail.confidence`. What remains deferred is the
    graded **calibrated confidence-floor filter**: a *typed numeric* trust
    axis on :class:`GraphQuery` (drop edges below a score), never a query
    string.
    """

    ANY = "any"
    """Include trusted and untrusted elements."""

    TRUSTED_ONLY = "trusted_only"
    """Include only elements with ``trusted is True``."""


class EdgeDirection(StrEnum):
    """Traversal/edge direction relative to the seed node(s).

    Mirrors ``join_spec.capabilities.HopDirection`` semantics so a lens
    and a direct query speak the same direction vocabulary.
    """

    OUTGOING = "outgoing"
    """Edges where a seed is the subject."""

    INCOMING = "incoming"
    """Edges where a seed is the object."""

    EITHER = "either"
    """Edges in either direction."""


# ---------------------------------------------------------------------------
# GraphQuery — the typed query object (the load-bearing constraint)
# ---------------------------------------------------------------------------


class GraphQuery(BaseModel):
    """A fully typed graph query — **never** a passthrough query string.

    Every field below is a typed *value* (an id, a type-name, an enum, a
    bounded int). None of them is a raw backend query: there is no
    ``where`` clause, no engine query body of any dialect, no
    free-form expression. The adapter translates this object into
    whatever language its engine speaks; callers never see that language.
    That is the port's watertight guarantee, enforced
    structurally by ``tests/test_graph_store_contract.py``.

    **Sanctioned whole-graph bulk read.** The empty/default
    query — ``GraphQuery()`` with empty ``seed_ids``, ``node_types``, and
    ``edge_types`` and ``limit=None`` — is the **explicit, supported
    bulk-read**: a single :meth:`GraphStore.query` call returns the full
    :class:`GraphView` (every entity + every light edge, each edge already
    carrying its :attr:`Relationship.source_doc_id`). loom uses this one
    call to load the whole graph and partition it into source-graphs
    locally — there is **no N+1** and no need to page or fan out per node.
    An adapter MAY still apply its own configured ceiling,
    but the contract intent of the empty query is "give me everything in
    one shot."

    The fields express exactly what the World-Graph does today:

    - ``seed_ids`` — the focus node(s) the query expands from. Empty ⇒ a
      pure type/lens filter with no anchor ("every node of type X").
    - ``surface`` — a **domain-agnostic alias-resolution seed-source**.
      A normalized surface string; the adapter
      resolves it to entity-ids via its indexed alias table
      (**exact-after-normalization** — not substring, not fuzzy) and those ids
      **UNION** ``seed_ids`` to form the seed set. Empty
      resolution (the surface matches no alias) contributes no seeds — so a
      query whose *only* seed source is a ``surface`` that resolves to nothing
      yields an **empty** :class:`GraphView` (it is not "ignore the filter").
      The existing ``master_type`` / ``master_only`` / ``as_of`` / ``node_types``
      filters then compose on the resolved set for free. A typed *value*
      (a normalized surface), never a domain identifier and never a raw query.
    - ``node_types`` — keep only nodes of these bundle-defined types.
      Empty ⇒ all types.
    - ``edge_types`` — keep only edges with these bundle-defined
      predicates. Empty ⇒ all predicates.
    - ``lens`` — a **named** lens reference (a registered
      ``join_spec`` lens id), or None. A resource identifier, resolved by
      admin to a typed :class:`~kgspin_interface.join_spec` ``JoinSpec``
      — NOT a query body. (If a World-Graph need ever cannot be expressed
      by a *named, typed* lens and would require an inline query string,
      that is the abstraction breaking —
      do not add a raw-string escape hatch.)
    - ``hops`` — traversal depth from the seeds (hop cap; the
      adapter MAY clamp to its configured maximum).
    - ``trust`` — :class:`TrustFilter` (the "trusted only" toggle).
    - ``direction`` — :class:`EdgeDirection` for the traversal.
    - ``limit`` — max elements returned, or None for the adapter default.
    - ``max_breadth`` — per-hop ranked fan-out cap (loom's "K"): at each
      traversal level keep at most this many top-ranked neighbors per node.
      None ⇒ adapter default / unbounded. Orthogonal to ``hops`` (depth) and
      ``limit`` (total result cap).
    - ``master_type`` — keep only mastered nodes of this kind (the "Master
      entities" filter). None ⇒ no master-kind constraint. A
      typed filter value, never a query.
    - ``master_only`` — when True, keep only mastered nodes (any
      ``master_type``). A *separate boolean* from ``master_type`` so the
      three intents — *no constraint* / *any master* / *a specific kind* —
      are each expressible without overloading one nullable string.
    - ``corroboration_floor`` — a typed **floor (≥)** on the entity-grain
      :class:`CorroborationStatus` ladder: keep only entities whose tier is
      **at or above** the floor.
      ``corroboration_floor=CORROBORATED`` returns entities ``IN
      {CORROBORATED, AUTHORITATIVE}``. A **floor**, not scalar equality,
      because corroboration is an *ordered ladder* (compared through
      :attr:`CorroborationStatus.rank`, never the alphabetical wire string).
      **A NULL/unset ``Entity.corroboration_status`` is treated as
      ``UNCORROBORATED``** (the fail-safe: an unstamped node is below any
      floor ⇒ excluded — never silently let through). This is the
      "trustworthy identity" filter that **replaces the interim
      ``extraction_method LIKE 'llm_derived:%'`` gate**. ``None ⇒ NO
      constraint`` (no corroboration filter at all) — note the two ``None``
      semantics differ: ``Entity.corroboration_status=None`` *means*
      ``UNCORROBORATED``, whereas ``corroboration_floor=None`` *means* "do
      not filter." A typed enum value, never a query.
    - ``as_of`` — the **valid-time** bitemporal read: return the graph as
      it was *valid* at this instant. The adapter compares
      it against ``valid_from``/``valid_to`` as an open interval
      (null bound ⇒ unbounded on that side). **Valid-time only**:
      transaction-time travel (a read over ``ingestion_time``
      — "what did we *believe* at T") is a **named deferral**, not implied
      by this field. An ISO-8601 :data:`Timestamp`, not a query.
    - ``include_membership`` — opt-in for the bound/lazy
      :attr:`Entity.source_doc_ids` document-membership SET.
      Default ``False``: the sanctioned whole-graph light-read
      (``GraphQuery()``) leaves ``source_doc_ids`` at ``None`` (trimmed by
      ``exclude_none``) so the bulk read stays light on a ~10k-node store.
      Set ``True`` only when a consumer (loom) needs to
      attribute orphan entities to their documents — the adapter then
      populates the per-node SET. A bool toggle, never a query.

    Frozen + ``extra="forbid"``: a query is a value object, and an
    unknown key is almost always a typo'd field or an attempt to sneak a
    passthrough in — both should fail loud, not be silently ignored.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    seed_ids: tuple[str, ...] = Field(
        default=(),
        description=(
            "Focus node id(s) to expand from. Empty ⇒ unanchored "
            "type/lens filter (e.g. 'every node of type X')."
        ),
    )
    surface: str | None = Field(
        default=None,
        description=(
            "Domain-agnostic alias-resolution seed-source. "
            "A normalized surface string; the adapter resolves "
            "it to entity-ids via its indexed alias table "
            "(exact-after-normalization — not substring/fuzzy) and UNIONs them "
            "with seed_ids. Empty resolution contributes "
            "no seeds ⇒ if that leaves the seed set empty, the result is an "
            "empty GraphView. A typed value, never a domain identifier, never "
            "a raw query. None ⇒ no alias-resolution seeding."
        ),
    )
    node_types: tuple[str, ...] = Field(
        default=(),
        description=(
            "Bundle-defined entity-type names to keep. Empty ⇒ all "
            "types. Typed filter values, not a query."
        ),
    )
    edge_types: tuple[str, ...] = Field(
        default=(),
        description=(
            "Bundle-defined predicate names to keep. Empty ⇒ all "
            "predicates. Typed filter values, not a query."
        ),
    )
    lens: str | None = Field(
        default=None,
        description=(
            "Named lens reference — a registered join_spec lens id, "
            "resolved by admin to a typed JoinSpec. An identifier, NOT a "
            "query body."
        ),
    )
    hops: int = Field(
        default=1,
        ge=0,
        description=(
            "Traversal depth from the seeds (hop-capped "
            "traversal). 0 ⇒ seeds only. Adapter MAY clamp to its max."
        ),
    )
    trust: TrustFilter = Field(
        default=TrustFilter.ANY,
        description="Trust gating for returned elements.",
    )
    direction: EdgeDirection = Field(
        default=EdgeDirection.EITHER,
        description="Edge direction relative to the seed node(s).",
    )
    limit: int | None = Field(
        default=None,
        ge=1,
        description="Max elements returned; None ⇒ adapter default.",
    )
    max_breadth: int | None = Field(
        default=None,
        ge=1,
        description=(
            "Per-hop ranked fan-out cap (loom's 'K'): at each traversal level "
            "keep at most this many top-ranked neighbors per node. None ⇒ "
            "adapter default / unbounded. Orthogonal to `hops` (depth) and "
            "`limit` (total result cap). Ranking for the cut is adapter-defined; "
            "a typed RankingStrategy enum is deferred."
        ),
    )
    master_type: str | None = Field(
        default=None,
        description=(
            "Keep only mastered nodes of this kind (the 'Master entities' "
            "filter). None ⇒ no master-kind constraint. A "
            "typed filter value, never a query."
        ),
    )
    master_only: bool = Field(
        default=False,
        description=(
            "When True, keep only mastered nodes (any master_type). A "
            "separate boolean from master_type so none/any/specific are "
            "each expressible without overloading one nullable string."
        ),
    )
    corroboration_floor: CorroborationStatus | None = Field(
        default=None,
        description=(
            "Entity-grain trust FLOOR (≥) on the CorroborationStatus ladder: "
            "keep entities whose tier is at-or-above this "
            "floor (compared via CorroborationStatus.rank, not the "
            "alphabetical wire string). corroboration_floor=CORROBORATED ⇒ "
            "IN {CORROBORATED, AUTHORITATIVE}. A NULL/unset "
            "Entity.corroboration_status ≡ UNCORROBORATED (fail-safe ⇒ below "
            "any floor ⇒ excluded). None ⇒ NO constraint (no filter) — the "
            "opposite None-sense from Entity.corroboration_status=None, which "
            "MEANS UNCORROBORATED. Replaces the interim extraction_method "
            "LIKE 'llm_derived:%' gate. A typed enum value, never a query."
        ),
    )
    as_of: Timestamp | None = Field(
        default=None,
        description=(
            "Valid-time bitemporal read: the graph as it was "
            "VALID at this ISO-8601 instant, compared against "
            "valid_from/valid_to as an open interval. Valid-time ONLY; "
            "transaction-time travel is a named deferral. "
            "A typed value, never a query. NOT a stored DTO field — "
            "as_of is a query parameter."
        ),
    )
    include_membership: bool = Field(
        default=False,
        description=(
            "Opt-in for the bound/lazy Entity.source_doc_ids document-"
            "membership SET. False (default) ⇒ the adapter "
            "leaves source_doc_ids at None, so the whole-graph light-read "
            "(GraphQuery()) pays ~zero for it (trimmed by exclude_none) and "
            "the light-read guarantee holds on a ~10k-node "
            "store. True ⇒ the adapter populates the per-node SET so a "
            "consumer (loom) can attribute orphan entities to their "
            "documents. A bool toggle, never a query."
        ),
    )


class TextMatchQuery(BaseModel):
    """A FREE-TEXT filter over the store's indexed text columns.

    The complement to :class:`GraphQuery`/:class:`NeighborhoodQuery`, which
    both start from ids the caller already has. This one starts from a
    *phrase* and answers "what in this graph mentions that", which is the
    question an exploration surface's search box actually asks and the one
    the port had no way to express: ``GraphQuery.surface`` resolves an alias
    by EXACT normalized key, so a store holding hundreds of entities whose
    names contain a word could only ever return the one entity named exactly
    that word — a retrieval failure that reads on screen as an empty graph.

    **It matches on three grains, and reports them apart.** An entity NAME,
    an ALIAS surface, and the SOURCE SENTENCE an edge was extracted from are
    three different kinds of hit: the first two say "this thing is called
    that", the third says "a document said that while asserting this edge".
    A caller building a filtered subgraph anchors on all three and needs to
    be able to tell an operator which one fired, so :class:`TextMatchView`
    keeps them in separate fields rather than merging them into one id list.

    **Counts are exact; id lists are bounded.** ``limit`` bounds how many ids
    come back per grain, never how many the adapter counted — the view
    carries both, so a surface can say "matched 239, anchored on the first
    200" instead of publishing a truncated number as a total. That split is
    the same lesson :class:`NeighborhoodView` encodes: a bounded read that
    cannot declare its own remainder is indistinguishable from a complete one.

    The adapter decides HOW to match (which index, which scoring). The port
    names no analyzer, no operator and no dialect — ``text`` is a value, never
    an expression, and an adapter with no text index may honestly return an
    empty view rather than degrading into a whole-table scan.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str = Field(
        default="",
        description=(
            "The phrase to match. A VALUE, never a query expression — an "
            "adapter must not interpret it as syntax. Empty ⇒ an empty view."
        ),
    )
    limit: int = Field(
        default=200,
        ge=1,
        description=(
            "Max ids returned PER GRAIN. Bounds the enumeration only: the "
            "matched_* counts on the view stay exact, so a truncated list is "
            "never mistaken for a small result set."
        ),
    )
    match_entity_names: bool = Field(
        default=True,
        description="Match the entity name grain.",
    )
    match_aliases: bool = Field(
        default=True,
        description="Match the alias surface grain.",
    )
    match_evidence_sentences: bool = Field(
        default=True,
        description=(
            "Match the per-edge source-sentence grain — the underlying "
            "corpus text the extraction actually read."
        ),
    )
    trust: TrustFilter = Field(
        default=TrustFilter.ANY,
        description="Trust gating for matched elements.",
    )


class TextMatchView(BaseModel):
    """What :meth:`GraphStore.match_text` returns: anchors, per grain, plus totals.

    Deliberately ids and counts ONLY — no hydrated entities or relationships.
    The anchors' job is to seed a read the caller already has
    (:meth:`neighborhood_subgraph` takes a tuple of seed ids), so hydrating
    them here would fetch the same rows twice and invite two spellings of one
    projection. The counts are what make the result honest on screen.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    entity_ids: tuple[str, ...] = Field(
        default=(),
        description=(
            "Entities whose NAME matched, best-scoring first, bounded by "
            "TextMatchQuery.limit."
        ),
    )
    alias_entity_ids: tuple[str, ...] = Field(
        default=(),
        description="Entities reached because one of their ALIAS surfaces matched.",
    )
    relationship_ids: tuple[str, ...] = Field(
        default=(),
        description=(
            "Relationships whose SOURCE SENTENCE matched — the corpus-text "
            "grain. Their endpoints are the entities that text is about."
        ),
    )
    relationship_endpoint_ids: tuple[str, ...] = Field(
        default=(),
        description=(
            "The DISTINCT subject/object ids of `relationship_ids`, so a "
            "caller can anchor a subgraph without a second read."
        ),
    )
    entities_matched: int = Field(
        default=0, ge=0,
        description="EXACT count of name matches, independent of `limit`.",
    )
    aliases_matched: int = Field(
        default=0, ge=0,
        description="EXACT count of alias-surface matches, independent of `limit`.",
    )
    sentences_matched: int = Field(
        default=0, ge=0,
        description=(
            "EXACT count of edges whose source sentence matched, independent "
            "of `limit`. The number a surface means by 'matched N sentences'."
        ),
    )
    complete: bool = Field(
        default=True,
        description=(
            "True ⇔ no grain's id list was cut by `limit`. The one boolean a "
            "renderer must honor before presenting these anchors as all of them."
        ),
    )
    index_available: bool = Field(
        default=True,
        description=(
            "False ⇒ this store has no text index for one or more requested "
            "grains, so an empty result means 'not searchable', NOT 'no "
            "matches'. The distinction an operator cannot recover from zero."
        ),
    )


class NeighborhoodQuery(BaseModel):
    """A typed, BUDGETED multi-hop neighborhood read — one seed set, one answer.

    :class:`GraphQuery` already expresses "expand from these seeds to N
    hops", and an adapter is free to satisfy it however it likes. This
    query exists because an *exploration surface* needs two guarantees
    that ``GraphQuery`` does not make, and cannot be given without
    changing what it means:

    1. **The read is bounded and declares its own remainder.**
       ``GraphQuery.limit`` bounds the ENTITY window, and the edges that
       come back are the ones that happen to fall inside it — so a bounded
       result silently under-reports and the caller cannot tell. Here the
       node and edge budgets are separate, the cut is hop-ordered
       (centre-preserving), and what was cut is *returned* on
       :class:`NeighborhoodView`. A surface can then be honest by reading
       the response rather than by remembering to be.
    2. **The traversal is ONE round-trip to the backend.** A hop-by-hop
       expansion issued as N calls from the application is the pathology
       this method retires: it is slow, it is not a consistent snapshot,
       and each hop's cost is invisible. A conforming adapter MUST satisfy
       this query in a single backend interaction. That is a *performance
       and consistency* contract, not an engine hint — it names no dialect
       and no syntax, and the adapter remains free to use whatever
       traversal primitive its engine offers.

    ``exclude_predicates`` / ``exclude_predicate_prefixes`` are the
    negative counterpart to ``GraphQuery.edge_types``. Exploration needs
    them because a persisted graph carries provenance-bearing edge
    families (a presence anchor such as ``appears_in:<doc_id>``) that are
    real data but are not topology: drawn on a canvas they turn a graph
    into a hairball, and counted as relationships they overstate how
    connected the world is. An allowlist cannot express "everything except
    this family" without enumerating every predicate in the store, which
    is neither knowable nor stable. Both are typed *values* — a predicate
    name and a predicate-name prefix — never expressions.

    Frozen + ``extra="forbid"``, for the same reason as
    :class:`GraphQuery`: an unknown key is a typo or a smuggled
    passthrough, and both should fail loud.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    seed_ids: tuple[str, ...] = Field(
        default=(),
        description=(
            "The node id(s) the neighborhood expands from. Empty ⇒ an empty "
            "view: this read is ANCHORED by construction and never degrades "
            "into an unanchored whole-graph scan."
        ),
    )
    hops: int = Field(
        default=2,
        ge=1,
        description=(
            "Traversal depth from the seeds. Default 2 — one hop is a star, "
            "and a star is not a graph. Adapter MAY clamp to its max_hops."
        ),
    )
    node_budget: int = Field(
        default=250,
        ge=1,
        description=(
            "Max nodes returned. The cut is hop-ordered (seeds first), so it "
            "keeps the closest neighborhood; what it removed comes back as "
            "NeighborhoodView.nodes_beyond_budget."
        ),
    )
    edge_budget: int = Field(
        default=750,
        ge=1,
        description=(
            "Max edges returned among the kept nodes. SEPARATE from "
            "node_budget because edges are super-linear in nodes: one cap "
            "over both would make a dense neighborhood shed nodes it can "
            "render to pay for edges it cannot."
        ),
    )
    exclude_predicates: tuple[str, ...] = Field(
        default=(),
        description=(
            "Exact predicate names to exclude from the traversal. Typed "
            "filter values — the negative form of GraphQuery.edge_types."
        ),
    )
    exclude_predicate_prefixes: tuple[str, ...] = Field(
        default=(),
        description=(
            "Predicate-name PREFIXES to exclude, for per-document edge "
            "families that cannot be enumerated (e.g. 'appears_in:'). A "
            "typed prefix value, never a pattern language and never a "
            "regular expression."
        ),
    )
    exclude_self_loops: bool = Field(
        default=True,
        description=(
            "Drop edges whose subject and object are the same node. Default "
            "True: a self-loop cannot be a connection BETWEEN two entities, "
            "which is the only thing an exploration topology draws."
        ),
    )
    trust: TrustFilter = Field(
        default=TrustFilter.ANY,
        description="Trust gating for returned elements.",
    )
    direction: EdgeDirection = Field(
        default=EdgeDirection.EITHER,
        description="Edge direction relative to the expanding frontier.",
    )
    include_membership: bool = Field(
        default=False,
        description=(
            "Opt-in for Entity.source_doc_ids on returned nodes. "
            "False ⇒ left None, keeping the read light."
        ),
    )


# ---------------------------------------------------------------------------
# The port
# ---------------------------------------------------------------------------


@runtime_checkable
class GraphStore(Protocol):
    """The DB-agnostic graph-backend port.

    A ``@runtime_checkable Protocol`` — a class satisfies it structurally,
    by having these methods, regardless of inheritance (same pattern as
    ``ResourceRegistryClient`` and ``BackendFactory``). admin's
    ``graph_backend`` registry kind resolves to a concrete implementation;
    consumers
    receive a ``GraphStore`` via DI and never import an adapter or a
    database.

    **Engine-leak invariant.** Every method below traffics only in the
    typed DTOs declared in this module and in :class:`GraphQuery`. No
    method accepts or returns a database handle, a raw query string, or
    any engine-specific type. An implementation that wants to expose a
    native-query escape hatch cannot do so *through this Protocol* — it
    would have to add a method the Protocol does not declare, and
    consumers holding the ``GraphStore`` type would not see it.
    """

    # --- write path ---

    def persist(self, graph_with_provenance: GraphWithProvenance) -> None:
        """Persist entities + relationships + their provenance triple.

        The single write path: nodes, edges, and the source-text evidence
        on each edge, stamped with the artifact-identity triple. Idempotency
        / upsert semantics are the adapter's concern, not the port's.
        """
        ...

    # --- by-id read path ---

    def get_entity(self, entity_id: str) -> Entity | None:
        """Return the node for ``entity_id``, or None if absent.

        Backs the World-Graph entity-click → node-detail interaction.
        """
        ...

    def get_relationship(self, rel_id: str) -> RelationshipDetail | None:
        """Return the by-id provenance envelope for ``rel_id``, or None.

        Backs the edge-click → evidence interaction: the returned
        :class:`RelationshipDetail` carries the source sentence/span/doc.
        """
        ...

    def get_relationship_by_edge(
        self,
        subject_id: str,
        predicate: str,
        object_id: str,
    ) -> RelationshipDetail | None:
        """Return the provenance envelope for a ``(subject, predicate,
        object)`` triple, or None.

        The lookup used when the UI holds the edge's endpoints (from a
        rendered :class:`GraphView`) rather than its ``rel_id``.
        """
        ...

    # --- traversal / typed query read path ---

    def neighbors(self, node_id: str, hops: int) -> GraphView:
        """Return the ``hops``-bounded neighborhood of ``node_id``.

        The direct-expansion path behind double-clicking a node. Equivalent
        to a :class:`GraphQuery` with a single seed and no type/lens
        filter; offered as a named method because it is the single most
        common World-Graph interaction (hop-capped traversal).
        """
        ...

    def query(self, q: GraphQuery) -> GraphView:
        """Run a typed :class:`GraphQuery` and return the matching subgraph.

        The general read path — search→build, lens application, type
        filtering, trust gating — all expressed through the typed query
        object, never a backend query string.

        **Document-membership contract.** When
        ``q.include_membership`` is True a conforming store MUST populate
        :attr:`Entity.source_doc_ids` (the per-node document-membership SET)
        on every returned entity; when it is False (the default) the store
        MUST leave that field ``None`` so the whole-graph light-read stays
        light (no per-node membership fan-out on the bulk
        read).
        """
        ...

    def neighborhood_subgraph(self, q: NeighborhoodQuery) -> NeighborhoodView:
        """Return the budgeted multi-hop neighborhood of ``q.seed_ids``.

        The exploration read. Distinct from :meth:`neighbors` /
        :meth:`query` in exactly two ways, both of which are contract, not
        implementation preference:

        **One round-trip.** A conforming adapter MUST answer this in a
        SINGLE backend interaction — not a hop-by-hop loop issuing one
        call per frontier. Multi-hop expansion assembled from N
        application-side calls is slow, is not a consistent snapshot of
        the graph (the store can change between hops), and hides its own
        cost. The Protocol names no dialect and no traversal syntax; how
        the engine expresses a bounded expansion is the adapter's business.

        **It declares what it withheld.** The returned
        :class:`NeighborhoodView` carries the hop frontier and the budget
        remainders, so a surface renders "N more beyond this view" from
        the read rather than guessing, and cannot present a truncated
        window as a complete neighborhood. An adapter MUST populate those
        counts honestly: reporting ``complete=True`` on a cut view is a
        contract violation, and reporting zero because the count was not
        computed is the same violation wearing a nicer number.

        An empty ``seed_ids`` yields an empty view — this read is anchored
        by construction and never widens into a whole-graph scan.
        """
        ...

    def match_text(self, q: TextMatchQuery) -> TextMatchView:
        """Return the ids a free-text phrase matches, per grain, with exact counts.

        The retrieval half of exploration. :meth:`query` resolves a
        ``GraphQuery.surface`` by exact normalized alias key; this resolves a
        PHRASE against whatever text the store has indexed — entity names,
        alias surfaces, and the source sentence each edge was extracted from.
        The two are complementary, not alternatives: exact is how you land on
        an entity you can already name, this is how you find the forty things
        whose names or evidence mention a word you typed.

        **Anchors, not a graph.** The return is ids and counts. A caller that
        wants the connected picture feeds ``entity_ids`` /
        ``relationship_endpoint_ids`` to :meth:`neighborhood_subgraph` as
        seeds; assembling a subgraph here would duplicate that read's budget,
        remainder and traversal contracts in a second place.

        **Absence is reported, never implied.** An adapter with no text index
        for a requested grain MUST return ``index_available=False`` rather
        than an empty match, because zero results and zero capability look
        identical from the outside and only one of them means "this graph
        does not mention that". Likewise a list cut by ``limit`` sets
        ``complete=False`` while the ``*_matched`` counts stay exact.

        An empty ``TextMatchQuery.text`` yields an empty view: this read is
        anchored by a phrase the same way :meth:`neighborhood_subgraph` is
        anchored by seeds, and never widens into a whole-table scan.
        """
        ...

    # --- mention-incidence collection ---
    #
    # A SEPARATE collection, parallel to the document-membership flow — NEVER
    # the ent/rel tables (the entity-entity topology stays
    # hard-extracted-relationships-only). Incidences are the "document is the
    # hidden entity" record. The write is delete-and-rewrite PER DOC
    # (idempotent); the reads are per-request-scoped and indexed — never a
    # collection scan (the whole-store-scan pathology has been observed
    # in practice). These declared methods are how the collection crosses
    # the port: the Protocol's own engine-leak invariant forbids undeclared
    # methods, so an adapter cannot expose the collection any other way.

    def materialize_incidences(
        self, doc_id: str, incidences: tuple[MentionIncidence, ...]
    ) -> None:
        """Delete-and-rewrite the incidence collection for ``doc_id``.

        The write path for the SEPARATE mention-incidence collection —
        parallel to :meth:`persist`'s ent/rel write, **never touching
        ent/rel**. The operation is **idempotent per document**: it DELETES
        every existing incidence for ``doc_id`` and writes ``incidences`` in
        their place, so re-incorporating a document converges rather than
        accreting duplicates (the regenerate-regresses-graph defect lives in
        exactly this flow — incidence cleanup is in the regenerate scope). An
        **empty** ``incidences`` tuple is the sanctioned *cleanup* call: it
        deletes the document's incidences and writes none. Every incidence's
        :attr:`MentionIncidence.doc_id` MUST equal ``doc_id`` (the document is
        the write scope); an adapter is free to reject a mismatch.

        Kept a **separate method** from :meth:`persist` (rather than an
        ``incidences`` field on :class:`GraphWithProvenance`) so the "never
        ent/rel" separation and the per-doc delete-and-rewrite idempotency are
        the *type*, not a payload convention riding the ent/rel write.
        """
        ...

    def incidences_by_documents(
        self, doc_ids: frozenset[str]
    ) -> tuple[MentionIncidence, ...]:
        """Incidences whose ``doc_id`` ∈ ``doc_ids``.

        Per-request-scoped to an explicit document set — **indexed, never a
        collection scan**. Backs the bridge/grow planning superset
        and the source-graph-scoped side of stitch-candidate scoring: "the
        incidences in the documents I am looking at right now." The
        set form is N+1-safe: one call for the whole focus/source-graph doc
        set, not one call per document.
        """
        ...

    def incidences_by_canonical_ids(
        self, canonical_ids: frozenset[str]
    ) -> tuple[MentionIncidence, ...]:
        """Incidences whose ``canonical_id`` ∈ ``canonical_ids``.

        Per-request-scoped to an explicit canonical-id set — indexed, never a
        collection scan. Backs "every document that references these
        entities" for bridge widening and shared-incidence
        density. The set form is N+1-safe: one call for many ids,
        not one per id.
        """
        ...

    def referencing_documents(
        self, canonical_ids: frozenset[str]
    ) -> tuple[DocumentReferenceSet, ...]:
        """The SINGLE sanctioned accessor for doc-reference truth:
        "which documents reference this
        canonical id", answered as **membership ∪ incidence**.

        For each id in ``canonical_ids`` returns one
        :class:`DocumentReferenceSet` whose ``document_ids`` is the UNION of
        (a) membership — :attr:`Entity.source_doc_ids` for the matching
        entity — and (b) the mention-incidence collection — the
        ``doc_id`` of every incidence keyed by that canonical id. **Direct dual
        reads of the two sources are forbidden**: a consumer must not read
        :attr:`Entity.source_doc_ids` and the incidence collection separately
        and union them itself, because the two silently diverge; this accessor
        is the one place the union is computed, so the rule is a type, not a
        convention. Set-form input + frozenset output are N+1-safe and indexed
        — never a collection scan.
        """
        ...

    def kg_scopes_for_document(self, doc_id: str) -> tuple[ProvenanceTriple, ...]:
        """Every artifact-identity scope this document currently has LIVE atoms under.

        The read half of supersession. ``(document, domain)`` is the store's
        uniqueness key: committing an extract must SUPERSEDE any existing same-domain extract for
        that document rather than coexist with it. The write half already exists — an adapter can
        soft-invalidate one ``(doc, triple)`` scope — but a caller could not *discover* which
        scopes a document carries, so a first commit could not prove it was not creating a second
        same-domain extract: without this read, **every** first-time commit has to be marked
        ``supersession_incomplete``, because "no conflicting extract exists" is unanswerable
        through this port.

        Returns the DISTINCT triples, excluding invalidated atoms — a scope that has been
        superseded is not live and must not be returned, or a caller would re-invalidate it and
        read the resulting zero as a fresh supersession.

        **This does not classify the triples.** A triple names its bundle and pipeline; whether
        two triples are the *same domain* is the caller's rule, because the domain lives in the
        bundle's identity and some historical triples name none at all (one downstream store
        held 28,209 rows under one bundle-blind hash spanning several domains). Returning
        them and letting the caller decide is deliberate — a port that guessed the domain would
        make an undecidable case silently decidable, which is how graphs get deleted.

        Empty tuple when the document has no live atoms. Ordering is unspecified.
        """
        ...

    def incidence_store_stats(self) -> IncidenceStoreStats:
        """Store-wide incidence aggregates for stitch-candidate scoring.

        Returns :class:`IncidenceStoreStats` — chiefly **N**
        (``n_reference_docs``), the count of distinct ``doc_id``s in the
        unified membership ∪ incidence relation, plus the ``store_revision``
        stamp. Stitch-candidate scoring computes ``idf(e) = ln(N / df(e))`` where ``df(e) =
        len(referencing_documents({e}).document_ids)``.

        **N counts over the SAME population ``df(e)``
        is counted over** — the exact relation :meth:`referencing_documents`
        draws from, aggregated store-wide — **not** all-docs-ever-ingested and
        **not** the corpus doc count. That is what keeps ``df(e) ≤ N`` (and so
        ``idf ≥ 0``) for every ``e``; see :class:`IncidenceStoreStats`.

        **Maintained, never scanned.** The adapter keeps
        ``n_reference_docs`` current **incrementally on the
        :meth:`materialize_incidences` write path**; this method reads the
        maintained aggregate in O(1). It takes no arguments — it is a
        store-wide read, not a per-request-scoped one.
        """
        ...


# ---------------------------------------------------------------------------
# Admin-resolution layer — mirrors LLMAliasResolver
# ---------------------------------------------------------------------------
#
# Resolution of a registered ``graph_backend`` id to a live ``GraphStore``
# is a two-step, exactly the ``LLMAliasResolver`` → ``BackendFactory``
# split:
#
#   1. ``GraphStoreResolver.resolve(id) -> GraphBackendRecord`` — one HTTP
#      hit to admin per id per process, cached; strict no-null contract.
#   2. ``build_graph_store(record) -> GraphStore`` — imports the adapter
#      named by the record's ``python-module`` pointer and constructs the
#      live store via its ``from_record`` entry point (env-injected
#      secrets resolved *inside* the adapter, never here).
#
# Keeping the resolver dep-free + engine-agnostic is what lets this module
# stay watertight: it traffics in ids, env-var *names*, and a module-path
# string — it never names an engine or a query language.


class GraphBackendNotFoundError(KGSpinInterfaceError):
    """Raised when admin has no ``graph_backend`` record for the id.

    Names the id so an operator can paste-correct a typo / register the
    backend without grepping logs. Pickle-safe ``__reduce__`` because
    resolution may run inside extraction workers under a
    ``ProcessPoolExecutor`` (same posture as ``AliasNotFoundError``).
    """

    def __init__(self, backend_id: str, admin_url: str) -> None:
        self.backend_id = backend_id
        self.admin_url = admin_url
        super().__init__(
            f"graph_backend {backend_id!r} not found in admin at "
            f"{admin_url!r}. Register it with the registry service "
            f"(POST /resources/graph_backend), or correct "
            f"the backend id your config references."
        )

    def __reduce__(self) -> tuple:
        # See AliasNotFoundError.__reduce__ — BaseException's default
        # replays the single formatted message positionally through a
        # two-arg __init__, dying with BrokenProcessPool in a worker.
        return (self.__class__, (self.backend_id, self.admin_url))


class GraphBackendRegistryUnreachableError(KGSpinInterfaceError):
    """Raised when admin's HTTP endpoint is unreachable or returns 5xx.

    Distinct from :class:`GraphBackendNotFoundError` so operators can
    tell a connectivity/availability problem apart from a data problem.
    The no-null contract forbids silent fallback.
    """

    def __init__(self, admin_url: str, cause: str) -> None:
        self.admin_url = admin_url
        self.cause = cause
        super().__init__(
            f"graph_backend registry at {admin_url!r} is unreachable: "
            f"{cause}. Check that the registry service is running and that "
            f"`admin_url` in your config points at it. The no-null "
            f"contract forbids silent fallback."
        )

    def __reduce__(self) -> tuple:
        return (self.__class__, (self.admin_url, self.cause))


class GraphBackendAdapterError(KGSpinInterfaceError):
    """Raised when an adapter pointer cannot be imported / constructed.

    Covers a malformed ``python-module`` pointer, an import failure, a
    missing ``from_record`` entry point, or an object that does not
    structurally satisfy :class:`GraphStore`. Carries the offending
    adapter value so the operator sees exactly which record is broken.
    """

    def __init__(self, adapter: str, cause: str) -> None:
        self.adapter = adapter
        self.cause = cause
        super().__init__(
            f"graph_backend adapter {adapter!r} could not be built: "
            f"{cause}."
        )

    def __reduce__(self) -> tuple:
        return (self.__class__, (self.adapter, self.cause))


class GraphBackendRecord(BaseModel):
    """One ``graph_backend`` record as the resolver returns it.

    The consumer-facing view of :class:`~kgspin_interface.resources.
    GraphBackendMetadata` — the same *non-secret* connection shape:
    engine, namespace/database, the ``python-module`` ``adapter`` pointer,
    and the **NAMES** of the env vars holding the URL + credentials. The
    adapter reads ``os.environ[url_env]`` / ``[user_env]`` / ``[password_env]``
    at construction; the resolver and this record never touch the secret
    values (the secrets boundary).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    version: str
    engine: str
    adapter: Pointer
    namespace: str = "world"
    database: str = "world"
    url_env: str = "KGSPIN_PROVENANCE_DB_URL"
    user_env: str = "KGSPIN_PROVENANCE_DB_USER"
    password_env: str = "KGSPIN_PROVENANCE_DB_PASSWORD"
    capabilities: tuple[str, ...] = ()


HttpGetCallable = Callable[[str], bytes]
"""Injectable HTTP GET callable for testing. Takes a URL, returns body
bytes. Must raise ``_GraphBackendNotFoundSentinel`` for 404 and
``GraphBackendRegistryUnreachableError`` for anything else non-2xx."""


class _GraphBackendNotFoundSentinel(Exception):
    """Private marker so ``_default_http_get`` can signal "404 here" to
    the resolver without knowing which backend id was being resolved."""


def _default_http_get(admin_url: str) -> HttpGetCallable:
    """Build the default stdlib-based GET callable for a given admin URL.

    Closing over ``admin_url`` keeps error messages specific and lets
    tests replace the callable wholesale via
    ``GraphStoreResolver(admin_url=..., http_get=my_fake)``. Stdlib
    ``urllib`` only — keeps interface's zero-runtime-deps-beyond-pydantic
    posture.
    """

    def _get(url: str) -> bytes:
        try:
            with urllib.request.urlopen(url, timeout=10) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise _GraphBackendNotFoundSentinel() from e
            raise GraphBackendRegistryUnreachableError(
                admin_url, f"HTTP {e.code} {e.reason}"
            ) from e
        except urllib.error.URLError as e:
            raise GraphBackendRegistryUnreachableError(
                admin_url, str(e.reason)
            ) from e
        except (TimeoutError, ConnectionError) as e:
            raise GraphBackendRegistryUnreachableError(admin_url, str(e)) from e

    return _get


class GraphStoreResolver:
    """Admin-registry client for ``graph_backend`` records.

    Usage::

        resolver = GraphStoreResolver(admin_url=settings.admin_url)
        record = resolver.resolve("graph_backend:<engine>:1")
        store = build_graph_store(record)   # -> GraphStore
        store.persist(graph_with_provenance)

    Mirrors ``LLMAliasResolver`` exactly: a per-process, per-startup cache
    keyed by backend id; one HTTP hit per id per process unless
    ``refresh()`` clears it; a strict no-null / no-silent-fallback
    contract (``GraphBackendNotFoundError`` / ``…UnreachableError``).

    The resolver returns the *record*; :func:`build_graph_store` turns it
    into a live :class:`GraphStore`. The split keeps the resolver
    dep-free and testable without importing any adapter.
    """

    # Admin's generic by-id resource endpoint. The full resource id
    # (e.g. "graph_backend:<engine>:1") is the path segment, url-quoted.
    RESOURCE_PATH_TEMPLATE = "/resources/{backend_id}"

    def __init__(
        self,
        admin_url: str,
        *,
        http_get: HttpGetCallable | None = None,
    ) -> None:
        """Args:
            admin_url: Base URL of the admin service (no trailing slash).
            http_get: Optional HTTP GET callable for tests / custom
                transports. Default uses stdlib ``urllib.request``.
        """
        self._admin_url = admin_url.rstrip("/")
        self._http_get = http_get or _default_http_get(self._admin_url)
        self._cache: dict[str, GraphBackendRecord] = {}

    @property
    def admin_url(self) -> str:
        return self._admin_url

    def resolve(self, backend_id: str) -> GraphBackendRecord:
        """Return the record for ``backend_id``, hitting admin once per process.

        Subsequent calls with the same id return the cached record. Call
        ``refresh()`` to clear the cache.

        Raises:
            GraphBackendNotFoundError: admin has no record for the id.
            GraphBackendRegistryUnreachableError: admin is unreachable /
                returned non-404 error / served malformed or
                wrong-kind JSON.
        """
        if backend_id in self._cache:
            return self._cache[backend_id]

        path = self.RESOURCE_PATH_TEMPLATE.format(
            backend_id=urllib.parse.quote(backend_id, safe=""),
        )
        url = f"{self._admin_url}{path}"

        try:
            body = self._http_get(url)
        except _GraphBackendNotFoundSentinel as e:
            raise GraphBackendNotFoundError(backend_id, self._admin_url) from e

        try:
            data = json.loads(body)
        except json.JSONDecodeError as e:
            raise GraphBackendRegistryUnreachableError(
                self._admin_url,
                f"malformed JSON for graph_backend {backend_id!r}: {e}",
            ) from e

        record = self._record_from_payload(backend_id, data)
        self._cache[backend_id] = record
        return record

    def _record_from_payload(
        self, backend_id: str, data: Any
    ) -> GraphBackendRecord:
        """Project admin's ``GET /resources/{id}`` envelope into a record.

        Admin returns the kind-agnostic ``Resource`` envelope; the typed
        connection shape lives in ``data["metadata"]`` (the
        ``graph_backend`` kind's ``safe_for_export_fields`` is the full
        set, so nothing is redacted). A payload missing the metadata
        block — or carrying a different kind — is a registry/data fault,
        surfaced as ``…UnreachableError`` (never a silent None).
        """
        if not isinstance(data, dict):
            raise GraphBackendRegistryUnreachableError(
                self._admin_url,
                f"graph_backend {backend_id!r} payload is not an object",
            )
        kind = data.get("kind")
        if kind is not None and kind != "graph_backend":
            raise GraphBackendRegistryUnreachableError(
                self._admin_url,
                f"id {backend_id!r} resolved to kind {kind!r}, not "
                f"'graph_backend'",
            )
        metadata = data.get("metadata", data)
        try:
            return GraphBackendRecord.model_validate(metadata)
        except Exception as e:  # noqa: BLE001 — wrap into the no-null contract
            raise GraphBackendRegistryUnreachableError(
                self._admin_url,
                f"graph_backend {backend_id!r} metadata did not validate: {e}",
            ) from e

    def refresh(self) -> None:
        """Drop the in-memory cache. Next ``resolve()`` call hits admin."""
        self._cache.clear()


def build_graph_store(record: GraphBackendRecord) -> GraphStore:
    """Construct a live :class:`GraphStore` from a resolved record.

    Imports the adapter named by the record's ``python-module`` pointer
    (``<dotted.module.path>:<ClassName>``) and calls its standardized
    ``from_record(record) -> GraphStore`` entry point. The adapter reads
    its connection URL + credentials from the env vars *named* on the
    record (``url_env`` / ``user_env`` / ``password_env``) — secrets are
    resolved inside the adapter, never here.

    The returned object is verified to structurally satisfy
    :class:`GraphStore` (``@runtime_checkable``) before it is handed back,
    so a non-conforming adapter fails loud at construction, not at first
    use.

    Raises:
        GraphBackendAdapterError: the adapter pointer is not a
            ``python-module`` ``CustomPointer``, cannot be imported, has
            no ``from_record``, or returns a non-``GraphStore`` object.
    """
    adapter = record.adapter
    if not isinstance(adapter, CustomPointer) or adapter.scheme != "python-module":
        raise GraphBackendAdapterError(
            str(getattr(adapter, "value", adapter)),
            "adapter pointer must be a CustomPointer with "
            "scheme 'python-module' (value '<module.path>:<ClassName>')",
        )
    value = adapter.value
    module_path, sep, class_name = value.partition(":")
    if not sep or not module_path or not class_name:
        raise GraphBackendAdapterError(
            value,
            "value must be '<dotted.module.path>:<ClassName>'",
        )
    try:
        module = importlib.import_module(module_path)
        store_cls = getattr(module, class_name)
    except (ImportError, AttributeError) as e:
        raise GraphBackendAdapterError(
            value, f"{type(e).__name__}: {e}"
        ) from e
    from_record = getattr(store_cls, "from_record", None)
    if from_record is None:
        raise GraphBackendAdapterError(
            value,
            f"{class_name} has no `from_record(record)` entry point",
        )
    try:
        store = from_record(record)
    except Exception as e:  # noqa: BLE001 — adapter-side construction failure
        raise GraphBackendAdapterError(
            value, f"from_record raised {type(e).__name__}: {e}"
        ) from e
    if not isinstance(store, GraphStore):
        raise GraphBackendAdapterError(
            value,
            f"{class_name}.from_record returned an object that does not "
            f"satisfy the GraphStore protocol",
        )
    return store


__all__ = [
    "Alias",
    "CorroborationStatus",
    "DocumentReferenceSet",
    "EdgeDirection",
    "Entity",
    "EvidenceProvenance",
    "GraphQuery",
    "GraphStore",
    "GraphView",
    "GraphWithProvenance",
    "IncidenceStoreStats",
    "MentionIncidence",
    "MentionOccurrence",
    "MentionVoteProvenance",
    "NeighborhoodQuery",
    "NeighborhoodView",
    "RecordStatus",
    "Relationship",
    "RelationshipDetail",
    "RuleProvenanceSummary",
    "SourceSpan",
    "SpanStatus",
    "TextMatchQuery",
    "TextMatchView",
    "Timestamp",
    "TrustFilter",
    # admin-resolution layer
    "GraphBackendRecord",
    "GraphStoreResolver",
    "build_graph_store",
    "GraphBackendNotFoundError",
    "GraphBackendRegistryUnreachableError",
    "GraphBackendAdapterError",
    "HttpGetCallable",
]
