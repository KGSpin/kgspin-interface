"""``SourceLinkStore`` port + its DTOs.

A **source link** ties one graph atom (an entity or a relationship) to the
place in one document that backs it: a chunk, the offsets inside it, how the
span was found, which scope wrote it, and — for evidence — the ledger
decision that admitted it. Chunks are per document and exist only while a
link names them. Large payloads (the chunk text, the decision's ``reads``,
token and cue exhaust) stay in content-addressed files outside the store;
a row holds only a :class:`PayloadRef` pointer to them: some data stays in JSON
outside the database, as long as the database holds pointers.

These types live here, in the contract layer: the adapter implements
:class:`SourceLinkStore`, core produces records that validate against
:class:`LinkDecision`, and consumers read through the port. No consumer
defines its own.

## Rules this module keeps

- **Engine-free.** Same rule as ``graph_store.py``: no engine or
  query-language token, no driver import, no passthrough query string. The
  contract test scans this file too.
- **Domain-agnostic.** No instance names, no class vocabularies.
  ``SourceDocumentMetadata.source_class`` is an opaque string the caller declares,
  never an enum. :class:`ProtectedTargets` is empty by default; the caller
  supplies its registry and master families on every call.
- **Additive.** :class:`SourceLinkStore` is a separate Protocol, not a
  widening of ``GraphStore``: an existing ``GraphStore`` implementer stays one
  without implementing it.
- **Fail closed on format.** :class:`SourceLink` and :class:`Chunk` carry a
  ``format_version``; a row above :data:`SOURCE_LINK_FORMAT_VERSION` /
  :data:`CHUNK_FORMAT_VERSION` raises
  :class:`~kgspin_interface.exceptions.UnknownFormatVersion` on validation.

Frozen + ``extra="forbid"`` like every wire shape in ``graph_store.py``.

## Cross-references

- :class:`~kgspin_interface.graph_store.RuleProvenanceSummary` (0.47.0) —
  its ``event_id`` is the value :attr:`LinkDecision.ledger_event_id` carries.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any, Literal, Protocol, get_args, runtime_checkable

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
from kgspin_interface.graph_store import EvidenceStatus, GraphWithProvenance
from kgspin_interface.hashing import sha256_hex
from kgspin_interface.master_binding import MASTER_BINDING_MECHANISM
from kgspin_interface.provenance import ProvenanceTriple, check_master_version
from kgspin_interface.temporal import Timestamp

# ---------------------------------------------------------------------------
# Vocabularies and versions
# ---------------------------------------------------------------------------

TargetKind = Literal["entity", "relationship"]
"""Which kind of graph atom a :class:`SourceLink` backs."""

SpanBasis = Literal["located", "endpoint_of_relationship", "backfill_rel_span", "unplaced"]
"""How a link's span was found:

- ``located`` — the producer placed the atom's own span in the document.
- ``endpoint_of_relationship`` — an entity that is a relationship endpoint
  with no producer link of its own; it borrows the relationship's span.
- ``backfill_rel_span`` — a backfilled entity link with no endpoint span; it
  borrows the relationship's span.
- ``unplaced`` — the span was never located. The link names the document's
  unplaced chunk (``ordinal == -1``) and carries no offsets."""

LinkClass = Literal["source_text", "evidence"]
"""A link is ``evidence`` only when it carries the ledger decision summary;
otherwise it is ``source_text``. Every backfilled link is
``source_text``."""

MetadataBasis = Literal["ingest_record", "prefix_fallback"]
"""Where :class:`SourceDocumentMetadata` came from: the document's ingest record,
or a fallback derived from its id prefix when no ingest record exists."""

ScoreKind = Literal["declared_weight", "cue_sum", "cue_ratio", "model_proposal", "evidence_mass"]
"""What a :attr:`LinkDecision.score` measures. Scores of different kinds are
different quantities on different scales; they are **never compared, ranked,
thresholded or pooled across kinds** (the evaluation harness enforces this):

- ``declared_weight`` — a bundle-authored weight carried as the score.
- ``cue_sum`` — a declared weight plus summed cue weights, capped at 1.
- ``cue_ratio`` — a cue-weight sum over a cue threshold; a ratio, not a
  probability.
- ``model_proposal`` — a model's proposal score; uncalibrated.
- ``evidence_mass`` — a pooled evidence mass; unbounded, not in [0, 1]."""

TARGET_KINDS: tuple[str, ...] = get_args(TargetKind)
SPAN_BASES: tuple[str, ...] = get_args(SpanBasis)
LINK_CLASSES: tuple[str, ...] = get_args(LinkClass)
METADATA_BASES: tuple[str, ...] = get_args(MetadataBasis)
SCORE_KINDS: tuple[str, ...] = get_args(ScoreKind)

SOURCE_LINK_FORMAT_VERSION = 1
"""The highest :attr:`SourceLink.format_version` this reader knows."""

CHUNK_FORMAT_VERSION = 1
"""The highest :attr:`Chunk.format_version` this reader knows."""

UNPLACED_ORDINAL = -1
"""The :attr:`Chunk.ordinal` of a document's one unplaced chunk."""

SCOPE_KEY_LENGTH = 16
"""Hex characters :func:`scope_key` keeps."""


def _gate_format_version(value: Any, known: int) -> Any:
    # Raised outside pydantic's ValueError wrapping on purpose: a caller
    # catches the typed error, not a generic ValidationError.
    if isinstance(value, int) and not isinstance(value, bool) and value > known:
        raise UnknownFormatVersion(value, known)
    return value


def _non_blank(value: str, name: str) -> str:
    if not value.strip():
        raise ValueError(f"{name} must be a non-blank string")
    return value


# ---------------------------------------------------------------------------
# Pointer and summary
# ---------------------------------------------------------------------------

_PAYLOAD_KEY = re.compile(r"^sha256:[0-9a-f]{64}$")
_FIELD_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class PayloadRef(BaseModel):
    """A pointer to a content-addressed payload outside the store.

    ``key`` is the payload's SHA-256 (``sha256:<64 lowercase hex>``), ``kind``
    names what the payload is (an opaque, writer-chosen string such as a chunk
    map or a decision record), ``bytes`` its size. **The path is never a
    field**: where the file lives is derived from the key by the reader, so no
    host path reaches a row. A reader verifies the sha on read and raises
    :class:`~kgspin_interface.exceptions.SidecarMissing` or
    :class:`~kgspin_interface.exceptions.SidecarCorrupt` when it cannot.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    key: str = Field(description="`sha256:<64 lowercase hex>` of the payload bytes.")
    kind: str = Field(min_length=1, description="What the payload is; opaque.")
    bytes: int = Field(ge=0, description="Payload size in bytes.")

    @field_validator("key")
    @classmethod
    def _check_key(cls, value: str) -> str:
        if not _PAYLOAD_KEY.match(value):
            raise ValueError(
                f"PayloadRef.key must match sha256:<64 lowercase hex>, got {value!r}"
            )
        return value


_DECISION_OPTIONAL_FIELDS = (
    "rule_id",
    "declared_weight",
    "score",
    "score_kind",
    "status",
    "verification_status",
    "resolved_with",
)


class LinkDecision(BaseModel):
    """The small ledger-decision summary an ``evidence`` link carries.

    Core produces it at ``admit``; the adapter stores it on the link row
    without interpretation. The full decision record (``reads``, the remaining
    rule ids, anchor and cue exhaust) stays in the sidecar behind the link's
    :class:`PayloadRef`.

    ``ledger_event_id`` is **the same value** as
    :attr:`~kgspin_interface.graph_store.RuleProvenanceSummary.event_id`:
    core's ``event_id()``, the content digest of the admitting ledger event,
    stable across runs. There is no second event-id concept.

    On a ``master_binding`` link (0.56.0) it is core's ``event_id()`` of the **bind** event:
    the one core emitted at extract time, or, for an ingest-time binding
    (``IngestRequest.bind_master_version``), the one core's binder program emitted when the
    store ran it at ingest. Either way it is the same event-id concept, and ``resolved_with``
    names the snapshot the binding resolved with.

    **The None rule.** Every optional field is ``None`` when the admitting
    mechanism does not emit it — never ``0``, never a placeholder — and a
    ``None`` field is omitted from the dump, so a reader never sees a
    fabricated value. Agentic decisions carry ``score`` ``None`` (no
    placeholder ``1.0``) and rely on ``verification_status``.

    **Scores are not one quantity.** ``score`` is set only together with
    ``score_kind``, and two scores of different kinds must not be compared,
    ranked, thresholded or pooled (see :data:`ScoreKind`); every statistic
    over ``score`` is computed per kind. The evaluation harness enforces it.

    Mechanism and step names are engine vocabulary, not domain content.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    ledger_event_id: str = Field(
        min_length=1,
        description="Core's `event_id()` of the admitting ledger event "
        "(= RuleProvenanceSummary.event_id); on a master_binding link, of the bind event, "
        "whether core bound at extract time or core's binder program bound at ingest (0.56.0).",
    )
    mechanism: str = Field(min_length=1, description="The admitting event's mechanism.")
    step: str = Field(min_length=1, description="The flow step that emitted it.")
    rule_id: str | None = Field(
        default=None,
        description="The winning rule's id. None = the mechanism names no rule.",
    )
    declared_weight: float | None = Field(
        default=None,
        description="The bundle-authored weight of the winning rule or signal (e.g. an "
        "anchor's signal strength): a declared dial, not an estimate. None = the "
        "mechanism has no declared weight, never 0.",
    )
    score: float | None = Field(
        default=None,
        description="The decision's score, meaningful only within its score_kind; never "
        "compared or pooled across kinds. None = the mechanism emits no score (agentic "
        "decisions included), never 0.",
    )
    score_kind: ScoreKind | None = Field(
        default=None,
        description="What score measures. Set if and only if score is set.",
    )
    status: str | None = Field(
        default=None,
        description="The verdict state (e.g. typed, ambiguous); opaque, never a domain "
        "type name. None = the mechanism has no verdict word.",
    )
    verification_status: EvidenceStatus | None = Field(
        default=None,
        description="Agentic flows: whether the evidence was verified against the "
        "source text. None = not verified by this flow.",
    )

    resolved_with: str | None = Field(
        default=None,
        description="(0.54.0) The MasterSnapshot id (64 lowercase hex) a "
        "master_binding decision resolved with. Set only on mechanism 'master_binding'; "
        "None = not recorded.",
    )

    @field_validator("resolved_with")
    @classmethod
    def _resolved_with_is_a_snapshot_id(cls, value: str | None) -> str | None:
        return check_master_version(value)

    @model_validator(mode="after")
    def _score_has_a_kind(self) -> LinkDecision:
        if (self.score is None) != (self.score_kind is None):
            raise ValueError(
                "LinkDecision.score and score_kind are set together or not at all "
                f"(score={self.score!r}, score_kind={self.score_kind!r})"
            )
        if self.resolved_with is not None and self.mechanism != MASTER_BINDING_MECHANISM:
            raise ValueError(
                f"LinkDecision.resolved_with is set only on a {MASTER_BINDING_MECHANISM!r} "
                f"decision; mechanism is {self.mechanism!r}"
            )
        return self

    # No return annotation on purpose (see EvidenceProvenance in graph_store).
    @model_serializer(mode="wrap")
    def _omit_unknown(self, handler: SerializerFunctionWrapHandler):  # type: ignore[no-untyped-def]
        """Drop the optional summary keys from the dump while they are None."""
        data = handler(self)
        if isinstance(data, dict):
            for key in _DECISION_OPTIONAL_FIELDS:
                if key in data and data[key] is None:
                    del data[key]
        return data


# ---------------------------------------------------------------------------
# Scope
# ---------------------------------------------------------------------------


class LinkScope(BaseModel):
    """The scope a link is written and replaced under.

    ``pipeline`` is the pipeline version and ``family`` the bundle family —
    the same pair ``delete_document_edges`` selects on. What a family is (how
    it is cut from a bundle version) is the caller's grammar, not this
    contract's. An agentic run and a deterministic run over the same document
    write under different scopes and own separate links.

    The finer identity a link id is derived from is :func:`scope_key`, over
    the full provenance triple.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    pipeline: str = Field(min_length=1, description="The pipeline version.")
    family: str = Field(min_length=1, description="The bundle family.")


def scope_key(triple: ProvenanceTriple) -> str:
    """The short, stable key of a provenance triple.

    Both the adapter (the ``scope_key`` column and the link id) and core call
    this; neither re-implements it.

    **Algorithm:** ``sha256_hex`` (``kgspin_interface.hashing``: SHA-256 of the
    canonical JSON — sorted keys, no whitespace, UTF-8) of the object
    ``{"bundle_version": ..., "code_sha": ..., "pipeline_version": ...}``,
    truncated to the first :data:`SCOPE_KEY_LENGTH` (16) hex characters. The
    golden value is pinned in ``tests/test_source_links_048.py``; changing the
    algorithm changes every link id and is a breaking change.
    """
    return sha256_hex(
        {
            "bundle_version": triple.bundle_version,
            "code_sha": triple.code_sha,
            "pipeline_version": triple.pipeline_version,
        }
    )[:SCOPE_KEY_LENGTH]


# ---------------------------------------------------------------------------
# Link and chunk
# ---------------------------------------------------------------------------


class SourceLink(BaseModel):
    """One occurrence of one graph atom in one document.

    One row per occurrence. Every link names a chunk: a link whose span was
    never located (``span_basis="unplaced"``) names the document's unplaced
    chunk and has no offsets. Offsets are ``[char_start, char_end)`` in the
    document's input-text coordinates.

    ``link_class="evidence"`` requires a :class:`LinkDecision` (and so a
    ``ledger_event_id``); ``source_text`` carries none.

    ``provenance_triple`` (0.50.1) is the FULL scope the link was written
    under — ``pipeline_version``, the full ``bundle_version`` (with its content
    hash) and ``code_sha`` — of which :attr:`scope` keeps only ``(pipeline,
    family)`` and the link id only the truncated :func:`scope_key`. Optional and
    additive: a 0.48–0.50.0 row has none. When set, its ``pipeline_version`` is the
    scope's ``pipeline``. ``payload_unavailable``
    is **read-side only**: a reader sets it, with the reason, when the link's
    sidecar could not be read; the row's own fields are still returned.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    link_id: str = Field(min_length=1, description="Deterministic link id.")
    target_kind: TargetKind
    target_id: str = Field(min_length=1, description="The entity or relationship id.")
    chunk_id: str = Field(min_length=1)
    doc_id: str = Field(min_length=1)
    char_start: int | None = Field(default=None, ge=0)
    char_end: int | None = Field(default=None, ge=0)
    span_basis: SpanBasis
    scope: LinkScope
    link_class: LinkClass
    decision: LinkDecision | None = None
    payload_ref: PayloadRef | None = None
    format_version: int = Field(default=SOURCE_LINK_FORMAT_VERSION, ge=1)
    provenance_triple: ProvenanceTriple | None = Field(
        default=None,
        description="0.50.1: the full scope the link was written under (pipeline_version, "
        "full bundle_version, code_sha). None on rows written before 0.50.1.",
    )
    payload_unavailable: str | None = Field(
        default=None,
        description="Read-side: why the sidecar payload could not be read. "
        "None when it was read or not asked for.",
    )

    @field_validator("format_version", mode="before")
    @classmethod
    def _gate_version(cls, value: Any) -> Any:
        return _gate_format_version(value, SOURCE_LINK_FORMAT_VERSION)

    @model_validator(mode="after")
    def _check_link(self) -> SourceLink:
        for name in ("link_id", "target_id", "chunk_id", "doc_id"):
            _non_blank(getattr(self, name), f"SourceLink.{name}")
        unplaced = self.span_basis == "unplaced"
        missing = (self.char_start is None, self.char_end is None)
        if unplaced and missing != (True, True):
            raise ValueError("an unplaced SourceLink carries no char_start / char_end")
        if not unplaced and missing != (False, False):
            raise ValueError(
                f"a {self.span_basis!r} SourceLink needs both char_start and char_end"
            )
        if not unplaced and self.char_end < self.char_start:  # type: ignore[operator]
            raise ValueError(
                f"SourceLink char_end ({self.char_end}) must be >= char_start "
                f"({self.char_start})"
            )
        if self.link_class == "evidence" and self.decision is None:
            raise ValueError(
                "an evidence SourceLink requires a decision with a ledger_event_id"
            )
        if self.link_class == "source_text" and self.decision is not None:
            raise ValueError("a source_text SourceLink carries no decision")
        if (self.provenance_triple is not None
                and self.provenance_triple.pipeline_version != self.scope.pipeline):
            raise ValueError(
                f"SourceLink.provenance_triple.pipeline_version "
                f"{self.provenance_triple.pipeline_version!r} is not the scope's pipeline "
                f"{self.scope.pipeline!r}"
            )
        return self


class Chunk(BaseModel):
    """A per-document chunk that at least one link names.

    ``ordinal`` orders a document's chunks from 0. Each document also has one
    **unplaced chunk**, ``ordinal == -1`` (:data:`UNPLACED_ORDINAL`), with no
    offsets and no ``content_hash``; it holds the links whose span was never
    located. ``chunker_fp`` fingerprints the chunker (its cut rule, config and
    source), so a chunker change is visible. ``link_count`` is the number of
    links naming the chunk; a chunk with none is deleted. The chunk text lives
    in the document's sidecar, behind ``payload_ref``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    chunk_id: str = Field(min_length=1)
    doc_id: str = Field(min_length=1)
    ordinal: int = Field(ge=UNPLACED_ORDINAL)
    char_start: int | None = Field(default=None, ge=0)
    char_end: int | None = Field(default=None, ge=0)
    content_hash: str | None = Field(
        default=None, description="Hash of the chunk text; None on the unplaced chunk."
    )
    chunker_fp: str = Field(min_length=1)
    link_count: int = Field(default=0, ge=0)
    format_version: int = Field(default=CHUNK_FORMAT_VERSION, ge=1)
    payload_ref: PayloadRef | None = None

    @field_validator("format_version", mode="before")
    @classmethod
    def _gate_version(cls, value: Any) -> Any:
        return _gate_format_version(value, CHUNK_FORMAT_VERSION)

    @property
    def is_unplaced(self) -> bool:
        return self.ordinal == UNPLACED_ORDINAL

    @model_validator(mode="after")
    def _check_chunk(self) -> Chunk:
        for name in ("chunk_id", "doc_id", "chunker_fp"):
            _non_blank(getattr(self, name), f"Chunk.{name}")
        offsets = (self.char_start, self.char_end)
        if self.is_unplaced:
            if offsets != (None, None) or self.content_hash is not None:
                raise ValueError(
                    "the unplaced Chunk (ordinal -1) carries no offsets and no content_hash"
                )
            return self
        if None in offsets or not self.content_hash:
            raise ValueError(
                "a placed Chunk needs char_start, char_end and content_hash"
            )
        if self.char_end < self.char_start:  # type: ignore[operator]
            raise ValueError(
                f"Chunk char_end ({self.char_end}) must be >= char_start ({self.char_start})"
            )
        return self


# ---------------------------------------------------------------------------
# Protection, metadata, result
# ---------------------------------------------------------------------------


class ProtectedTargets(BaseModel):
    """The caller-injected guard on which targets a replace never counts or
    deletes.

    A target is protected when its id starts with one of ``id_prefixes`` or
    when one of ``fields_present`` is set on it. **Empty by default** — the
    store holds no list of registry kinds; the caller declares its registry and
    master families in its own config and passes the guard on every call.
    Protected targets carry no link counter and are never deleted.

    **Retired for ingest (0.51.0).** Under the ingest APIs,
    protection is a property of the store's data model: a target's kind
    (:data:`~kgspin_interface.ingest.KIND_FIELD`) looked up in the store's
    kind registry (:func:`~kgspin_interface.ingest.is_protected`). This guard
    remains only for the legacy ``replace_document`` callers on a store that
    has no kind registry yet; a store that has one refuses a non-empty guard.

    A ``fields_present`` entry must be a plain field name (letters, digits,
    underscore). A dotted path or a hyphenated name is refused here, so a store
    never drops it silently (review F6).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    id_prefixes: tuple[str, ...] = ()
    fields_present: tuple[str, ...] = ()

    @field_validator("id_prefixes", "fields_present")
    @classmethod
    def _no_blank_entries(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for entry in value:
            _non_blank(entry, "a ProtectedTargets entry")
        return value

    @field_validator("fields_present")
    @classmethod
    def _plain_field_names(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for entry in value:
            if not _FIELD_NAME.match(entry):
                raise ValueError(
                    f"ProtectedTargets.fields_present entry {entry!r} is not a plain field "
                    "name (letters, digits, underscore; a metadata key is matched by name)"
                )
        return value

    @property
    def is_empty(self) -> bool:
        return not self.id_prefixes and not self.fields_present

    def covers(self, target_id: str, present_fields: Iterable[str] = ()) -> bool:
        """True when the guard protects this target.

        ``present_fields`` are the names of the target's fields that are set
        (not None) — compute them with :func:`present_fields`, never by hand,
        so the guard means the same thing in every store and every delete path
        (review W6/F3).
        """
        if any(target_id.startswith(prefix) for prefix in self.id_prefixes):
            return True
        return bool(set(self.fields_present) & set(present_fields))


def present_fields(record: Mapping[str, Any]) -> set[str]:
    """The names a :class:`ProtectedTargets` guard sees on a stored target: every top-level
    field whose value is not None, plus every key of its ``metadata`` object (0.51.0, review
    W6/F3: the one definition; stores and the fake call this, none re-implements it)."""
    present = {str(key) for key, value in record.items() if value is not None}
    metadata = record.get("metadata")
    if isinstance(metadata, Mapping):
        present |= {str(key) for key in metadata}
    return present


class SourceDocumentMetadata(BaseModel):
    """What a reader shows about a document next to its links.

    ``source_class`` is an opaque string the caller declares (never an enum).
    ``metadata_basis`` says whether the fields came from the document's ingest
    record or from the id-prefix fallback.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    doc_id: str = Field(min_length=1)
    title: str | None = None
    source_url: str | None = None
    source_class: str | None = None
    published_at: Timestamp | None = None
    metadata_basis: MetadataBasis


class ReplaceDocumentResult(BaseModel):
    """What one :meth:`SourceLinkStore.replace_document` did.

    Counts are per call. ``targets_deleted`` counts entities and relationships
    the cascade removed because no link names them any more. ``attempts`` is
    1 when the first try committed. How the store serializes replaces of one
    document is its own mechanics and stays out of this result.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    links_written: int = Field(ge=0)
    links_deleted: int = Field(ge=0)
    chunks_written: int = Field(ge=0)
    chunks_deleted: int = Field(ge=0)
    targets_deleted: int = Field(ge=0)
    attempts: int = Field(ge=1)


# ---------------------------------------------------------------------------
# The port
# ---------------------------------------------------------------------------


@runtime_checkable
class SourceLinkStore(Protocol):
    """The source-link port.

    A separate ``@runtime_checkable`` Protocol, not a widening of
    ``GraphStore``: a store may implement both, and a ``GraphStore`` is not
    required to implement this. Every method traffics only in the DTOs of
    this module and ``GraphWithProvenance``; none accepts or returns a
    database handle or a query string.

    **Reads are N+1-safe.** Each read method takes a set and answers it in
    one call. A caller on an INTERACTIVE path (a click) MUST NOT loop over
    ids calling a read once per id; it passes the whole set.
    """

    def replace_document(
        self,
        doc_id: str,
        scope: LinkScope,
        graph: GraphWithProvenance,
        links: tuple[SourceLink, ...],
        chunks: tuple[Chunk, ...],
        protected: ProtectedTargets,
    ) -> ReplaceDocumentResult:
        """Replace one document's links in one scope, atomically.

        In one atomic unit: delete the document's links in ``scope``; upsert
        ``graph``, ``chunks`` and ``links``; delete the document's chunks no
        link names; recount every touched target not covered by ``protected``
        and delete those no link names. Either all of it is visible or none.

        **Two referential refusals** (0.51.0, review F9; the whole replace is
        refused and nothing is written): a link whose target has no row after
        the upserts, and a cascade that would delete an entity that a surviving
        relationship still names (the caller links a relationship's endpoints).

        Every link and chunk must belong to ``doc_id`` and every link to
        ``scope``; an ``evidence`` link without a ``ledger_event_id`` is
        refused. One replace per ``doc_id`` runs at a time. Conflicting
        replaces retry; a spent budget raises
        :class:`~kgspin_interface.exceptions.ReplaceRetryExhausted` and leaves
        the document unchanged. ``protected`` is passed on every call; the
        store holds no default of its own.
        """
        ...

    def links_for_document(
        self, doc_id: str, scope: LinkScope | None = None
    ) -> tuple[SourceLink, ...]:
        """Every link of one document, in one scope or (``None``) all scopes."""
        ...

    def links_for_targets(
        self, target_ids: frozenset[str], target_kind: TargetKind | None = None
    ) -> tuple[SourceLink, ...]:
        """Every link naming any of ``target_ids``, in one call.

        Pass the whole set: N calls of one id each on an INTERACTIVE path is
        the N+1 pattern this port exists to avoid.
        """
        ...

    def links_moved_by(self, paths: frozenset[str], scope: LinkScope) -> frozenset[str]:
        """The ids of the links in ``scope`` whose decision read any of
        ``paths`` (bundle field paths) — the links a bundle change moves.

        Answered from the decision payloads behind the links' pointers, not
        from row fields. A BATCH read.
        """
        ...

    def documents_metadata(self, doc_ids: frozenset[str]) -> dict[str, SourceDocumentMetadata]:
        """The metadata of every known document in ``doc_ids``, in one fetch,
        keyed by ``doc_id``. Unknown ids are absent from the result."""
        ...


__all__ = [
    "CHUNK_FORMAT_VERSION",
    "Chunk",
    "SourceDocumentMetadata",
    "LINK_CLASSES",
    "LinkClass",
    "LinkDecision",
    "LinkScope",
    "METADATA_BASES",
    "MetadataBasis",
    "PayloadRef",
    "ProtectedTargets",
    "ReplaceDocumentResult",
    "SCOPE_KEY_LENGTH",
    "SOURCE_LINK_FORMAT_VERSION",
    "SPAN_BASES",
    "SourceLink",
    "SourceLinkStore",
    "SpanBasis",
    "TARGET_KINDS",
    "TargetKind",
    "UNPLACED_ORDINAL",
    "present_fields",
    "scope_key",
]
