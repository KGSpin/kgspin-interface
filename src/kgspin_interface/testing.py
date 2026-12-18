"""Contract-test kit for ``ExtractionRecord`` consumers.

A producer↔consumer contract test is mandatory in every repo that reads
the record. This module is what those tests import:

- :func:`fixture_extraction_record` — a v6.3-shaped record, built by hand
  from the shape of a real run, with generic instance names and no
  domain content. Its spans index into :data:`FIXTURE_DOCUMENT_TEXT`, and
  its header's document digest is that text's SHA-256.
- :func:`assert_extraction_record` — the producer obligations the reader
  deliberately does not enforce: every entity and relationship has a
  non-blank ``id``, ids are unique, and every relationship endpoint resolves
  to an entity id.

- :func:`assert_evidence_span` — the span-status obligations on an
  ``EvidenceProvenance`` (0.45.0): the status ↔ span invariants, and, given
  the prepared text, that a located span slices back to its sentence.

- :class:`InMemorySourceLinkStore` — a dict-backed ``SourceLinkStore``
  for consumer tests and the run-path demo. It
  implements the port's semantics (replace in scope, chunk and target
  cascade, injected protection); it is not a ``GraphStore``.

Nothing here runs at import time.
"""

from __future__ import annotations

import hashlib
import json
import unicodedata
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any, Literal

from pydantic import ValidationError

from kgspin_interface.exceptions import ExtractionRecordFormatError
from kgspin_interface.extraction_record import (
    EXTRACTION_RECORD_FORMAT_VERSION,
    ExtractionRecord,
)
from kgspin_interface.graph_store import (
    EvidenceProvenance,
    GraphWithProvenance,
    SpanStatus,
)
from kgspin_interface.master_growth import GROWTH_CANDIDATE_CEILING as _CEILING
from kgspin_interface.source_links import (
    Chunk,
    LinkScope,
    ProtectedTargets,
    ReplaceDocumentResult,
    SourceDocumentMetadata,
    SourceLink,
    TargetKind,
    present_fields,
)

__all__ = [
    "FIXTURE_DOCUMENT_TEXT",
    "InMemorySourceLinkStore",
    "assert_evidence_span",
    "assert_extraction_record",
    "fixture_extraction_record",
    "fixture_extraction_record_dict",
]

#: The fixture's document. Generic names; every fixture span indexes into it.
FIXTURE_DOCUMENT_TEXT = (
    "Jane Example joined Example Org in 2020. "
    "Example Org is located in Sample City."
)


def _span(surface: str, occurrence: int = 0) -> dict[str, int]:
    start = -1
    for _ in range(occurrence + 1):
        start = FIXTURE_DOCUMENT_TEXT.index(surface, start + 1)
    return {"char_start": start, "char_end": start + len(surface)}


_SENTENCE_1 = "Jane Example joined Example Org in 2020."
_SENTENCE_2 = "Example Org is located in Sample City."


def fixture_extraction_record_dict() -> dict[str, Any]:
    """The fixture as a plain dict (a fresh copy on every call)."""
    digest = hashlib.sha256(FIXTURE_DOCUMENT_TEXT.encode("utf-8")).hexdigest()
    return {
        "format_version": EXTRACTION_RECORD_FORMAT_VERSION,
        "header": {
            "doc_id": "doc-0001",
            "doc_text_digest": digest,
            "genre": "example-genre",
            "flow_id": "example-flow",
            "flow_sha": "f" * 64,
            "bundle_id": "example-bundle",
            "bundle_sha": "b" * 64,
            "core_sha": "c" * 40,
            "tier": "deterministic",
            "created_at": "2026-09-30T00:00:00+00:00",
            "cache_key": {
                "idempotency_key": "idem-0001",
                "flow_id": "example-flow",
                "doc_text_digest": digest,
            },
        },
        "entities": [
            {
                "id": "obj-0001",
                "surface": "Jane Example",
                "entity_type": "PERSON",
                "confidence": 0.94,
                "typing_verdict": {
                    "state_label": "resolved",
                    "reason": "single dominant candidate",
                    "dominance": 15.5,
                    "active_families": ["lexical", "contextual"],
                    "distribution": {"PERSON": 0.94, "ORGANIZATION": 0.06},
                },
                "mentions": [
                    {"span": _span("Jane Example"), "sentence": _SENTENCE_1},
                ],
            },
            {
                "id": "obj-0002",
                "surface": "Example Org",
                "entity_type": "ORGANIZATION",
                "confidence": 0.88,
                "typing_verdict": {
                    "state_label": "resolved",
                    "dominance": 7.25,
                    "active_families": ["lexical"],
                    "distribution": {"ORGANIZATION": 0.88, "LOCATION": 0.12},
                },
                "mentions": [
                    {"span": _span("Example Org", 0), "sentence": _SENTENCE_1},
                    {"span": _span("Example Org", 1), "sentence": _SENTENCE_2},
                ],
            },
            {
                "id": "obj-0003",
                "surface": "Sample City",
                "entity_type": "LOCATION",
                "parent_type": "PLACE",
                "confidence": 1.0,
                "typing_verdict": {
                    "state_label": "single_candidate",
                    # One candidate only: dominance is null, never "Infinity".
                    "dominance": None,
                    "distribution": {"LOCATION": 1.0},
                },
                "mentions": [
                    {"span": _span("Sample City"), "sentence": _SENTENCE_2},
                ],
            },
        ],
        "relationships": [
            {
                "id": "rel-0001",
                "subject_id": "obj-0001",
                "predicate": "member_of",
                "object_id": "obj-0002",
                "confidence": 0.81,
                "extraction_method": "semantic_fingerprint",
                "evidence": [{"sentence": _SENTENCE_1, "origin": "engine"}],
                "metadata": {"support": 2, "cross_sentence": False},
            },
            {
                "id": "rel-0002",
                "subject_id": "obj-0002",
                "predicate": "located_in",
                "object_id": "obj-0003",
                "confidence": 0.77,
                "extraction_method": "discovery_head",
                "evidence": [
                    {
                        "sentence": _SENTENCE_2,
                        "span": {
                            "char_start": FIXTURE_DOCUMENT_TEXT.index(_SENTENCE_2),
                            "char_end": len(FIXTURE_DOCUMENT_TEXT),
                        },
                        "origin": "re-derived",
                    }
                ],
                "metadata": {"support": 1},
            },
        ],
    }


def fixture_extraction_record() -> ExtractionRecord:
    """The fixture as a validated :class:`ExtractionRecord`."""
    return ExtractionRecord.model_validate(fixture_extraction_record_dict())


def assert_extraction_record(obj: ExtractionRecord | Mapping[str, Any] | str) -> ExtractionRecord:
    """Assert ``obj`` is a well-formed extraction record; return it validated.

    ``obj`` may be a record, a mapping, or JSON text. A record is re-validated
    from its dump, so one assembled with ``model_construct`` is checked too.
    Raises ``AssertionError`` naming every problem found; an unknown format
    major propagates as :class:`ExtractionRecordFormatError`.
    """
    if isinstance(obj, ExtractionRecord):
        data: Any = obj.model_dump(mode="json")
    elif isinstance(obj, str):
        data = json.loads(obj)
    else:
        data = obj
    try:
        record = ExtractionRecord.model_validate(data)
    except ExtractionRecordFormatError:
        raise
    except ValidationError as exc:
        raise AssertionError(f"not a valid extraction record:\n{exc}") from exc

    problems: list[str] = []
    entity_ids: set[str] = set()
    for i, entity in enumerate(record.entities):
        if not entity.id.strip():
            problems.append(f"entities[{i}] has a blank id")
        elif entity.id in entity_ids:
            problems.append(f"entities[{i}] repeats id {entity.id!r}")
        entity_ids.add(entity.id)
    rel_ids: set[str] = set()
    for i, rel in enumerate(record.relationships):
        if not rel.id.strip():
            problems.append(f"relationships[{i}] has a blank id")
        elif rel.id in rel_ids:
            problems.append(f"relationships[{i}] repeats id {rel.id!r}")
        rel_ids.add(rel.id)
        for end in ("subject_id", "object_id"):
            value = getattr(rel, end)
            if not value.strip():
                problems.append(f"relationships[{i}].{end} is blank")
            elif value not in entity_ids:
                problems.append(
                    f"relationships[{i}].{end}={value!r} resolves to no entity id"
                )
    if problems:
        raise AssertionError(
            "extraction record fails the producer contract:\n  "
            + "\n  ".join(problems)
        )
    return record


def _collapse_ws(value: str) -> str:
    return " ".join(value.split())


def assert_evidence_span(
    obj: EvidenceProvenance | Mapping[str, Any] | str,
    text: str | None = None,
) -> EvidenceProvenance:
    """Assert ``obj`` carries a trustworthy span status; return it validated.

    ``obj`` may be an ``EvidenceProvenance``, a mapping, or JSON text; it is
    re-validated from its dump, so the model's own invariants (``unlocated``
    ⇒ ``0–0``, ``ambiguous`` ⇒ ``occurrences`` ≥ 2, …) are checked even for
    one built with ``model_construct``. On top of those:

    - ``span_status`` must be set: a legacy (None) span is not
      document-absolute and cannot be asserted as one;
    - ``located`` / ``ambiguous``: ``source_span`` is non-empty, and
      ``surface_span``, if present, lies within ``source_sentence``;
    - given ``text`` (the prepared text): ``doc_text_digest``, if present,
      is its SHA-256 (bare hex or ``sha256:``-prefixed); and for
      ``located`` / ``ambiguous`` the span lies inside ``text`` and
      ``text[start:end]`` equals ``source_sentence`` up to whitespace (runs
      collapsed, ends stripped).

    Raises ``AssertionError`` naming every problem found.
    """
    if isinstance(obj, EvidenceProvenance):
        data: Any = obj.model_dump(mode="json")
    elif isinstance(obj, str):
        data = json.loads(obj)
    else:
        data = obj
    try:
        evidence = EvidenceProvenance.model_validate(data)
    except ValidationError as exc:
        raise AssertionError(f"not a valid EvidenceProvenance:\n{exc}") from exc

    problems: list[str] = []
    status = evidence.span_status
    span = evidence.source_span
    sentence = evidence.source_sentence
    if status is None:
        problems.append(
            "span_status is None (a legacy record): its source_span is not "
            "document-absolute"
        )
    elif status in (SpanStatus.LOCATED, SpanStatus.AMBIGUOUS):
        if span.char_end <= span.char_start:
            problems.append(
                f"{status.value} source_span {span.char_start}-{span.char_end} "
                "is empty"
            )
        surface = evidence.surface_span
        if surface is not None and surface.char_end > len(sentence):
            problems.append(
                f"surface_span {surface.char_start}-{surface.char_end} runs "
                f"past source_sentence (length {len(sentence)})"
            )
    if text is not None:
        digest = evidence.doc_text_digest
        if digest is not None:
            actual = hashlib.sha256(text.encode("utf-8")).hexdigest()
            # 0.46.0 convention is "sha256:<hex>"; the bare 0.45.0 hex form
            # is read as SHA-256 too.
            if digest.removeprefix("sha256:") != actual:
                problems.append(
                    f"doc_text_digest {digest} is not the given text's "
                    f"sha256 {actual}"
                )
        if status in (SpanStatus.LOCATED, SpanStatus.AMBIGUOUS):
            if span.char_end > len(text):
                problems.append(
                    f"source_span end {span.char_end} runs past the text "
                    f"(length {len(text)})"
                )
            elif _collapse_ws(text[span.char_start : span.char_end]) != _collapse_ws(sentence):
                problems.append(
                    f"text[{span.char_start}:{span.char_end}] does not equal "
                    "source_sentence up to whitespace"
                )
    if problems:
        raise AssertionError(
            "evidence span fails the span-status contract:\n  "
            + "\n  ".join(problems)
        )
    return evidence


class InMemorySourceLinkStore:
    """A dict-backed :class:`~kgspin_interface.source_links.SourceLinkStore`.

    One process, no concurrency: ``replace_document`` always commits on the
    first attempt. ``links_moved_by`` answers from :meth:`set_reads` (the
    fake has no sidecar), and ``documents_metadata`` from
    :meth:`put_document_metadata` (the metadata write path is ingest's, not
    the port's).
    """

    def __init__(self) -> None:
        self.links: dict[str, SourceLink] = {}
        self.chunks: dict[str, Chunk] = {}
        self.targets: dict[tuple[str, str], dict[str, Any]] = {}
        self.metadata: dict[str, SourceDocumentMetadata] = {}
        self.reads: dict[str, frozenset[str]] = {}

    # --- test hooks (not on the port) ---

    def set_reads(self, link_id: str, paths: frozenset[str]) -> None:
        self.reads[link_id] = frozenset(paths)

    def put_document_metadata(self, metadata: SourceDocumentMetadata) -> None:
        self.metadata[metadata.doc_id] = metadata

    def _rollback(self, snapshot: tuple[dict, dict, dict]) -> None:
        self.links, self.chunks, self.targets = (dict(part) for part in snapshot)

    def _is_target_protected(
        self, key: tuple[str, str], record: Mapping[str, Any], protected: ProtectedTargets
    ) -> bool:
        return protected.covers(key[1], present_fields(record))

    # --- the port ---

    def replace_document(
        self,
        doc_id: str,
        scope: LinkScope,
        graph: GraphWithProvenance,
        links: tuple[SourceLink, ...],
        chunks: tuple[Chunk, ...],
        protected: ProtectedTargets,
    ) -> ReplaceDocumentResult:
        new_ids = [link.link_id for link in links]
        if len(set(new_ids)) != len(new_ids):
            raise ValueError("replace_document: duplicate link_id in links")
        for link in links:
            if link.doc_id != doc_id or link.scope != scope:
                raise ValueError(
                    f"replace_document: link {link.link_id!r} is not in "
                    f"document {doc_id!r} / scope {scope!r}"
                )
        for chunk in chunks:
            if chunk.doc_id != doc_id:
                raise ValueError(
                    f"replace_document: chunk {chunk.chunk_id!r} is not in document {doc_id!r}"
                )
        known_chunks = {c.chunk_id for c in chunks} | {
            c.chunk_id for c in self.chunks.values() if c.doc_id == doc_id
        }
        for link in links:
            if link.chunk_id not in known_chunks:
                raise ValueError(
                    f"replace_document: link {link.link_id!r} names unknown chunk "
                    f"{link.chunk_id!r}"
                )

        snapshot = (dict(self.links), dict(self.chunks), dict(self.targets))
        old = [
            link for link in self.links.values() if link.doc_id == doc_id and link.scope == scope
        ]
        touched: set[tuple[str, str]] = {(link.target_kind, link.target_id) for link in old}
        for link in old:
            del self.links[link.link_id]

        for entity in graph.entities:
            key = ("entity", entity.entity_id)
            self.targets[key] = entity.model_dump()
            touched.add(key)
        for rel in graph.relationships:
            key = ("relationship", rel.rel_id)
            self.targets[key] = rel.model_dump()
            touched.add(key)
        for chunk in chunks:
            self.chunks[chunk.chunk_id] = chunk
        for link in links:
            if (link.target_kind, link.target_id) not in self.targets:
                self._rollback(snapshot)
                raise ValueError(
                    "replace_document refused: a link names a target with no row after the "
                    f"upserts: {link.target_id}"
                )
            self.links[link.link_id] = link
            touched.add((link.target_kind, link.target_id))

        per_chunk: dict[str, int] = {}
        for link in self.links.values():
            per_chunk[link.chunk_id] = per_chunk.get(link.chunk_id, 0) + 1
        chunks_deleted = 0
        for chunk in [c for c in self.chunks.values() if c.doc_id == doc_id]:
            count = per_chunk.get(chunk.chunk_id, 0)
            if count == 0:
                del self.chunks[chunk.chunk_id]
                chunks_deleted += 1
            elif count != chunk.link_count:
                self.chunks[chunk.chunk_id] = chunk.model_copy(update={"link_count": count})

        linked = {(link.target_kind, link.target_id) for link in self.links.values()}
        doomed: list[tuple[str, str]] = []
        # Relationships first, then entities.
        for kind in ("relationship", "entity"):
            for key in sorted(k for k in touched if k[0] == kind):
                record = self.targets.get(key)
                if record is None or key in linked:
                    continue
                if self._is_target_protected(key, record, protected):
                    continue
                doomed.append(key)
        gone = set(doomed)
        for key in doomed:
            if key[0] != "entity":
                continue
            for (kind, rid), record in self.targets.items():
                if kind == "relationship" and (kind, rid) not in gone and key[1] in (
                    record.get("subject_id"), record.get("object_id")
                ):
                    self._rollback(snapshot)
                    raise ValueError(
                        "replace_document refused: the cascade would delete an entity a live "
                        f"relationship still names: {key[1]}"
                    )
        for key in doomed:
            del self.targets[key]
        targets_deleted = len(doomed)

        return ReplaceDocumentResult(
            links_written=len(links),
            links_deleted=len(old),
            chunks_written=len(chunks),
            chunks_deleted=chunks_deleted,
            targets_deleted=targets_deleted,
            attempts=1,
        )

    def links_for_document(
        self, doc_id: str, scope: LinkScope | None = None
    ) -> tuple[SourceLink, ...]:
        return tuple(
            sorted(
                (
                    link
                    for link in self.links.values()
                    if link.doc_id == doc_id and (scope is None or link.scope == scope)
                ),
                key=lambda link: link.link_id,
            )
        )

    def links_for_targets(
        self, target_ids: frozenset[str], target_kind: TargetKind | None = None
    ) -> tuple[SourceLink, ...]:
        return tuple(
            sorted(
                (
                    link
                    for link in self.links.values()
                    if link.target_id in target_ids
                    and (target_kind is None or link.target_kind == target_kind)
                ),
                key=lambda link: link.link_id,
            )
        )

    def links_moved_by(self, paths: frozenset[str], scope: LinkScope) -> frozenset[str]:
        return frozenset(
            link.link_id
            for link in self.links.values()
            if link.scope == scope and self.reads.get(link.link_id, frozenset()) & paths
        )

    def documents_metadata(self, doc_ids: frozenset[str]) -> dict[str, SourceDocumentMetadata]:
        return {d: self.metadata[d] for d in sorted(doc_ids) if d in self.metadata}


# ---------------------------------------------------------------------------
# Ingest: the fixture, the shared refusal cases, the fake
# ---------------------------------------------------------------------------

#: The fixture's two sentences as the fixture chunker cuts them.
FIXTURE_CHUNK_SPANS: tuple[tuple[int, int], ...] = (
    (0, FIXTURE_DOCUMENT_TEXT.index(_SENTENCE_2)),
    (FIXTURE_DOCUMENT_TEXT.index(_SENTENCE_2), len(FIXTURE_DOCUMENT_TEXT)),
)
FIXTURE_CHUNKER_FP = "fixture-chunker-v1"
FIXTURE_MASTER_KIND = "example-kind"
FIXTURE_MASTER_ID = "master-0001"


class FixtureChunker:
    """A chunker with the adapter's chunker shape (``fingerprint``; ``plan({doc_id: text})`` →
    ``{doc_id: [(start, end), …]}``) that cuts at sentence ends ('. '). Generic; for tests."""

    fingerprint = FIXTURE_CHUNKER_FP

    def plan(self, texts: Mapping[str, str]) -> dict[str, list[tuple[int, int]]]:
        out: dict[str, list[tuple[int, int]]] = {}
        for doc_id, text in texts.items():
            spans, start = [], 0
            for i, ch in enumerate(text):
                if ch == "." and (i + 1 == len(text) or text[i + 1] == " "):
                    end = i + 2 if i + 1 < len(text) else i + 1
                    spans.append((start, min(end, len(text))))
                    start = min(end, len(text))
            if start < len(text):
                spans.append((start, len(text)))
            out[doc_id] = spans
        return out


def fixture_triple():  # type: ignore[no-untyped-def]
    from kgspin_interface.provenance import ProvenanceTriple

    return ProvenanceTriple(code_sha="c" * 40, bundle_version="example-v1.0.0@" + "b" * 12,
                            pipeline_version="example-pipeline")


def fixture_extract_document(doc_id: str = "doc-0001", *, with_chunk_map: bool = True,
                             bound: bool = False) -> Any:
    """One :class:`~kgspin_interface.ingest.ExtractDocument` over :data:`FIXTURE_DOCUMENT_TEXT`:
    three entities, two located relationships, one decision record. ``bound=True`` adds a
    ``bound`` binding of the organisation to :data:`FIXTURE_MASTER_ID` at its first mention."""
    from kgspin_interface.graph_store import Entity, RelationshipDetail, SourceSpan
    from kgspin_interface.ingest import (
        BindingRecord,
        ChunkMap,
        DecisionRecord,
        ExtractDocument,
        text_digest,
    )
    from kgspin_interface.master_binding import MasterBinding
    from kgspin_interface.source_links import LinkDecision

    text = FIXTURE_DOCUMENT_TEXT
    digest = text_digest(text)
    triple = fixture_triple()

    def ent(eid: str, name: str, etype: str) -> Entity:
        return Entity(entity_id=eid, entity_type=etype, name=name)

    def located(sentence: str, subj: str, obj: str) -> EvidenceProvenance:
        start = text.index(sentence)
        s0, o0 = text.index(subj, start), text.index(obj, start)
        return EvidenceProvenance(
            source_span=SourceSpan(char_start=start, char_end=start + len(sentence)),
            source_sentence=sentence, source_doc_id=doc_id, span_status=SpanStatus.LOCATED,
            doc_text_digest=digest,
            subject_span=SourceSpan(char_start=s0, char_end=s0 + len(subj)),
            object_span=SourceSpan(char_start=o0, char_end=o0 + len(obj)))

    event = "evt-" + "e" * 16
    from kgspin_interface.graph_store import RuleProvenanceSummary

    rels = (
        RelationshipDetail(rel_id="rel-0001", subject_id="obj-0001", predicate="member_of",
                           object_id="obj-0002", confidence=0.81,
                           provenance=located(_SENTENCE_1, "Jane Example", "Example Org"),
                           rule_provenance=RuleProvenanceSummary.model_validate(
                               {"event_id": event, "mechanism": "example", "step": "admit"})),
        RelationshipDetail(rel_id="rel-0002", subject_id="obj-0002", predicate="located_in",
                           object_id="obj-0003", confidence=0.77,
                           provenance=located(_SENTENCE_2, "Example Org", "Sample City")),
    )
    bindings = {}
    if bound:
        start = text.index("Example Org")
        bindings["obj-0002"] = BindingRecord(
            ledger_event_id="bind-" + "a" * 16, char_start=start, char_end=start + 11,
            binding=MasterBinding(state="bound", master_id=FIXTURE_MASTER_ID,
                                  rule="identity_key", reason="fixture",
                                  policy_version="p1", coverage_version="c1",
                                  snapshot_version="s1"))
    return ExtractDocument(
        doc_id=doc_id, provenance_triple=triple, text=text,
        chunk_map=ChunkMap.of(FIXTURE_CHUNKER_FP, digest, FIXTURE_CHUNK_SPANS)
        if with_chunk_map else None,
        entities=(ent("obj-0001", "Jane Example", "PERSON"),
                  ent("obj-0002", "Example Org", "ORGANIZATION"),
                  ent("obj-0003", "Sample City", "LOCATION")),
        relationships=rels,
        decisions={event: DecisionRecord(
            decision=LinkDecision(ledger_event_id=event, mechanism="example", step="admit"),
            payload={"event_id": event, "reads": ["example.path"]})},
        bindings=bindings,
    )


def fixture_master_set(kind: str = FIXTURE_MASTER_KIND, *, ids: tuple[str, ...] = (
        FIXTURE_MASTER_ID,), is_protected: bool = True) -> Any:
    """A one-kind :class:`~kgspin_interface.ingest.MasterSet` of generic masters."""
    from kgspin_interface.graph_store import Entity
    from kgspin_interface.ingest import MasterSet

    return MasterSet(kind=kind, source=fixture_triple(), is_protected=is_protected,
                     entities=tuple(Entity(entity_id=i, entity_type="ORGANIZATION",
                                           name=f"Master {i}", master_type=kind) for i in ids))


def fixture_ingest_request(destination: str, document: Any = None, *,
                           bind_master_version: str | None = None) -> Any:
    """The fixture :class:`~kgspin_interface.ingest.IngestRequest`. ``bind_master_version``
    (0.56.0) asks the store to bind at ingest against that snapshot id."""
    from kgspin_interface.ingest import IngestRequest

    doc = document if document is not None else fixture_extract_document()
    triple = doc.provenance_triple or fixture_triple()
    return IngestRequest(document=doc, destination=destination,
                         scope=LinkScope(pipeline=triple.pipeline_version, family="example"),
                         bind_master_version=bind_master_version)


#: 0.56.0: a generic snapshot id an ingest-time binding names (64 lowercase hex).
FIXTURE_BIND_MASTER_VERSION = "f" * 64
#: 0.56.0: the snapshot id the fixture extract's own bindings name in the supersede case.
FIXTURE_EXTRACT_MASTER_VERSION = "a" * 64
#: 0.57.0: the SHA-256 of the fixture snapshot's ``binding-service.json`` (a stand-in; no file).
FIXTURE_BINDING_SERVICE_HASH = "b" * 64
#: 0.57.0: :class:`FixtureBinder` assignment values that bind to no master: the entity gets
#: that provisional state instead (``None`` = ``unmastered:no_match``).
FIXTURE_AMBIGUOUS = "@ambiguous"
FIXTURE_OUT_OF_COVERAGE = "@out_of_coverage"

FixtureBinderMode = Literal["normal", "fails", "reports_other_version",
                            "binding_other_version"]


class FixtureBinderFailed(RuntimeError):
    """The fixture binder's program failure (mode ``fails``): the store maps it to
    ``binder_unavailable``."""


class FixtureBinder:
    """A stand-in for core's binder program (0.56.0), with the shape the fake calls:
    ``bind(document, master_version) -> (reported_master_version, {entity_id: BindingRecord})``.

    It never imports core. ``assignments`` maps an extracted entity id to the master it binds
    (``None`` = ``unmastered:no_match``; 0.57.0: :data:`FIXTURE_AMBIGUOUS` = ``ambiguous``
    between :data:`FIXTURE_MASTER_ID` and a second candidate master,
    :data:`FIXTURE_OUT_OF_COVERAGE` = ``unmastered:out_of_coverage``); entity ids the document
    lacks are skipped. 0.57.0: ``binding_service_hash`` is what the binder reports for the
    snapshot's ``binding-service.json`` (``None`` = none, the 0.56.0 behaviour). The
    ``ledger_event_id`` is a deterministic stand-in for core's ``event_id()`` of the bind event.
    ``mode`` drives the shared refusal cases:

    - ``normal``: report ``master_version`` and stamp it on every binding;
    - ``fails``: raise :class:`FixtureBinderFailed` (→ ``binder_unavailable``);
    - ``reports_other_version``: report a different version (→ ``binder_version_mismatch``);
    - ``binding_other_version``: report the right version but stamp another on the bindings
      (→ ``binder_version_mismatch`` via :func:`~kgspin_interface.ingest.ingest_binding_conflict`).

    0.60.0: ``growth_settings`` (type -> resolved
    :class:`~kgspin_interface.master_growth.MasterGrowthSettings`) turns on the growth path for
    the types whose mode is not ``off``; each type's family is
    :func:`~kgspin_interface.master_growth.type_family_of` over ``artifact`` (default
    :func:`fixture_growth_artifact`). The store passes one growth call per document (its
    candidate source, whether growth is ``on``, the document's genre); the binder looks every
    entity of a growing type up, records one format-2 decision per entity, and leaves the
    call's output block (writes, held rows, observations) for the store to apply. The fake
    does no matching beyond an exact name: step 1 binds when the name equals (under
    :func:`~kgspin_interface.master_binding.raw_name_of`) one candidate's name; the next steps
    follow the ``growth`` SCRIPT (name as written -> ``fuzzy_alias`` / ``admitted`` /
    ``ambiguous`` / ``held`` / ``none``; unscripted = ``none``) with fixed stand-in scores.
    Under growth ``off`` (a frozen reload) only snapshot names bind and no decision is written.
    """

    OTHER_VERSION = "0" * 64

    def __init__(self, assignments: Mapping[str, str | None] | None = None, *,
                 mode: FixtureBinderMode = "normal",
                 binding_service_hash: str | None = None,
                 growth_settings: Mapping[str, Any] | None = None,
                 growth: Mapping[str, str] | None = None,
                 artifact: Mapping[str, Any] | None = None) -> None:
        self.assignments = dict(assignments if assignments is not None
                                else {"obj-0002": FIXTURE_MASTER_ID})
        self.mode = mode
        self.binding_service_hash = binding_service_hash
        self.growth_settings = None if growth_settings is None else dict(growth_settings)
        self.growth = dict(growth or {})
        self.artifact = dict(artifact) if artifact is not None else fixture_growth_artifact()
        self.calls: list[tuple[str, str]] = []

    def grown_types(self) -> dict[str, Any]:
        """0.60.0: the settings of the types whose mode is not ``off`` (empty without
        settings)."""
        return {t: s for t, s in sorted((self.growth_settings or {}).items())
                if s.mode != "off"}

    def bind(self, document: Any, master_version: str,
             growth: Any = None) -> tuple[str, dict[str, Any]]:
        from kgspin_interface.ingest import BindingRecord
        from kgspin_interface.master_binding import (
            BindingCandidate,
            MasterBinding,
            ProvisionalKey,
            raw_name_of,
        )

        self.calls.append((document.doc_id, master_version))
        if self.mode == "fails":
            raise FixtureBinderFailed("fixture binder program failed")
        reported = self.OTHER_VERSION if self.mode == "reports_other_version" else master_version
        stamped = self.OTHER_VERSION if self.mode == "binding_other_version" else master_version
        names = {e.entity_id: e.name for e in document.entities}
        out: dict[str, Any] = {}
        for eid, master in sorted(self.assignments.items()):
            if eid not in names:
                continue
            start = (document.text or "").find(names[eid])
            span = (start, start + len(names[eid])) if start >= 0 else (None, None)
            event = "bind-" + hashlib.sha256(json.dumps(
                [document.doc_id, eid, master_version]).encode()).hexdigest()[:16]
            common = {"reason": "fixture-binder", "policy_version": "p1",
                      "coverage_version": "c1", "snapshot_version": "s1",
                      "master_version": stamped}
            provisional = ProvisionalKey(raw_name=raw_name_of(names[eid]),
                                         discriminator=document.doc_id,
                                         discriminator_rule="source_document")
            if master is None:
                binding = MasterBinding(state="unmastered:no_match", provisional=provisional,
                                        **common)
            elif master == FIXTURE_AMBIGUOUS:
                binding = MasterBinding(
                    state="ambiguous", provisional=provisional,
                    candidates_on_refusal=(
                        BindingCandidate(master_id=FIXTURE_MASTER_ID, rule="identity_key",
                                         key=names[eid]),
                        BindingCandidate(master_id=FIXTURE_MASTER_ID + "-b",
                                         rule="identity_key", key=names[eid])),
                    **common)
            elif master == FIXTURE_OUT_OF_COVERAGE:
                binding = MasterBinding(state="unmastered:out_of_coverage",
                                        provisional=provisional,
                                        coverage_condition="fixture-out-of-coverage", **common)
            else:
                binding = MasterBinding(state="bound", master_id=master, rule="identity_key",
                                        **common)
            out[eid] = BindingRecord(ledger_event_id=event, binding=binding,
                                     char_start=span[0], char_end=span[1])
        if growth is not None:
            self._bind_growing(document, growth, stamped, out)
        return reported, out

    def _bind_growing(self, document: Any, call: Any, stamped: str,
                      out: dict[str, Any]) -> None:
        """0.60.0: every entity of a growing type, in entity-id order (see the class
        docstring); under growth ``on`` the call's output block is set."""
        from kgspin_interface.master_growth import GrowthOutput

        grown = self.grown_types()
        writes: list[Any] = []
        held: list[Any] = []
        entities = sorted((e for e in document.entities if e.entity_type in grown),
                          key=lambda e: e.entity_id)
        for seq, entity in enumerate(entities, start=1):
            out[entity.entity_id] = self._bind_grown(
                document, entity, grown[entity.entity_type], call, stamped, seq, writes, held)
        if call.growing:
            call.output = GrowthOutput(settings_source="artifact",
                                       source=call.source.describe().name,
                                       writes=tuple(writes), held=tuple(held))

    def _bind_grown(self, document: Any, entity: Any, settings: Any, call: Any, stamped: str,
                    seq: int, writes: list[Any], held: list[Any]) -> Any:
        """0.60.0: one entity of a growing type (see the class docstring). Scripted."""
        from kgspin_interface.ingest import BindingRecord
        from kgspin_interface.master_binding import (
            BindingCandidate,
            MasterBinding,
            ProvisionalKey,
            provisional_id,
            raw_name_of,
        )
        from kgspin_interface.master_growth import (
            AMBIGUOUS_REASONS,
            GROWN_AUTHORITY,
            GROWTH_STEP_OPS,
            HOLD_MIN_RELATIONSHIPS,
            MASTER_CREATE_OP,
            PPM,
            AdmissionTest,
            CandidateScore,
            GrowthDecision,
            GrowthWrite,
            HeldRow,
            grown_master_id,
            master_growth_settings_hash,
            type_family_of,
        )

        family = type_family_of(self.artifact, entity.entity_type)
        found = call.source.lookup(entity.name, entity.entity_type, family,
                                   doc_id=document.doc_id)
        name = unicodedata.normalize("NFC", entity.name)
        if call.growing:
            pool = list(found)
            names_of: Any = lambda c: c.names  # noqa: E731
        else:  # a frozen reload reads the snapshot's own names only
            pool = [c for c in found if c.origin == "snapshot"]
            names_of = lambda c: {c.canonical_name, *c.aliases}  # noqa: E731
        exact = [c for c in pool if raw_name_of(name) in {raw_name_of(n) for n in names_of(c)}]
        script = self.growth.get(name, "none") if call.growing else "none"
        top: dict[str, int] = {}
        if exact:
            step, reason = ("exact_alias", "exact_alias") if len(exact) == 1 else (
                "none", "ambiguous_tie")
            top = {c.master_id: PPM for c in exact}
        elif script == "fuzzy_alias" and pool:
            step, reason, top = "fuzzy_alias", "fuzzy_alias", {pool[0].master_id: 900_000}
        elif script == "ambiguous" and len(pool) >= 2:
            step, reason = "none", "ambiguous_tie"
            top = {c.master_id: 900_000 for c in pool[:2]}
        elif script == "admitted" and settings.mode == "grow":
            step, reason = "admitted", "admitted"
        elif script == "admitted":
            step, reason = "none", "snap_only"
        elif script == "held":
            step, reason = "none", "admission_held"
        else:
            step, reason = "none", "snap_only" if settings.mode == "snap_only" \
                else "admission_refused"
        floor = 300_000 if not top else 400_000
        def matched(c: Any) -> str:
            return str(next((n for n in sorted(names_of(c))
                             if raw_name_of(n) == raw_name_of(name)), c.canonical_name))

        scores = tuple(CandidateScore(
            master_id=c.master_id, origin=c.origin, matched_name=matched(c),
            token_overlap_ppm=top.get(c.master_id, floor),
            edit_similarity_ppm=top.get(c.master_id, floor),
            score_ppm=top.get(c.master_id, floor), used_ppm=top.get(c.master_id, floor),
            search_rank=c.search_rank) for c in pool)
        start = (document.text or "").find(entity.name)
        span = (start, start + len(entity.name)) if start >= 0 else (None, None)
        event = "bind-" + hashlib.sha256(json.dumps(
            [document.doc_id, entity.entity_id, stamped, "growth"]).encode()).hexdigest()[:16]
        common = {"reason": f"fixture-growth:{step}", "policy_version": "p1",
                  "coverage_version": "c1", "snapshot_version": "s1", "master_version": stamped}
        provisional = ProvisionalKey(raw_name=raw_name_of(name), discriminator=document.doc_id,
                                     discriminator_rule="source_document")
        bound_to = {"exact_alias": exact[0].master_id if exact else None,
                    "fuzzy_alias": pool[0].master_id if pool else None,
                    "admitted": grown_master_id(GROWN_AUTHORITY, family, name)}.get(step)
        if bound_to is not None:
            resulting = bound_to
            rule = {"exact_alias": "exact_alias", "fuzzy_alias": "fuzzy_alias",
                    "admitted": "grown_entity"}[step]
            binding = MasterBinding(state="bound", master_id=resulting, rule=rule, **common)
        elif reason in AMBIGUOUS_REASONS:
            resulting = provisional_id(entity.entity_type, provisional)
            rule = "exact_alias" if exact else "fuzzy_alias"
            binding = MasterBinding(
                state="ambiguous", provisional=provisional,
                candidates_on_refusal=tuple(BindingCandidate(master_id=m, rule=rule, key=name)
                                            for m in sorted(top)), **common)
        else:
            resulting = provisional_id(entity.entity_type, provisional)
            binding = MasterBinding(state="unmastered:no_match", provisional=provisional,
                                    **common)
        decision = None
        if call.growing:
            tests: tuple[Any, ...] = ()
            if step == "admitted":
                admission = settings.admission
                tests = tuple(AdmissionTest(test=t, required=getattr(admission, t),
                                            observed=getattr(admission, t), passed=True)
                              for t in ("min_documents", "min_genres",
                                        "min_same_maker_documents"))
            elif reason in ("admission_held", "admission_refused"):
                hold_met = reason == "admission_held"
                tests = (AdmissionTest(test="min_relationships",
                                       required=HOLD_MIN_RELATIONSHIPS, observed=int(hold_met),
                                       passed=hold_met),)
            op = GROWTH_STEP_OPS.get(step) if settings.mode == "grow" else None
            decision = GrowthDecision.seal(
                doc_id=document.doc_id, entity_id=entity.entity_id, seq=seq, name=name,
                entity_type=entity.entity_type, type_family=family, genre=call.genre,
                mode=settings.mode, step=step, state=binding.state, op=op, makers=(),
                candidates=scores, ranking_used="core", tests=tests,
                settings_hash=master_growth_settings_hash(settings),
                master_before=call.source.state(), resulting_id=resulting, reason=reason)
            if op is not None:
                origin = pool[0].origin if step == "fuzzy_alias" else "grown"
                writes.append(GrowthWrite(
                    op=op, master_id=resulting, name=name, entity_type=entity.entity_type,
                    type_family=family,
                    authority=GROWN_AUTHORITY if op == MASTER_CREATE_OP or origin == "grown"
                    else FIXTURE_MASTER_KIND,
                    decision_id=decision.decision_id, seq=seq))
            if reason == "admission_held":
                held.append(HeldRow(
                    would_be_id=grown_master_id(GROWN_AUTHORITY, family, name),
                    doc_id=document.doc_id, entity_id=entity.entity_id, name=name,
                    entity_type=entity.entity_type, type_family=family, genre=call.genre,
                    decision_id=decision.decision_id, seq=seq))
        return BindingRecord(ledger_event_id=event, binding=binding, char_start=span[0],
                             char_end=span[1], growth_decision=decision)


def fixture_versioned_extract_document(doc_id: str = "doc-0001",
                                       master_version: str = FIXTURE_EXTRACT_MASTER_VERSION
                                       ) -> Any:
    """0.56.0: :func:`fixture_extract_document` with its ``bound`` extract-time binding and the
    document both naming ``master_version`` (consistent): the supersede case's input."""
    doc = fixture_extract_document(doc_id, bound=True)
    record = doc.bindings["obj-0002"]
    binding = record.binding.model_copy(update={"master_version": master_version})
    return type(doc).model_validate({**doc.model_dump(), "master_version": master_version,
                                     "bindings": {"obj-0002": record.model_copy(
                                         update={"binding": binding}).model_dump()}})


def _edit_document(request: Any, **changes: Any) -> Any:
    return request.model_copy(update={"document": request.document.model_copy(update=changes)})


def _mismatched_map(request: Any) -> Any:
    from kgspin_interface.ingest import ChunkMap, text_digest

    doc = request.document
    spans = ((0, len(doc.text)),)
    return _edit_document(request, chunk_map=ChunkMap.of(FIXTURE_CHUNKER_FP,
                                                         text_digest(doc.text), spans))


def _unresolved_triple(request: Any) -> Any:
    triple = request.document.provenance_triple
    return _edit_document(request, provenance_triple=triple.model_copy(
        update={"code_sha": "unresolvable-core-rev"}))


def _foreign_kind(request: Any) -> Any:
    doc = request.document
    first = doc.entities[0].model_copy(update={"master_type": "unregistered-kind"})
    return _edit_document(request, entities=(first, *doc.entities[1:]))


def _protected_kind(request: Any) -> Any:
    doc = request.document
    first = doc.entities[0].model_copy(update={"master_type": FIXTURE_MASTER_KIND})
    return _edit_document(request, entities=(first, *doc.entities[1:]))


def _unknown_master(request: Any) -> Any:
    doc = fixture_extract_document(request.document.doc_id, bound=True)
    record = doc.bindings["obj-0002"]
    binding = record.binding.model_copy(update={"master_id": "master-absent"})
    return _edit_document(request, bindings={"obj-0002": record.model_copy(
        update={"binding": binding})})


def _master_version_mismatch(request: Any) -> Any:
    """A bound binding whose ``master_version`` is not the document's (0.54.0),
    built without validation (``model_copy``), as a producer bypassing the model would send it."""
    doc = fixture_extract_document(request.document.doc_id, bound=True)
    record = doc.bindings["obj-0002"]
    binding = record.binding.model_copy(update={"master_version": "b" * 64})
    return _edit_document(request, master_version="a" * 64, bindings={
        "obj-0002": record.model_copy(update={"binding": binding})})


def _lead_mismatch(request: Any) -> Any:
    """A fact whose ``provenance`` is not its lead assertion's, built without validation
    (``model_copy``), as a producer bypassing the model would send it (0.53.1)."""
    from kgspin_interface.graph_store import FactAssertion

    doc = request.document
    first, second = doc.relationships[0], doc.relationships[1]
    bad = first.model_copy(update={"assertions": (FactAssertion(provenance=second.provenance),)})
    return _edit_document(request, relationships=(bad, *doc.relationships[1:]))


def _bind_at(version: str) -> Any:
    """0.56.0: an edit that asks for an ingest-time binding against ``version``, built without
    validation (``model_copy``), as a caller bypassing the model would send it."""
    return lambda request: request.model_copy(update={"bind_master_version": version})


class IngestRefusalCase:
    """One shared refusal case: a ``store_state`` the implementation sets up, an ``edit`` of
    the fixture request, the ``action`` to run, and the reason both implementations must raise.

    ``action`` (0.56.0) is ``ingest`` (``ingest_extract(request)``) or ``rebind``
    (``rebind_document(request.document.doc_id, request.scope,
    master_version=request.bind_master_version)``); :meth:`run` dispatches."""

    def __init__(self, name: str, reason: str, *, store_state: str = "ready",
                 edit: Any = None, action: Literal["ingest", "rebind"] = "ingest") -> None:
        self.name, self.reason, self.store_state = name, reason, store_state
        self.edit = edit or (lambda request: request)
        self.action = action

    def run(self, store: Any, request: Any) -> Any:
        """Run this case's action on ``store`` with the (edited) ``request``."""
        if self.action == "rebind":
            return store.rebind_document(request.document.doc_id, request.scope,
                                         master_version=request.bind_master_version)
        return store.ingest_extract(request)

    def __repr__(self) -> str:
        return f"IngestRefusalCase({self.name!r} -> {self.reason})"


#: Store states a case may need. ``ready`` = migrated, counted, kind registry present, the
#: fixture master set ingested, the fixture chunker configured, and (0.56.0) a working
#: binder (:class:`FixtureBinder`, mode ``normal``). The ``binder_*`` states (0.56.0) are
#: ``ready`` with the binder absent (no hook configured), reporting another version, or
#: stamping another version on its bindings.
INGEST_STORE_STATES: tuple[str, ...] = (
    "ready", "migration_unreadable", "unmigrated", "uncounted", "no_kind_registry",
    "no_chunker", "binder_absent", "binder_reports_other_version",
    "binder_binding_other_version",
)

#: 0.56.0: the :class:`FixtureBinder` mode behind each binder store state (``None`` = absent).
INGEST_BINDER_STATES: dict[str, FixtureBinderMode | None] = {
    "binder_absent": None,
    "binder_reports_other_version": "reports_other_version",
    "binder_binding_other_version": "binding_other_version",
}

#: The cases every :class:`~kgspin_interface.ingest.IngestStore` implementation runs:
#: the fake and the adapter raise the SAME reason for each.
INGEST_REFUSAL_CASES: tuple[IngestRefusalCase, ...] = (
    IngestRefusalCase("newer contract version", "contract_version_unknown",
                      edit=lambda r: _edit_document(r, schema_version=99)),
    IngestRefusalCase("wrong destination", "contract_violation",
                      edit=lambda r: r.model_copy(update={"destination": "other/other"})),
    IngestRefusalCase("no triple", "provenance_missing",
                      edit=lambda r: _edit_document(r, provenance_triple=None)),
    IngestRefusalCase("unresolved triple", "provenance_missing", edit=_unresolved_triple),
    IngestRefusalCase("scope pipeline differs", "contract_violation",
                      edit=lambda r: r.model_copy(update={"scope": LinkScope(
                          pipeline="other-pipeline", family="example")})),
    IngestRefusalCase("migration state unreadable", "migration_state_unreadable",
                      store_state="migration_unreadable"),
    IngestRefusalCase("not migrated", "migration_partial", store_state="unmigrated"),
    IngestRefusalCase("not counted", "migration_partial", store_state="uncounted"),
    IngestRefusalCase("no kind registry", "guard_unresolvable", store_state="no_kind_registry"),
    IngestRefusalCase("emitted map disagrees", "chunk_map_mismatch", edit=_mismatched_map),
    IngestRefusalCase("no map, no chunker", "chunk_map_absent", store_state="no_chunker",
                      edit=lambda r: _edit_document(r, chunk_map=None)),
    IngestRefusalCase("no text, no map", "chunk_map_absent", store_state="no_chunker",
                      edit=lambda r: _edit_document(r, chunk_map=None, text=None)),
    IngestRefusalCase("unregistered kind", "kind_unregistered", edit=_foreign_kind),
    IngestRefusalCase("extract writes a protected target", "contract_violation",
                      edit=_protected_kind),
    IngestRefusalCase("lead assertion is not the provenance", "contract_violation",
                      edit=_lead_mismatch),
    IngestRefusalCase("binding names no master", "contract_violation", edit=_unknown_master),
    IngestRefusalCase("binding master_version differs from the document's", "contract_violation",
                      edit=_master_version_mismatch),
    # 0.56.0: the ingest-time binding. No "both bases" row:
    # extract bindings under an ingest basis are accepted (INGEST_ACCEPT_CASES).
    IngestRefusalCase("bind_master_version is @current", "contract_violation",
                      edit=_bind_at("@current")),
    IngestRefusalCase("bind_master_version is truncated", "contract_violation",
                      edit=_bind_at(FIXTURE_BIND_MASTER_VERSION[:12])),
    IngestRefusalCase("binder absent", "binder_unavailable", store_state="binder_absent",
                      edit=_bind_at(FIXTURE_BIND_MASTER_VERSION)),
    IngestRefusalCase("binder reports another version", "binder_version_mismatch",
                      store_state="binder_reports_other_version",
                      edit=_bind_at(FIXTURE_BIND_MASTER_VERSION)),
    IngestRefusalCase("ingest-time binding names another version", "binder_version_mismatch",
                      store_state="binder_binding_other_version",
                      edit=_bind_at(FIXTURE_BIND_MASTER_VERSION)),
    IngestRefusalCase("re-bind with no ingest record", "no_ingest_record",
                      edit=_bind_at(FIXTURE_BIND_MASTER_VERSION), action="rebind"),
)


class IngestAcceptCase:
    """0.56.0: one shared case that must SUCCEED (the counterpart of
    :class:`IngestRefusalCase`): ``edit`` of the fixture request, run on a ``ready`` store, and
    the ``binding_basis`` the result must report."""

    def __init__(self, name: str, basis: str, *, edit: Any) -> None:
        self.name, self.basis, self.edit = name, basis, edit

    def __repr__(self) -> str:
        return f"IngestAcceptCase({self.name!r} -> {self.basis})"


def _supersede(request: Any) -> Any:
    """Extract-time bindings (naming the extract's snapshot) plus an ingest-time binding
    against another: accepted, the ingest-time bindings win."""
    return request.model_copy(update={
        "document": fixture_versioned_extract_document(request.document.doc_id),
        "bind_master_version": FIXTURE_BIND_MASTER_VERSION})


#: 0.56.0: the cases every implementation must accept (the adapter runs them too).
INGEST_ACCEPT_CASES: tuple[IngestAcceptCase, ...] = (
    IngestAcceptCase("extract bindings plus bind_master_version: ingest-time binding wins",
                     "ingest", edit=_supersede),
)



def _expected_summary(assigned: str | None) -> str:
    if assigned is None:
        return "unmastered:no_match"
    if assigned == FIXTURE_AMBIGUOUS:
        return "ambiguous"
    if assigned == FIXTURE_OUT_OF_COVERAGE:
        return "unmastered:out_of_coverage"
    return "bound:identity_key"


class IngestReadBackCase:
    """0.57.0 (T2 / T-b): one shared ingest-then-read case. Every entity row the ingest writes,
    in every binding state, must read back through the store's PUBLIC entity reads
    (``get_entity``, ``neighbors``, ``neighborhood_subgraph``, ``iter_entities``) as a valid
    :class:`~kgspin_interface.graph_store.Entity` whose ``identity_status`` matches its
    ``binding_state`` (``mastered`` for ``bound:<rule>``, ``provisional`` otherwise).

    ``assignments`` is the :class:`FixtureBinder` input (``None`` = no ingest-time binding);
    an implementation maps it onto its own binder. ``extract`` picks the document
    (``plain`` / ``bound`` = an extract-time binding / ``versioned`` = the supersede input).
    ``action`` is ``ingest`` or ``rebind`` (an extract-basis ingest, then
    ``rebind_document`` with the assignments). Run it on a ``ready`` store with the fixture
    master set ingested: ``result = case.run(store, destination)``, then
    ``case.check(store, result)`` returns the problems (empty = conforms)."""

    def __init__(self, name: str, *, assignments: Mapping[str, str | None] | None = None,
                 extract: Literal["plain", "bound", "versioned"] = "plain",
                 action: Literal["ingest", "rebind"] = "ingest") -> None:
        self.name, self.extract, self.action = name, extract, action
        self.assignments = None if assignments is None else dict(assignments)

    def __repr__(self) -> str:
        return f"IngestReadBackCase({self.name!r})"

    def binder(self, **kwargs: Any) -> FixtureBinder | None:
        """The fake's binder for this case (``None`` when the case binds at extract time)."""
        return None if self.assignments is None else FixtureBinder(self.assignments, **kwargs)

    def document(self) -> Any:
        if self.extract == "versioned":
            return fixture_versioned_extract_document()
        return fixture_extract_document(bound=self.extract == "bound")

    def request(self, destination: str) -> Any:
        bind = (FIXTURE_BIND_MASTER_VERSION
                if self.assignments is not None and self.action == "ingest" else None)
        return fixture_ingest_request(destination, self.document(), bind_master_version=bind)

    def run(self, store: Any, destination: str) -> Any:
        request = self.request(destination)
        result = store.ingest_extract(request)
        if self.action == "rebind":
            result = store.rebind_document(request.document.doc_id, request.scope,
                                           master_version=FIXTURE_BIND_MASTER_VERSION)
        return result

    def expected(self, result: Any) -> dict[str, tuple[str | None, str | None, str | None]]:
        """Per extracted entity id: ``(binding_state, identity_status,
        binding_master_version)`` the read must return."""
        doc = self.document()
        out: dict[str, tuple[str | None, str | None, str | None]] = {}
        for entity in doc.entities:
            if result.binding_basis == "ingest":
                assert self.assignments is not None
                if entity.entity_id in self.assignments:
                    state = _expected_summary(self.assignments[entity.entity_id])
                    out[entity.entity_id] = (
                        state, "mastered" if state.startswith("bound:") else "provisional",
                        result.bound_with)
                else:
                    out[entity.entity_id] = (None, None, None)
            else:  # the extract's own row, unchanged; no ingest-time version
                out[entity.entity_id] = (entity.binding_state, entity.identity_status, None)
        return out

    def check(self, store: Any, result: Any) -> list[str]:
        from pydantic import ValidationError

        from kgspin_interface.graph_store import Entity, NeighborhoodQuery

        problems: list[str] = []
        want_basis = "ingest" if self.assignments is not None else (
            "extract" if self.extract != "plain" else "none")
        if result.binding_basis != want_basis:
            problems.append(f"binding_basis {result.binding_basis!r}, want {want_basis!r}")
        doc = self.document()
        named = {x for rel in doc.relationships for x in (rel.subject_id, rel.object_id)}
        expected = self.expected(result)
        read: dict[str, Any] = {}
        for eid in sorted(expected):
            try:
                entity = store.get_entity(eid)
            except ValidationError as exc:  # the store wrote a row its own read rejects
                problems.append(f"get_entity({eid!r}) raised: {exc.errors()[0].get('msg')}")
                continue
            if entity is None:
                if eid in named:
                    problems.append(f"get_entity({eid!r}) is None; the ingest wrote it")
                continue
            if not isinstance(entity, Entity):
                problems.append(f"get_entity({eid!r}) returned {type(entity).__name__}")
                continue
            read[eid] = entity
            got = (entity.binding_state, entity.identity_status, entity.binding_master_version)
            if got != expected[eid]:
                problems.append(f"{eid}: (binding_state, identity_status, "
                                f"binding_master_version) = {got!r}, want {expected[eid]!r}")
            if entity.binding_state is not None:
                want = "mastered" if entity.binding_state.startswith("bound:") else "provisional"
                if entity.identity_status != want:
                    problems.append(f"{eid}: identity_status {entity.identity_status!r} for "
                                    f"binding_state {entity.binding_state!r}")
        others: dict[str, dict[str, Any]] = {}
        try:
            for eid in read:
                for e in store.neighbors(eid, 1).entities:
                    others.setdefault("neighbors", {})[e.entity_id] = e
            view = store.neighborhood_subgraph(NeighborhoodQuery(seed_ids=tuple(read), hops=1))
            others["neighborhood_subgraph"] = {e.entity_id: e for e in view.entities}
            others["iter_entities"] = {e.entity_id: e for page in store.iter_entities()
                                       for e in page}
        except ValidationError as exc:
            problems.append(f"an entity read raised: {exc.errors()[0].get('msg')}")
        fields = ("binding_state", "identity_status", "binding_master_version")
        for path, seen in sorted(others.items()):
            for eid, entity in sorted(read.items()):
                other = seen.get(eid)
                if other is None:
                    problems.append(f"{path} does not return {eid}")
                elif any(getattr(other, f) != getattr(entity, f) for f in fields):
                    problems.append(f"{path} returns {eid} with binding fields differing "
                                    "from get_entity")
        return problems


#: 0.57.0 (T-b): the shared ingest-then-read cases (the adapter runs them on its real store).
INGEST_READ_BACK_CASES: tuple[IngestReadBackCase, ...] = (
    IngestReadBackCase("ingest-time binding: bound, ambiguous, out_of_coverage",
                       assignments={"obj-0001": FIXTURE_AMBIGUOUS,
                                    "obj-0002": FIXTURE_MASTER_ID,
                                    "obj-0003": FIXTURE_OUT_OF_COVERAGE}),
    IngestReadBackCase("ingest-time binding: no_match everywhere",
                       assignments={"obj-0001": None, "obj-0002": None, "obj-0003": None}),
    IngestReadBackCase("ingest-time binding supersedes extract-time bindings",
                       assignments={"obj-0001": None, "obj-0002": FIXTURE_MASTER_ID,
                                    "obj-0003": FIXTURE_OUT_OF_COVERAGE},
                       extract="versioned"),
    IngestReadBackCase("extract-time bindings only", extract="bound"),
    IngestReadBackCase("no bindings"),
    IngestReadBackCase("re-bind of an extract-basis ingest",
                       assignments={"obj-0001": FIXTURE_AMBIGUOUS, "obj-0002": FIXTURE_MASTER_ID,
                                    "obj-0003": None},
                       extract="bound", action="rebind"),
)

class InMemoryIngest(InMemorySourceLinkStore):
    """A dict-backed :class:`~kgspin_interface.ingest.IngestStore`.

    It runs the refusals in the same order as the adapter (destination, provenance, scope;
    migration state; kind registry; chunk map; kinds; bindings) and counts them by reason.
    Protection is resolved through :func:`~kgspin_interface.ingest.is_protected` on the
    registry, never through a caller guard. ``state`` is one of :data:`INGEST_STORE_STATES`.
    Link and chunk ids are the fake's own (stable, but not the adapter's). The admission filter
    is declared (``admit_mention_only``, default off) and recorded on every result, as the
    adapter does.
    """

    def __init__(self, destination: str = "fake/fake", *, chunker: Any = None,
                 state: str = "ready", admit_mention_only: bool = False,
                 binder: Any = None,
                 growth_answers: Mapping[str, Sequence[Any]] | None = None) -> None:
        super().__init__()
        self.admit_mention_only = admit_mention_only
        from kgspin_interface.ingest import INGEST_REFUSAL_REASONS, KindEntry

        self._destination = destination
        self.chunker = chunker
        self.state = state
        #: 0.56.0: the binder (a :class:`FixtureBinder`, or anything with its ``bind``);
        #: ``None`` = no binder hook configured (an ingest-time binding refuses
        #: ``binder_unavailable``).
        self.binder = binder
        self.kind_registry: dict[str, KindEntry] | None = (
            None if state == "no_kind_registry" else {})
        self.refusals: dict[str, int] = {r: 0 for r in INGEST_REFUSAL_REASONS}
        self.sidecar: dict[str, Any] = {}
        #: 0.56.0: per document, the bindings of record (the ones linked).
        self.bindings_of_record: dict[str, dict[str, Any]] = {}
        #: 0.56.0: per document, the extract bindings retained as ``extract_binding``
        #: provenance under an ingest-time binding (never linked).
        self.extract_binding: dict[str, list[Any]] = {}
        #: 0.60.0: per base snapshot id, the candidate source growth runs through (a
        #: :class:`ScriptedCandidateStore` over the masters ingested so far, answering from
        #: ``growth_answers``; built at the first growth-capable ingest against that snapshot).
        self.growth_answers: dict[str, Any] = dict(growth_answers or {})
        self.growth_sources: dict[str, ScriptedCandidateStore] = {}
        self._growth_call: Any = None

    @property
    def destination(self) -> str:
        return self._destination

    def ingest_refusals(self) -> dict[str, int]:
        return dict(self.refusals)

    def bindings_for_masters(
        self, master_ids: frozenset[str]
    ) -> dict[str, tuple[tuple[str, str], ...]]:
        """As the adapter: master ← ``master_binding`` link ← the binding record (here, the
        stored extract's ``bindings``). A bind link with no record behind it raises
        :class:`~kgspin_interface.ingest.BindingUnresolvable`; the entity is never guessed."""
        from kgspin_interface.ingest import BindingUnresolvable
        from kgspin_interface.master_binding import MASTER_BINDING_MECHANISM

        out: dict[str, set[tuple[str, str]]] = {}
        unresolved: list[str] = []
        for link in self.links.values():
            if (link.target_kind != "entity" or link.target_id not in master_ids
                    or link.decision is None
                    or link.decision.mechanism != MASTER_BINDING_MECHANISM):
                continue
            records = (self.bindings_of_record.get(link.doc_id, {})
                       if link.doc_id in self.sidecar else {})
            entities = [eid for eid, record in records.items()
                        if record.ledger_event_id == link.decision.ledger_event_id
                        and record.binding.master_id == link.target_id]
            if len(entities) != 1:
                unresolved.append(link.link_id)
                continue
            out.setdefault(link.target_id, set()).add((link.doc_id, entities[0]))
        if unresolved:
            raise BindingUnresolvable(sorted(unresolved))
        return {m: tuple(sorted(pairs)) for m, pairs in sorted(out.items())}

    def _is_target_protected(self, key: tuple[str, str], record: Mapping[str, Any],
                             protected: ProtectedTargets) -> bool:
        from kgspin_interface.ingest import is_protected, kind_of

        return is_protected(kind_of(record), self.kind_registry or {})

    def _refuse(self, exc: Exception) -> None:
        from kgspin_interface.ingest import IngestRefused

        if isinstance(exc, IngestRefused):
            self.refusals[exc.reason.value] += 1

    def _check_store(self, doc_id: str | None) -> None:
        from kgspin_interface.ingest import IngestRefusalReason as R
        from kgspin_interface.ingest import IngestRefused

        if self.state == "migration_unreadable":
            raise IngestRefused(R.MIGRATION_STATE_UNREADABLE, "fake state", doc_id=doc_id)
        if self.state in ("unmigrated", "uncounted"):
            raise IngestRefused(R.MIGRATION_PARTIAL, f"fake state {self.state}", doc_id=doc_id)
        if self.kind_registry is None:
            raise IngestRefused(R.GUARD_UNRESOLVABLE, "no kind registry", doc_id=doc_id)

    def ingest_master(self, master_set: Any, destination: str) -> Any:
        from kgspin_interface.ingest import (
            IngestRefusalReason as R,
        )
        from kgspin_interface.ingest import (
            IngestRefused,
            KindEntry,
            MasterIngestResult,
        )

        try:
            if destination != self._destination:
                raise IngestRefused(R.CONTRACT_VIOLATION, "destination differs")
            self._check_store(None)
            assert self.kind_registry is not None
            have = self.kind_registry.get(master_set.kind)
            if have is not None and have.is_protected != master_set.is_protected:
                raise IngestRefused(R.CONTRACT_VIOLATION,
                                    f"kind {master_set.kind!r} is registered with "
                                    f"is_protected={have.is_protected}")
        except IngestRefused as exc:
            self._refuse(exc)
            raise
        source = f"{master_set.source.pipeline_version}|{master_set.source.bundle_version}"
        self.kind_registry[master_set.kind] = KindEntry(
            kind=master_set.kind, is_protected=master_set.is_protected, source=source)
        for entity in master_set.entities:
            self.targets[("entity", entity.entity_id)] = entity.model_dump()
        return MasterIngestResult(kind=master_set.kind, is_protected=master_set.is_protected,
                                  entities_written=len(master_set.entities),
                                  registry_written=have is None)

    def ingest_extract(self, request: Any) -> Any:
        from kgspin_interface.ingest import IngestRefused

        try:
            return self._ingest(request)
        except IngestRefused as exc:
            self._refuse(exc)
            raise

    def rebind_document(self, doc_id: str, scope: Any, *, master_version: str | None) -> Any:
        """0.56.0, as the adapter's ``rebind_document``: re-bind a stored extract against
        ``master_version`` without re-extracting, through the same ingest. A document with no
        stored ingest record refuses ``no_ingest_record``; it never falls back to a
        re-extract."""
        from kgspin_interface.ingest import IngestRefusalReason as R
        from kgspin_interface.ingest import IngestRefused, IngestRequest

        try:
            doc = self.sidecar.get(doc_id)
            if doc is None:
                raise IngestRefused(R.NO_INGEST_RECORD,
                                    "no stored ingest record (no stored extract) to re-bind",
                                    doc_id=doc_id)
            try:
                request = IngestRequest(document=doc, destination=self._destination,
                                        scope=scope, bind_master_version=master_version)
            except ValidationError as exc:  # e.g. master_version is @current
                raise IngestRefused(R.CONTRACT_VIOLATION, str(exc)[:500],
                                    doc_id=doc_id) from exc
            return self._ingest(request)
        except IngestRefused as exc:
            self._refuse(exc)
            raise

    def _ingest_time_bindings(self, request: Any) -> dict[str, Any]:
        """Run the binder against ``request.bind_master_version`` and check what it returns
        (before any row is written)."""
        from kgspin_interface.ingest import (
            IngestRefusalReason as R,
        )
        from kgspin_interface.ingest import (
            IngestRefused,
            ingest_binding_conflict,
        )

        doc, version = request.document, request.bind_master_version
        if self.binder is None:
            raise IngestRefused(R.BINDER_UNAVAILABLE, "no binder configured",
                                doc_id=doc.doc_id)
        growing = getattr(request, "master_growth", None) == "on"
        grows = (callable(getattr(self.binder, "grown_types", None))
                 and getattr(self.binder, "growth_settings", None) is not None)
        if growing and not grows:
            raise IngestRefused(R.BINDER_UNAVAILABLE, "master_growth 'on' but the binder has no "
                                "growth path", doc_id=doc.doc_id)
        call = (_FixtureGrowthCall(self._growth_source(version), growing=growing)
                if grows else None)
        self._growth_call = call
        try:
            reported, bindings = (self.binder.bind(doc, version, growth=call)
                                  if call is not None else self.binder.bind(doc, version))
        except Exception as exc:  # the binder program failed: fail loud, never persist unbound
            raise IngestRefused(R.BINDER_UNAVAILABLE, f"binder failed: {type(exc).__name__}",
                                doc_id=doc.doc_id) from exc
        if reported != version:
            raise IngestRefused(R.BINDER_VERSION_MISMATCH,
                                f"binder reports master version {reported!r}, the request "
                                f"names {version!r}", doc_id=doc.doc_id)
        conflict = ingest_binding_conflict(request, bindings)
        if conflict:
            raise IngestRefused(R.BINDER_VERSION_MISMATCH, conflict, doc_id=doc.doc_id)
        known = {e.entity_id for e in doc.entities}
        for eid in bindings:
            if eid not in known:
                raise IngestRefused(R.CONTRACT_VIOLATION,
                                    f"binder bound {eid!r}, which is not an entity of this "
                                    "document", doc_id=doc.doc_id)
        if call is not None and call.output is not None:
            self._apply_growth(call, doc.doc_id)
        return dict(bindings)

    def _growth_source(self, snapshot_id: str) -> ScriptedCandidateStore:
        """0.60.0: the candidate source of one base snapshot (built once, from the masters
        ingested so far; a master whose type has no family in the binder's artifact is left
        out)."""
        from kgspin_interface.master_growth import GrowthRefused, type_family_of

        if snapshot_id not in self.growth_sources:
            artifact = getattr(self.binder, "artifact", None) or fixture_growth_artifact()
            masters = []
            for (kind, _), row in sorted(self.targets.items()):
                if kind != "entity" or row.get("master_type") is None:
                    continue
                try:
                    family = type_family_of(artifact, row["entity_type"])
                except GrowthRefused:
                    continue
                masters.append(SeedMaster(
                    master_id=row["entity_id"], canonical_name=row["name"],
                    aliases=tuple(row.get("aliases") or ()), entity_type=row["entity_type"],
                    type_family=family))
            self.growth_sources[snapshot_id] = ScriptedCandidateStore(
                masters, answers=self.growth_answers, snapshot_id=snapshot_id)
        return self.growth_sources[snapshot_id]

    def _apply_growth(self, call: Any, doc_id: str) -> None:
        """0.60.0: after the binder returned, the output block goes to the source's log (all or
        nothing), then each new master becomes a protected master row; the document's own
        transaction follows."""
        from kgspin_interface.graph_store import Entity
        from kgspin_interface.ingest import IngestRefusalReason as R
        from kgspin_interface.ingest import IngestRefused
        from kgspin_interface.master_growth import MASTER_CREATE_OP, GrowthRefused

        try:
            call.source.apply(call.output)
        except GrowthRefused as exc:
            raise IngestRefused(R.CONTRACT_VIOLATION, str(exc)[:500], doc_id=doc_id) from exc
        for write in call.output.writes:
            if write.op == MASTER_CREATE_OP:
                self.targets[("entity", write.master_id)] = Entity(
                    entity_id=write.master_id, entity_type=write.entity_type, name=write.name,
                    master_type=FIXTURE_MASTER_KIND).model_dump()

    def _ingest(self, request: Any) -> Any:
        from kgspin_interface.graph_store import GraphWithProvenance
        from kgspin_interface.ingest import (
            ChunkMap,
            IngestRefused,
            IngestResult,
            check_request,
            is_protected,
            kind_of,
            resolve_chunk_map,
            text_digest,
        )
        from kgspin_interface.ingest import (
            IngestRefusalReason as R,
        )
        from kgspin_interface.master_binding import master_binding_link_decision
        from kgspin_interface.source_links import Chunk, SourceLink

        doc = request.document
        check_request(request, self._destination)
        self._check_store(doc.doc_id)
        recomputed = None
        if self.chunker is not None and doc.text is not None:
            spans = self.chunker.plan({doc.doc_id: doc.text})[doc.doc_id]
            recomputed = ChunkMap.of(self.chunker.fingerprint, text_digest(doc.text), spans)
        cmap, basis = resolve_chunk_map(doc, recomputed)
        # 0.56.0: the bindings of record. With bind_master_version the binder's win, and the
        # extract's are retained as extract_binding provenance (never linked, never merged)
        bind_version = getattr(request, "bind_master_version", None)
        service_hash = None
        self._growth_call = None
        if bind_version is not None:
            of_record = self._ingest_time_bindings(request)
            retained = [doc.bindings[k] for k in sorted(doc.bindings)]
            binding_basis = "ingest"
            service_hash = getattr(self.binder, "binding_service_hash", None)
        else:
            of_record, retained = dict(doc.bindings), []
            binding_basis = "extract" if of_record else "none"
        registry = self.kind_registry or {}
        for entity in doc.entities:
            if is_protected(kind_of(entity), registry):
                raise IngestRefused(R.CONTRACT_VIOLATION,
                                    f"entity {entity.entity_id!r} has a protected kind; masters "
                                    "come from ingest_master", doc_id=doc.doc_id)
        for rel in doc.relationships:
            # 0.53.1: the lead is never guessed (the model validates it; a copy can bypass that)
            if rel.assertions and rel.assertions[0].provenance != rel.provenance:
                raise IngestRefused(R.CONTRACT_VIOLATION,
                                    f"relationship {rel.rel_id!r}: provenance is not the lead "
                                    "assertion's", doc_id=doc.doc_id)
        for record in of_record.values():
            mid = record.binding.master_id
            if mid is not None and ("entity", mid) not in self.targets:
                raise IngestRefused(R.CONTRACT_VIOLATION, f"binding names no master {mid!r}",
                                    doc_id=doc.doc_id)
        chunks = [Chunk(chunk_id=f"{doc.doc_id}#u", doc_id=doc.doc_id, ordinal=-1,
                        chunker_fp=cmap.chunker_fp)]
        for i, (a, b) in enumerate(cmap.spans):
            chunks.append(Chunk(chunk_id=f"{doc.doc_id}#{i}", doc_id=doc.doc_id, ordinal=i,
                                char_start=a, char_end=b, chunker_fp=cmap.chunker_fp,
                                content_hash=text_digest((doc.text or "")[a:b])))

        def chunk_for(span: tuple[int, int] | None) -> Chunk:
            if span is not None:
                hits = [c for c in chunks[1:] if c.char_start <= span[0] and span[1] <= c.char_end]
                if len(hits) == 1:
                    return hits[0]
            return chunks[0]

        links: dict[str, SourceLink] = {}

        def add(kind: str, target: str, span: tuple[int, int] | None, basis_: str,
                decision: Any = None) -> None:
            chunk = chunk_for(span)
            if chunk.is_unplaced:
                span, basis_ = None, "unplaced"
            lid = hashlib.sha256(json.dumps([kind, target, chunk.chunk_id, span, basis_,
                                             request.scope.family]).encode()).hexdigest()[:24]
            if decision is None and lid in links and links[lid].decision is not None:
                return  # one span, one link: the one carrying a decision is kept (0.53.1)
            links[lid] = SourceLink(
                link_id=lid, target_kind=kind, target_id=target, chunk_id=chunk.chunk_id,  # type: ignore[arg-type]
                doc_id=doc.doc_id, char_start=span[0] if span else None,
                char_end=span[1] if span else None, span_basis=basis_, scope=request.scope,  # type: ignore[arg-type]
                link_class="evidence" if decision is not None else "source_text",
                decision=decision)

        for rel in doc.relationships:
            # 0.53.0: every assertion of the fact is linked at its own evidence; a record
            # without assertions is its one lead assertion. 0.53.1: the
            # decision is the fact's (rule_provenance), on the lead's link only; each further
            # assertion is a source_text link
            lead_event = rel.rule_provenance.event_id if rel.rule_provenance else None
            record = doc.decisions.get(lead_event) if lead_event else None
            reads = ([a.provenance for a in rel.assertions] if rel.assertions
                     else [rel.provenance])
            for i, prov in enumerate(reads):
                span = (prov.source_span.char_start, prov.source_span.char_end) if prov else None
                add("relationship", rel.rel_id, span, "located",
                    record.decision if record and i == 0 else None)
                for end in (rel.subject_id, rel.object_id):
                    add("entity", end, span, "endpoint_of_relationship")
        for record in of_record.values():
            if record.binding.master_id is None:
                continue
            span = ((record.char_start, record.char_end)
                    if record.char_start is not None else None)
            add("entity", record.binding.master_id, span, "located",
                master_binding_link_decision(record.ledger_event_id, record.binding))
        named = {x for rel in doc.relationships for x in (rel.subject_id, rel.object_id)}
        if self.admit_mention_only:
            for entity in doc.entities:
                if entity.entity_id not in named:
                    add("entity", entity.entity_id, None, "unplaced")
            admitted = doc.entities
        else:
            admitted = tuple(e for e in doc.entities if e.entity_id in named)
        if bind_version is not None:
            admitted = self._bound_rows(admitted, of_record, bind_version, doc.doc_id)
        used = {link.chunk_id for link in links.values()}
        assert doc.provenance_triple is not None
        graph = GraphWithProvenance(entities=admitted, relationships=doc.relationships,
                                    provenance_triple=doc.provenance_triple)
        before = {k for k, v in self.links.items()
                  if v.doc_id == doc.doc_id and v.scope == request.scope}
        try:
            result = self.replace_document(
                doc.doc_id, request.scope, graph,
                tuple(sorted(links.values(), key=lambda l: l.link_id)),
                tuple(c for c in chunks if c.chunk_id in used), ProtectedTargets())
        except ValueError as exc:
            raise IngestRefused(R.CONTRACT_VIOLATION, str(exc), doc_id=doc.doc_id) from exc
        self.sidecar[doc.doc_id] = doc  # the source extract, never rewritten
        self.bindings_of_record[doc.doc_id] = of_record
        self.extract_binding[doc.doc_id] = retained
        by_state: dict[str, dict[str, int]] = {}
        for role, records in (("linked", list(of_record.values())),
                              ("extract_binding", retained)):
            for record in records:
                counts = by_state.setdefault(role, {})
                counts[record.binding.state] = counts.get(record.binding.state, 0) + 1
        growth_fields: dict[str, Any] = {}
        call = self._growth_call
        if call is not None and call.growing:
            counts = {step: 0 for step in _growth_steps()}
            for record in of_record.values():
                if record.growth_decision is not None:
                    counts[record.growth_decision.step] += 1
            growth_fields = {"growth_by_step": counts, "master_after": call.source.state()}
        return IngestResult(
            **growth_fields,
            doc_id=doc.doc_id, links_written=result.links_written,
            links_deleted=result.links_deleted, links_removed=len(before - set(links)),
            chunks_written=result.chunks_written, chunks_deleted=result.chunks_deleted,
            targets_deleted=result.targets_deleted, attempts=1, chunk_map_basis=basis,
            chunk_map_fingerprint=cmap.fingerprint, admit_mention_only=self.admit_mention_only,
            entities_not_admitted=len(doc.entities) - len(admitted),
            binding_basis=binding_basis, bound_with=bind_version,
            bindings_by_state={r: dict(sorted(c.items())) for r, c in sorted(by_state.items())},
            binding_service_hash=service_hash)

    @staticmethod
    def _bound_rows(entities: Any, of_record: Mapping[str, Any], master_version: str,
                    doc_id: str) -> tuple[Any, ...]:
        """0.57.0, as the adapter: the extracted entity rows an ingest-time binding
        writes carry ``binding_state`` (the record's summary), ``identity_status`` (derived from
        it) and ``binding_master_version``. A row with no record of this ingest carries no
        binding (the ingest-time binding wins, so an extract-time state is not kept). Each row
        is validated as :class:`~kgspin_interface.graph_store.Entity` BEFORE anything is
        written: a row the read path would reject refuses ``contract_violation``."""
        from kgspin_interface.graph_store import Entity
        from kgspin_interface.ingest import IngestRefusalReason as R
        from kgspin_interface.ingest import IngestRefused

        rows = []
        for entity in entities:
            record = of_record.get(entity.entity_id)
            columns: dict[str, Any] = {"binding_state": None, "identity_status": None,
                                       "binding_master_version": None}
            if record is not None:
                columns = {"binding_state": record.binding.binding_state_summary,
                           "identity_status": record.binding.identity_status,
                           "binding_master_version": master_version}
            try:
                rows.append(Entity.model_validate({**entity.model_dump(), **columns}))
            except ValidationError as exc:
                raise IngestRefused(
                    R.CONTRACT_VIOLATION,
                    f"entity {entity.entity_id!r}: the ingest-time binding gives a row the "
                    f"Entity read rejects: {exc.errors()[0].get('msg')}", doc_id=doc_id) from exc
        return tuple(rows)

    # --- 0.57.0: the entity reads (the adapter's GraphStore reads, over the same rows) ---

    def _entity(self, entity_id: str) -> Any:
        from kgspin_interface.graph_store import Entity

        record = self.targets.get(("entity", entity_id))
        # validated on read, as the adapter's entity_from_row: a bad row raises, never hides
        return None if record is None else Entity.model_validate(record)

    def _edges(self) -> list[Any]:
        from kgspin_interface.graph_store import RelationshipDetail

        return [RelationshipDetail.model_validate(record)
                for (kind, _), record in sorted(self.targets.items()) if kind == "relationship"]

    @staticmethod
    def _light(rel: Any) -> Any:
        from kgspin_interface.graph_store import Relationship

        return Relationship(rel_id=rel.rel_id, subject_id=rel.subject_id,
                            predicate=rel.predicate, object_id=rel.object_id,
                            trusted=rel.trusted,
                            source_doc_id=rel.provenance.source_doc_id if rel.provenance
                            else None)

    def get_entity(self, entity_id: str) -> Any:
        """The stored row of ``entity_id`` as an :class:`~kgspin_interface.graph_store.Entity`,
        or None."""
        return self._entity(entity_id)

    def neighbors(self, node_id: str, hops: int) -> Any:
        """The ``hops``-bounded neighborhood of ``node_id`` as a ``GraphView`` (seed included
        when stored)."""
        from kgspin_interface.graph_store import GraphView

        edges, reached = self._edges(), [node_id]
        for _ in range(max(hops, 0)):
            grew = [far for r in edges for near, far in ((r.subject_id, r.object_id),
                                                        (r.object_id, r.subject_id))
                    if near in reached and far not in reached]
            if not grew:
                break
            reached.extend(dict.fromkeys(grew))
        kept = [e for e in (self._entity(i) for i in reached) if e is not None]
        ids = {e.entity_id for e in kept}
        return GraphView(entities=tuple(kept), relationships=tuple(
            self._light(r) for r in edges if r.subject_id in ids and r.object_id in ids))

    def neighborhood_subgraph(self, q: Any) -> Any:
        """The budgeted neighborhood of ``q.seed_ids`` as a ``NeighborhoodView``; what it
        withheld is counted on exactly one axis and ``complete`` is derived from the counts."""
        from kgspin_interface.graph_store import NeighborhoodView, TrustFilter

        if not q.seed_ids:
            return NeighborhoodView(seed_ids=(), hops_requested=0, hops_traversed=0)
        edges = [r for r in self._edges()
                 if not (q.exclude_self_loops and r.subject_id == r.object_id)
                 and r.predicate not in q.exclude_predicates
                 and not any(r.predicate.startswith(p) for p in q.exclude_predicate_prefixes)
                 and not (q.trust is TrustFilter.TRUSTED_ONLY and not r.trusted)]
        reached, traversed = list(dict.fromkeys(q.seed_ids)), 0
        for hop in range(1, q.hops + 1):
            grew = [far for r in edges for near, far in ((r.subject_id, r.object_id),
                                                        (r.object_id, r.subject_id))
                    if near in reached and far not in reached]
            if not grew:
                break
            reached.extend(dict.fromkeys(grew))
            traversed = hop
        beyond = {far for r in edges for near, far in ((r.subject_id, r.object_id),
                                                       (r.object_id, r.subject_id))
                  if near in reached and far not in reached}
        kept = [e for e in (self._entity(i) for i in reached[:q.node_budget]) if e is not None]
        ids = {e.entity_id for e in kept}
        among = [r for r in edges if r.subject_id in ids and r.object_id in ids]
        shown = among[:q.edge_budget]
        return NeighborhoodView(
            entities=tuple(kept), relationships=tuple(self._light(r) for r in shown),
            seed_ids=tuple(q.seed_ids), hops_requested=q.hops, hops_traversed=traversed,
            nodes_beyond_hops=len(beyond),
            nodes_beyond_budget=max(0, len(reached) - q.node_budget),
            edges_beyond_budget=len(among) - len(shown),
            complete=not beyond and len(reached) <= q.node_budget
            and len(among) <= q.edge_budget)

    def iter_entities(self, q: Any = None, *, page_size: int | None = None) -> Any:
        """Every stored entity row, in id order, in pages of ``page_size`` (default 500), as
        the adapter's bulk scan; ``q.node_types`` filters when given."""
        size = page_size or 500
        kinds = set(q.node_types) if q is not None and q.node_types else None
        rows = [e for e in (self._entity(eid) for kind, eid in sorted(self.targets)
                            if kind == "entity")
                if e is not None and (kinds is None or e.entity_type in kinds)]
        for start in range(0, len(rows), size):
            yield tuple(rows[start:start + size])


__all__ += [
    "FIXTURE_AMBIGUOUS",
    "FIXTURE_BINDING_SERVICE_HASH",
    "FIXTURE_BIND_MASTER_VERSION",
    "FIXTURE_CHUNKER_FP",
    "FIXTURE_CHUNK_SPANS",
    "FIXTURE_EXTRACT_MASTER_VERSION",
    "FIXTURE_MASTER_ID",
    "FIXTURE_MASTER_KIND",
    "FIXTURE_OUT_OF_COVERAGE",
    "FixtureBinder",
    "FixtureBinderFailed",
    "FixtureBinderMode",
    "FixtureChunker",
    "INGEST_ACCEPT_CASES",
    "INGEST_BINDER_STATES",
    "INGEST_READ_BACK_CASES",
    "INGEST_REFUSAL_CASES",
    "INGEST_STORE_STATES",
    "InMemoryIngest",
    "IngestAcceptCase",
    "IngestReadBackCase",
    "IngestRefusalCase",
    "fixture_extract_document",
    "fixture_ingest_request",
    "fixture_versioned_extract_document",
    "fixture_master_set",
    "fixture_triple",
]


# ---------------------------------------------------------------------------
# 0.55.0: the promotion receipt, the master diff, the drift kit
# ---------------------------------------------------------------------------

FIXTURE_DOMAIN = "example-domain"
FIXTURE_RULE_VERSION = "rules-1"
FIXTURE_ALIAS_KIND = "example-alias-kind"


def fixture_master_snapshot(**overrides: Any) -> Any:
    """A sealed :class:`~kgspin_interface.master_snapshot.MasterSnapshot` over two synthetic
    sources (a first snapshot: no parent, no stoplist). ``overrides`` replace manifest fields."""
    from kgspin_interface.master_snapshot import MasterSnapshot, MasterSourceRef

    fields: dict[str, Any] = dict(
        domain=FIXTURE_DOMAIN, content_hash="2" * 64, rule_version=FIXTURE_RULE_VERSION,
        sources=(MasterSourceRef(name="source-a", kind=FIXTURE_MASTER_KIND,
                                 export_hash="1" * 64, entity_count=3),
                 MasterSourceRef(name="source-b", kind=FIXTURE_MASTER_KIND,
                                 export_hash="3" * 64, entity_count=2)))
    fields.update(overrides)
    return MasterSnapshot.seal(**fields)


def fixture_floor_row(**overrides: Any) -> Any:
    """A consistent :class:`~kgspin_interface.master_promotion.PromotionFloorRow`: n = 39,
    k = 0, m = 1, alpha 0.05, so confidence 0.95; the bound 1 - 0.05^(1/39) = 0.07394
    passes 0.10."""
    from kgspin_interface.master_promotion import PromotionFloorRow

    fields: dict[str, Any] = dict(
        candidate="candidate-0001", fired_documents=39, confirmed_contexts=0, m=1,
        familywise_alpha=0.05, per_candidate_confidence=0.95,
        method="clopper_pearson_one_sided", upper_bound=0.07394, threshold=0.10,
        verdict="pass")
    fields.update(overrides)
    return PromotionFloorRow(**fields)


def fixture_promotion_approval(**overrides: Any) -> Any:
    from datetime import UTC, datetime

    from kgspin_interface.master_promotion import PromotionApproval

    fields: dict[str, Any] = dict(
        approver_role="approver", words="approved as scoped", scope="promote the fixture "
        "snapshot for the example domain", recorded_by="recorder", session_id="session-0001",
        recorded_at=datetime(2026, 11, 1, tzinfo=UTC))
    fields.update(overrides)
    return PromotionApproval(**fields)


def fixture_promotion_receipt_fields(**overrides: Any) -> dict[str, Any]:
    """The field dict :func:`fixture_promotion_receipt` seals. ``outcome="refused"`` switches
    the defaults to a floor refusal: an ``inconclusive`` row, no approval, a reason."""
    from kgspin_interface.master_promotion import PromotionReadoutRef

    snapshot = fixture_master_snapshot()
    refused = overrides.get("outcome") == "refused"
    fields: dict[str, Any] = dict(
        outcome="promoted", domain=snapshot.domain, snapshot_id=snapshot.snapshot_id,
        parent_snapshot=None, rule_version=snapshot.rule_version, current_before=None,
        floor=(fixture_floor_row(verdict="inconclusive", upper_bound=0.26),) if refused
        else (fixture_floor_row(),),
        discovery_doc_ids=("doc-d01", "doc-d02"),
        measurement_doc_ids=("doc-m01", "doc-m02", "doc-m03"),
        sample="out_of_sample", power="powered", overlap_check="PASS",
        round_triple=fixture_triple(),  # type: ignore[no-untyped-call]
        round_master_version=snapshot.snapshot_id,
        baseline_master_version="b" * 64,
        readout_ref=PromotionReadoutRef(path="readouts/round-0001.json", sha256="c" * 64),
        recall_cost_edges_removed=0,
        approval=None if refused else fixture_promotion_approval(),
        refusal_reason="floor: upper bound above threshold" if refused else None)
    fields.update(overrides)
    if "snapshot_id" in overrides and "round_master_version" not in overrides:
        fields["round_master_version"] = overrides["snapshot_id"]
    return fields


def fixture_promotion_receipt(**overrides: Any) -> Any:
    """A sealed :class:`~kgspin_interface.master_promotion.PromotionReceipt` for
    :func:`fixture_master_snapshot`: by default a domain's FIRST promotion (``parent_snapshot``
    and ``current_before`` both ``None``), ``promoted``. ``outcome="refused"`` gives the
    recorded floor refusal. ``overrides`` replace receipt fields."""
    from kgspin_interface.master_promotion import PromotionReceipt

    return PromotionReceipt.seal(**fixture_promotion_receipt_fields(**overrides))


class PromotionReceiptRefusalCase:
    """One shared receipt refusal: ``overrides`` of the fixture receipt fields, and a
    ``reason`` the refusal message contains. The model refuses each; the adapter's
    ``promote`` must refuse each too (the :class:`IngestRefusalCase` pattern)."""

    def __init__(self, name: str, reason: str, overrides: Any) -> None:
        self.name, self.reason, self._overrides = name, reason, overrides

    def fields(self) -> dict[str, Any]:
        """The full receipt field dict for this case (fixture defaults + overrides)."""
        return fixture_promotion_receipt_fields(**self._overrides())

    def refusal(self) -> str | None:
        """The model's refusal message for :meth:`fields`, or ``None`` if it seals."""
        from kgspin_interface.master_promotion import PromotionReceipt

        try:
            PromotionReceipt.seal(**self.fields())
        except ValueError as exc:
            return str(exc)
        return None

    def __repr__(self) -> str:
        return f"PromotionReceiptRefusalCase({self.name!r} -> {self.reason})"


def _unadjusted_row() -> dict[str, Any]:
    return dict(candidate="candidate-0001", fired_documents=39, confirmed_contexts=0, m=3,
                familywise_alpha=0.05, per_candidate_confidence=0.95,
                method="clopper_pearson_one_sided", upper_bound=0.09, threshold=0.10,
                verdict="pass")


#: Promotions every receipt producer refuses: the model refuses each, and the adapter's
#: ``promote`` must refuse each with the same reason.
PROMOTION_RECEIPT_REFUSAL_CASES: tuple[PromotionReceiptRefusalCase, ...] = (
    PromotionReceiptRefusalCase(
        "measurement overlaps discovery", "overlap discovery_doc_ids",
        lambda: dict(discovery_doc_ids=("doc-d01", "doc-m01"))),
    PromotionReceiptRefusalCase(
        "inconclusive floor row on a promoted receipt", "inconclusive",
        lambda: dict(floor=(fixture_floor_row(verdict="inconclusive", upper_bound=0.26),))),
    PromotionReceiptRefusalCase(
        "unadjusted confidence for m > 1", "unadjusted bound",
        lambda: dict(floor=(_unadjusted_row(),))),
    PromotionReceiptRefusalCase(
        "promoted without the recorded approval", "approval is missing",
        lambda: dict(approval=None)),
    PromotionReceiptRefusalCase(
        "holdout overlap check failed", "overlap_check is 'FAIL'",
        lambda: dict(overlap_check="FAIL")),
    PromotionReceiptRefusalCase(
        "in-sample measurement", "sample is 'in_sample'", lambda: dict(sample="in_sample")),
    PromotionReceiptRefusalCase(
        "descriptive (unpowered) measurement", "power is 'descriptive'",
        lambda: dict(power="descriptive")),
    PromotionReceiptRefusalCase(
        "round measured another snapshot", "round_master_version",
        lambda: dict(round_master_version="e" * 64)),
    PromotionReceiptRefusalCase(
        "pointer would not move", "snapshot_id equals current_before",
        lambda: dict(current_before=fixture_master_snapshot().snapshot_id,
                     parent_snapshot="e" * 64)),
    PromotionReceiptRefusalCase(
        "refused without a reason", "refusal_reason",
        lambda: dict(outcome="refused", refusal_reason=None)),
)


class PromotionChainCase:
    """One chain break: a receipt (``receipt_overrides`` of the fixture) and the current
    pointer, for which :func:`~kgspin_interface.master_promotion.check_promotion_chain`
    returns a refusal and the adapter's ``promote`` must refuse."""

    def __init__(self, name: str, receipt_overrides: Any, current: Any) -> None:
        self.name, self._receipt_overrides, self._current = name, receipt_overrides, current

    def receipt(self) -> Any:
        return fixture_promotion_receipt(**self._receipt_overrides())

    def current(self) -> Any:
        return self._current()

    def __repr__(self) -> str:
        return f"PromotionChainCase({self.name!r})"


def _pointer(snapshot_id: str = "e" * 64, domain: str = FIXTURE_DOMAIN) -> Any:
    from kgspin_interface.master_promotion import MasterCurrentPointer

    return MasterCurrentPointer(domain=domain, snapshot_id=snapshot_id, receipt_id="d" * 64)


#: Chain breaks every ``promote`` refuses.
PROMOTION_CHAIN_CASES: tuple[PromotionChainCase, ...] = (
    PromotionChainCase("first-promotion receipt but a pointer exists", lambda: {}, _pointer),
    PromotionChainCase("parent is not the pointer",
                       lambda: dict(parent_snapshot="f" * 64, current_before="e" * 64),
                       _pointer),
    PromotionChainCase("current_before is not the pointer",
                       lambda: dict(parent_snapshot="e" * 64, current_before="f" * 64),
                       _pointer),
    PromotionChainCase("pointer is another domain's",
                       lambda: dict(parent_snapshot="e" * 64, current_before="e" * 64),
                       lambda: _pointer(domain="other-domain")),
    PromotionChainCase("parent set but no pointer",
                       lambda: dict(parent_snapshot="e" * 64), lambda: None),
    PromotionChainCase("current_before set but no pointer",
                       lambda: dict(current_before="e" * 64), lambda: None),
)


def fixture_master_diff(**overrides: Any) -> Any:
    """A sealed :class:`~kgspin_interface.master_diff.MasterDiff` of the S0 -> S1 shape: two
    snapshots that differ only in the stoplist, so every change is ``alias_stoplisted``."""
    from kgspin_interface.master_diff import MasterAliasChange, MasterDiff

    s0 = fixture_master_snapshot()
    s1 = fixture_master_snapshot(stoplist_hash="4" * 64, parent_snapshot=s0.snapshot_id)
    fields: dict[str, Any] = dict(
        domain=FIXTURE_DOMAIN, from_snapshot=s0.snapshot_id, to_snapshot=s1.snapshot_id,
        changes=tuple(MasterAliasChange.seal(change="alias_stoplisted", surface=surface,
                                             alias_kind_after=FIXTURE_ALIAS_KIND)
                      for surface in ("alias-0001", "alias-0002")))
    fields.update(overrides)
    return MasterDiff.seal(**fields)


def fixture_master_diff_impact(*, change_ids: tuple[str, ...] | None = None,
                               **overrides: Any) -> Any:
    """A :class:`~kgspin_interface.master_diff.MasterDiffImpact` of :func:`fixture_master_diff`:
    one document to re-resolve, one pre-0.54 document without a master version, four scanned.
    ``change_ids`` replaces the affected document's change ids."""
    from kgspin_interface.master_diff import AffectedDocument, MasterDiffImpact

    diff = fixture_master_diff()
    document = AffectedDocument(
        doc_id="doc-0001", extracted_with=diff.from_snapshot,
        change_ids=change_ids if change_ids is not None else (diff.changes[0].change_id,),
        action="re_resolve")
    fields: dict[str, Any] = dict(diff_id=diff.diff_id, documents=(document,),
                                  documents_without_master_version=("doc-0003",),
                                  documents_scanned=4)
    fields.update(overrides)
    return MasterDiffImpact(**fields)


#: One 0.54.0 payload per master carrier, dumped by kgspin-interface v0.54.0 (``8627339``)
#: with every master field set (the snapshot also carries a parent and a stoplist hash).
#: Frozen bytes: :func:`round_trip_pre_055_payloads` re-dumps them through this release.
_PRE_055_PAYLOADS: dict[str, str] = {
    'MasterSnapshot': (
        '{"format_version":1,"domain":"example-domain","content_hash":"22222222222222222222222222'
        '22222222222222222222222222222222222222","sources":[{"name":"source-a","kind":"example_ki'
        'nd","export_hash":"1111111111111111111111111111111111111111111111111111111111111111","en'
        'tity_count":3,"program":null},{"name":"source-b","kind":"example_kind","export_hash":"33'
        '33333333333333333333333333333333333333333333333333333333333333","entity_count":3,"progra'
        'm":null}],"edit_log_position":0,"rule_version":"rules-1","parent_snapshot":"555555555555'
        '5555555555555555555555555555555555555555555555555555","stoplist_hash":"44444444444444444'
        '44444444444444444444444444444444444444444444444","snapshot_id":"5d1b95644b4bbce8a2a626f0'
        '086f6131265077f3863ce708560dd61a62b8a5ee"}'
    ),
    'ExtractionProvenance': (
        '{"core_code_hash":"c1","interface_code_hash":"i1","bundle_yaml_hash":"b1","pipeline_yaml'
        '_hash":"p1","installation_yaml_hash":"n1","resolved_models":[],"master_version":"5d1b956'
        '44b4bbce8a2a626f0086f6131265077f3863ce708560dd61a62b8a5ee","pipeline_version_hash":"c1",'
        '"bundle_version_hash":"b1","installation_version_hash":"n1"}'
    ),
    'ExtractDocument': (
        '{"schema_version":1,"doc_id":"doc-0001","provenance_triple":{"code_sha":"ccccccccccccccc'
        'ccccccccccccccccccccccccc","bundle_version":"example-v1.0.0@bbbbbbbbbbbb","pipeline_vers'
        'ion":"example-pipeline"},"text":"Jane Example joined Example Org in 2020. Example Org is'
        ' located in Sample City.","chunk_map":{"chunker_fp":"fixture-chunker-v1","text_digest":"'
        'd03a91ae5c7690fd480652fdd1702a93cca279816f6bdcb3d42bc2f34668b2b0","spans":[[0,41],[41,79'
        ']],"fingerprint":"7277f7179e69bf223e55264599d8efdf3eac0395a960ca820ce2240d3cc7b342"},"en'
        'tities":[{"entity_id":"obj-0001","entity_type":"PERSON","name":"Jane Example","trusted":'
        'true,"master_type":null,"aliases":[],"alias_entries":[],"extraction_method":null,"corrob'
        'oration_status":null,"metadata":null,"source_doc_ids":null,"event_time":null,"document_t'
        'ime":null,"ingestion_time":null,"valid_from":null,"valid_to":null,"superseded_by":null,"'
        'status":null,"transaction_time":null,"assertion_time":null,"provenance_stamp":null,"type'
        'd_metadata":null,"rule_provenance":null,"authority":null,"local_id":null,"binding_state"'
        ':null,"identity_status":null,"mention_count":null,"doc_count":null},{"entity_id":"obj-00'
        '02","entity_type":"ORGANIZATION","name":"Example Org","trusted":true,"master_type":null,'
        '"aliases":[],"alias_entries":[],"extraction_method":null,"corroboration_status":null,"me'
        'tadata":null,"source_doc_ids":null,"event_time":null,"document_time":null,"ingestion_tim'
        'e":null,"valid_from":null,"valid_to":null,"superseded_by":null,"status":null,"transactio'
        'n_time":null,"assertion_time":null,"provenance_stamp":null,"typed_metadata":null,"rule_p'
        'rovenance":null,"authority":null,"local_id":null,"binding_state":null,"identity_status":'
        'null,"mention_count":null,"doc_count":null},{"entity_id":"obj-0003","entity_type":"LOCAT'
        'ION","name":"Sample City","trusted":true,"master_type":null,"aliases":[],"alias_entries"'
        ':[],"extraction_method":null,"corroboration_status":null,"metadata":null,"source_doc_ids'
        '":null,"event_time":null,"document_time":null,"ingestion_time":null,"valid_from":null,"v'
        'alid_to":null,"superseded_by":null,"status":null,"transaction_time":null,"assertion_time'
        '":null,"provenance_stamp":null,"typed_metadata":null,"rule_provenance":null,"authority":'
        'null,"local_id":null,"binding_state":null,"identity_status":null,"mention_count":null,"d'
        'oc_count":null}],"relationships":[{"rel_id":"rel-0001","subject_id":"obj-0001","predicat'
        'e":"member_of","object_id":"obj-0002","provenance":{"source_span":{"char_start":0,"char_'
        'end":40},"source_sentence":"Jane Example joined Example Org in 2020.","source_doc_id":"d'
        'oc-0001","event_time":null,"document_time":null,"ingestion_time":null,"valid_from":null,'
        '"valid_to":null,"superseded_by":null,"status":null,"transaction_time":null,"assertion_ti'
        'me":null,"provenance_stamp":null,"span_status":"located","doc_text_digest":"d03a91ae5c76'
        '90fd480652fdd1702a93cca279816f6bdcb3d42bc2f34668b2b0","subject_span":{"char_start":0,"ch'
        'ar_end":12},"object_span":{"char_start":20,"char_end":31}},"trusted":true,"confidence":0'
        '.81,"event_time":null,"document_time":null,"ingestion_time":null,"valid_from":null,"vali'
        'd_to":null,"superseded_by":null,"status":null,"transaction_time":null,"assertion_time":n'
        'ull,"provenance_stamp":null,"assertion_semantics":null,"typed_metadata":null,"rule_prove'
        'nance":{"event_id":"evt-eeeeeeeeeeeeeeee","mechanism":"example","step":"admit","formatio'
        'n_step":null,"direction_basis":null,"direction_determined":null},"assertions":null},{"re'
        'l_id":"rel-0002","subject_id":"obj-0002","predicate":"located_in","object_id":"obj-0003"'
        ',"provenance":{"source_span":{"char_start":41,"char_end":79},"source_sentence":"Example '
        'Org is located in Sample City.","source_doc_id":"doc-0001","event_time":null,"document_t'
        'ime":null,"ingestion_time":null,"valid_from":null,"valid_to":null,"superseded_by":null,"'
        'status":null,"transaction_time":null,"assertion_time":null,"provenance_stamp":null,"span'
        '_status":"located","doc_text_digest":"d03a91ae5c7690fd480652fdd1702a93cca279816f6bdcb3d4'
        '2bc2f34668b2b0","subject_span":{"char_start":41,"char_end":52},"object_span":{"char_star'
        't":67,"char_end":78}},"trusted":true,"confidence":0.77,"event_time":null,"document_time"'
        ':null,"ingestion_time":null,"valid_from":null,"valid_to":null,"superseded_by":null,"stat'
        'us":null,"transaction_time":null,"assertion_time":null,"provenance_stamp":null,"assertio'
        'n_semantics":null,"typed_metadata":null,"rule_provenance":null,"assertions":null}],"deci'
        'sions":{"evt-eeeeeeeeeeeeeeee":{"decision":{"ledger_event_id":"evt-eeeeeeeeeeeeeeee","me'
        'chanism":"example","step":"admit"},"payload":{"event_id":"evt-eeeeeeeeeeeeeeee","reads":'
        '["example.path"]}}},"bindings":{"obj-0002":{"ledger_event_id":"bind-aaaaaaaaaaaaaaaa","b'
        'inding":{"format_version":1,"state":"bound","master_id":"master-0001","rule":"identity_k'
        'ey","binding_evidence":[],"candidates_on_refusal":[],"coverage_condition":null,"reason":'
        '"fixture","evidence_absent":[],"policy_version":"p1","coverage_version":"c1","snapshot_v'
        'ersion":"s1","provisional":null,"master_version":"5d1b95644b4bbce8a2a626f0086f6131265077'
        'f3863ce708560dd61a62b8a5ee"},"char_start":20,"char_end":31}},"master_version":"5d1b95644'
        'b4bbce8a2a626f0086f6131265077f3863ce708560dd61a62b8a5ee"}'
    ),
    'RunHeader': (
        '{"doc_id":"doc-1","doc_text_digest":"d1","genre":"g","flow_id":"f1","flow_sha":"fs","bun'
        'dle_id":"b","bundle_sha":"bs","core_sha":"cs","tier":"deterministic","model":null,"provi'
        'der":null,"created_at":"2026-10-31T00:00:00Z","cache_key":{"idempotency_key":"k","flow_i'
        'd":"f1","doc_text_digest":"d1","model":null},"master_version":"5d1b95644b4bbce8a2a626f00'
        '86f6131265077f3863ce708560dd61a62b8a5ee"}'
    ),
    'MasterBinding': (
        '{"format_version":1,"state":"bound","master_id":"master-0001","rule":"identity_key","bin'
        'ding_evidence":[],"candidates_on_refusal":[],"coverage_condition":null,"reason":"r","evi'
        'dence_absent":[],"policy_version":"p","coverage_version":"c","snapshot_version":"label",'
        '"provisional":null,"master_version":"5d1b95644b4bbce8a2a626f0086f6131265077f3863ce708560'
        'dd61a62b8a5ee"}'
    ),
    'LinkDecision': (
        '{"ledger_event_id":"e","mechanism":"master_binding","step":"bind_master","resolved_with"'
        ':"5d1b95644b4bbce8a2a626f0086f6131265077f3863ce708560dd61a62b8a5ee"}'
    ),
}


def round_trip_pre_055_payloads() -> list[tuple[str, bool]]:
    """``(carrier, bytes_equal)`` for each frozen 0.54.0 payload validated by this
    release's model and dumped again. Every value is ``True`` while 0.55 stays additive."""
    from kgspin_interface.extraction_record import RunHeader
    from kgspin_interface.ingest import ExtractDocument
    from kgspin_interface.master_binding import MasterBinding
    from kgspin_interface.master_snapshot import MasterSnapshot
    from kgspin_interface.provenance import ExtractionProvenance
    from kgspin_interface.source_links import LinkDecision

    models: dict[str, Any] = {
        "MasterSnapshot": MasterSnapshot, "ExtractionProvenance": ExtractionProvenance,
        "ExtractDocument": ExtractDocument, "RunHeader": RunHeader,
        "MasterBinding": MasterBinding, "LinkDecision": LinkDecision}
    return [(name, models[name].model_validate_json(text).model_dump_json() == text)
            for name, text in _PRE_055_PAYLOADS.items()]


#: 0.56.0: one 0.55.1 ingest request and result, dumped by kgspin-interface v0.55.1
#: (``4fb361a``): the request wraps the frozen 0.54.0 ``ExtractDocument`` above, and the
#: result is the fake's ingest of it. Frozen bytes: :func:`round_trip_pre_056_payloads`.
_PRE_056_PAYLOADS: dict[str, str] = {
    'IngestRequest': (
        '{"document":{"schema_version":1,"doc_id":"doc-0001","provenance_triple":{"code_sha":"ccccc'
        'ccccccccccccccccccccccccccccccccccc","bundle_version":"example-v1.0.0@bbbbbbbbbbbb","pipel'
        'ine_version":"example-pipeline"},"text":"Jane Example joined Example Org in 2020. Example '
        'Org is located in Sample City.","chunk_map":{"chunker_fp":"fixture-chunker-v1","text_diges'
        't":"d03a91ae5c7690fd480652fdd1702a93cca279816f6bdcb3d42bc2f34668b2b0","spans":[[0,41],[41,'
        '79]],"fingerprint":"7277f7179e69bf223e55264599d8efdf3eac0395a960ca820ce2240d3cc7b342"},"en'
        'tities":[{"entity_id":"obj-0001","entity_type":"PERSON","name":"Jane Example","trusted":tr'
        'ue,"master_type":null,"aliases":[],"alias_entries":[],"extraction_method":null,"corroborat'
        'ion_status":null,"metadata":null,"source_doc_ids":null,"event_time":null,"document_time":n'
        'ull,"ingestion_time":null,"valid_from":null,"valid_to":null,"superseded_by":null,"status":'
        'null,"transaction_time":null,"assertion_time":null,"provenance_stamp":null,"typed_metadata'
        '":null,"rule_provenance":null,"authority":null,"local_id":null,"binding_state":null,"ident'
        'ity_status":null,"mention_count":null,"doc_count":null},{"entity_id":"obj-0002","entity_ty'
        'pe":"ORGANIZATION","name":"Example Org","trusted":true,"master_type":null,"aliases":[],"al'
        'ias_entries":[],"extraction_method":null,"corroboration_status":null,"metadata":null,"sour'
        'ce_doc_ids":null,"event_time":null,"document_time":null,"ingestion_time":null,"valid_from"'
        ':null,"valid_to":null,"superseded_by":null,"status":null,"transaction_time":null,"assertio'
        'n_time":null,"provenance_stamp":null,"typed_metadata":null,"rule_provenance":null,"authori'
        'ty":null,"local_id":null,"binding_state":null,"identity_status":null,"mention_count":null,'
        '"doc_count":null},{"entity_id":"obj-0003","entity_type":"LOCATION","name":"Sample City","t'
        'rusted":true,"master_type":null,"aliases":[],"alias_entries":[],"extraction_method":null,"'
        'corroboration_status":null,"metadata":null,"source_doc_ids":null,"event_time":null,"docume'
        'nt_time":null,"ingestion_time":null,"valid_from":null,"valid_to":null,"superseded_by":null'
        ',"status":null,"transaction_time":null,"assertion_time":null,"provenance_stamp":null,"type'
        'd_metadata":null,"rule_provenance":null,"authority":null,"local_id":null,"binding_state":n'
        'ull,"identity_status":null,"mention_count":null,"doc_count":null}],"relationships":[{"rel_'
        'id":"rel-0001","subject_id":"obj-0001","predicate":"member_of","object_id":"obj-0002","pro'
        'venance":{"source_span":{"char_start":0,"char_end":40},"source_sentence":"Jane Example joi'
        'ned Example Org in 2020.","source_doc_id":"doc-0001","event_time":null,"document_time":nul'
        'l,"ingestion_time":null,"valid_from":null,"valid_to":null,"superseded_by":null,"status":nu'
        'll,"transaction_time":null,"assertion_time":null,"provenance_stamp":null,"span_status":"lo'
        'cated","doc_text_digest":"d03a91ae5c7690fd480652fdd1702a93cca279816f6bdcb3d42bc2f34668b2b0'
        '","subject_span":{"char_start":0,"char_end":12},"object_span":{"char_start":20,"char_end":'
        '31}},"trusted":true,"confidence":0.81,"event_time":null,"document_time":null,"ingestion_ti'
        'me":null,"valid_from":null,"valid_to":null,"superseded_by":null,"status":null,"transaction'
        '_time":null,"assertion_time":null,"provenance_stamp":null,"assertion_semantics":null,"type'
        'd_metadata":null,"rule_provenance":{"event_id":"evt-eeeeeeeeeeeeeeee","mechanism":"example'
        '","step":"admit","formation_step":null,"direction_basis":null,"direction_determined":null}'
        ',"assertions":null},{"rel_id":"rel-0002","subject_id":"obj-0002","predicate":"located_in",'
        '"object_id":"obj-0003","provenance":{"source_span":{"char_start":41,"char_end":79},"source'
        '_sentence":"Example Org is located in Sample City.","source_doc_id":"doc-0001","event_time'
        '":null,"document_time":null,"ingestion_time":null,"valid_from":null,"valid_to":null,"super'
        'seded_by":null,"status":null,"transaction_time":null,"assertion_time":null,"provenance_sta'
        'mp":null,"span_status":"located","doc_text_digest":"d03a91ae5c7690fd480652fdd1702a93cca279'
        '816f6bdcb3d42bc2f34668b2b0","subject_span":{"char_start":41,"char_end":52},"object_span":{'
        '"char_start":67,"char_end":78}},"trusted":true,"confidence":0.77,"event_time":null,"docume'
        'nt_time":null,"ingestion_time":null,"valid_from":null,"valid_to":null,"superseded_by":null'
        ',"status":null,"transaction_time":null,"assertion_time":null,"provenance_stamp":null,"asse'
        'rtion_semantics":null,"typed_metadata":null,"rule_provenance":null,"assertions":null}],"de'
        'cisions":{"evt-eeeeeeeeeeeeeeee":{"decision":{"ledger_event_id":"evt-eeeeeeeeeeeeeeee","me'
        'chanism":"example","step":"admit"},"payload":{"event_id":"evt-eeeeeeeeeeeeeeee","reads":["'
        'example.path"]}}},"bindings":{"obj-0002":{"ledger_event_id":"bind-aaaaaaaaaaaaaaaa","bindi'
        'ng":{"format_version":1,"state":"bound","master_id":"master-0001","rule":"identity_key","b'
        'inding_evidence":[],"candidates_on_refusal":[],"coverage_condition":null,"reason":"fixture'
        '","evidence_absent":[],"policy_version":"p1","coverage_version":"c1","snapshot_version":"s'
        '1","provisional":null,"master_version":"5d1b95644b4bbce8a2a626f0086f6131265077f3863ce70856'
        '0dd61a62b8a5ee"},"char_start":20,"char_end":31}},"master_version":"5d1b95644b4bbce8a2a626f'
        '0086f6131265077f3863ce708560dd61a62b8a5ee"},"destination":"fake/fake","scope":{"pipeline":'
        '"example-pipeline","family":"example"}}'
    ),
    'IngestResult': (
        '{"doc_id":"doc-0001","links_written":7,"links_deleted":0,"links_removed":0,"chunks_written'
        '":2,"chunks_deleted":0,"targets_deleted":0,"attempts":1,"chunk_map_basis":"recomputed","ch'
        'unk_map_fingerprint":"7277f7179e69bf223e55264599d8efdf3eac0395a960ca820ce2240d3cc7b342","a'
        'dmit_mention_only":false,"entities_not_admitted":0,"input_ref":null}'
    ),
}


def round_trip_pre_056_payloads() -> list[tuple[str, bool]]:
    """0.56.0: ``(carrier, bytes_equal)`` for every frozen 0.55.x-readable payload (the
    0.54.0 carriers of :func:`round_trip_pre_055_payloads`, plus a 0.55.1 ``IngestRequest`` and
    ``IngestResult``), validated by this release and dumped again. All ``True`` while 0.56
    stays additive (every new field omitted from the dump while unset)."""
    from kgspin_interface.ingest import IngestRequest, IngestResult

    models: dict[str, Any] = {"IngestRequest": IngestRequest, "IngestResult": IngestResult}
    return [*round_trip_pre_055_payloads(),
            *((name, models[name].model_validate_json(text).model_dump_json() == text)
              for name, text in _PRE_056_PAYLOADS.items())]

#: 0.57.0: frozen 0.56.0 payloads, dumped by the ``v0.56.0`` tag's own code (a ``git archive``
#: of the tag): the supersede ``IngestRequest`` and its fake ``IngestResult`` (every 0.56.0 binding
#: field set), and a bound ``Entity`` row.
_PRE_057_PAYLOADS: dict[str, str] = {
    'IngestRequest': (
        '{"document":{"schema_version":1,"doc_id":"doc-0001","provenance_triple":{"code_sha":"ccccc'
        'ccccccccccccccccccccccccccccccccccc","bundle_version":"example-v1.0.0@bbbbbbbbbbbb","pipel'
        'ine_version":"example-pipeline"},"text":"Jane Example joined Example Org in 2020. Example '
        'Org is located in Sample City.","chunk_map":{"chunker_fp":"fixture-chunker-v1","text_diges'
        't":"d03a91ae5c7690fd480652fdd1702a93cca279816f6bdcb3d42bc2f34668b2b0","spans":[[0,41],[41,'
        '79]],"fingerprint":"7277f7179e69bf223e55264599d8efdf3eac0395a960ca820ce2240d3cc7b342"},"en'
        'tities":[{"entity_id":"obj-0001","entity_type":"PERSON","name":"Jane Example","trusted":tr'
        'ue,"master_type":null,"aliases":[],"alias_entries":[],"extraction_method":null,"corroborat'
        'ion_status":null,"metadata":null,"source_doc_ids":null,"event_time":null,"document_time":n'
        'ull,"ingestion_time":null,"valid_from":null,"valid_to":null,"superseded_by":null,"status":'
        'null,"transaction_time":null,"assertion_time":null,"provenance_stamp":null,"typed_metadata'
        '":null,"rule_provenance":null,"authority":null,"local_id":null,"binding_state":null,"ident'
        'ity_status":null,"mention_count":null,"doc_count":null},{"entity_id":"obj-0002","entity_ty'
        'pe":"ORGANIZATION","name":"Example Org","trusted":true,"master_type":null,"aliases":[],"al'
        'ias_entries":[],"extraction_method":null,"corroboration_status":null,"metadata":null,"sour'
        'ce_doc_ids":null,"event_time":null,"document_time":null,"ingestion_time":null,"valid_from"'
        ':null,"valid_to":null,"superseded_by":null,"status":null,"transaction_time":null,"assertio'
        'n_time":null,"provenance_stamp":null,"typed_metadata":null,"rule_provenance":null,"authori'
        'ty":null,"local_id":null,"binding_state":null,"identity_status":null,"mention_count":null,'
        '"doc_count":null},{"entity_id":"obj-0003","entity_type":"LOCATION","name":"Sample City","t'
        'rusted":true,"master_type":null,"aliases":[],"alias_entries":[],"extraction_method":null,"'
        'corroboration_status":null,"metadata":null,"source_doc_ids":null,"event_time":null,"docume'
        'nt_time":null,"ingestion_time":null,"valid_from":null,"valid_to":null,"superseded_by":null'
        ',"status":null,"transaction_time":null,"assertion_time":null,"provenance_stamp":null,"type'
        'd_metadata":null,"rule_provenance":null,"authority":null,"local_id":null,"binding_state":n'
        'ull,"identity_status":null,"mention_count":null,"doc_count":null}],"relationships":[{"rel_'
        'id":"rel-0001","subject_id":"obj-0001","predicate":"member_of","object_id":"obj-0002","pro'
        'venance":{"source_span":{"char_start":0,"char_end":40},"source_sentence":"Jane Example joi'
        'ned Example Org in 2020.","source_doc_id":"doc-0001","event_time":null,"document_time":nul'
        'l,"ingestion_time":null,"valid_from":null,"valid_to":null,"superseded_by":null,"status":nu'
        'll,"transaction_time":null,"assertion_time":null,"provenance_stamp":null,"span_status":"lo'
        'cated","doc_text_digest":"d03a91ae5c7690fd480652fdd1702a93cca279816f6bdcb3d42bc2f34668b2b0'
        '","subject_span":{"char_start":0,"char_end":12},"object_span":{"char_start":20,"char_end":'
        '31}},"trusted":true,"confidence":0.81,"event_time":null,"document_time":null,"ingestion_ti'
        'me":null,"valid_from":null,"valid_to":null,"superseded_by":null,"status":null,"transaction'
        '_time":null,"assertion_time":null,"provenance_stamp":null,"assertion_semantics":null,"type'
        'd_metadata":null,"rule_provenance":{"event_id":"evt-eeeeeeeeeeeeeeee","mechanism":"example'
        '","step":"admit","formation_step":null,"direction_basis":null,"direction_determined":null}'
        ',"assertions":null},{"rel_id":"rel-0002","subject_id":"obj-0002","predicate":"located_in",'
        '"object_id":"obj-0003","provenance":{"source_span":{"char_start":41,"char_end":79},"source'
        '_sentence":"Example Org is located in Sample City.","source_doc_id":"doc-0001","event_time'
        '":null,"document_time":null,"ingestion_time":null,"valid_from":null,"valid_to":null,"super'
        'seded_by":null,"status":null,"transaction_time":null,"assertion_time":null,"provenance_sta'
        'mp":null,"span_status":"located","doc_text_digest":"d03a91ae5c7690fd480652fdd1702a93cca279'
        '816f6bdcb3d42bc2f34668b2b0","subject_span":{"char_start":41,"char_end":52},"object_span":{'
        '"char_start":67,"char_end":78}},"trusted":true,"confidence":0.77,"event_time":null,"docume'
        'nt_time":null,"ingestion_time":null,"valid_from":null,"valid_to":null,"superseded_by":null'
        ',"status":null,"transaction_time":null,"assertion_time":null,"provenance_stamp":null,"asse'
        'rtion_semantics":null,"typed_metadata":null,"rule_provenance":null,"assertions":null}],"de'
        'cisions":{"evt-eeeeeeeeeeeeeeee":{"decision":{"ledger_event_id":"evt-eeeeeeeeeeeeeeee","me'
        'chanism":"example","step":"admit"},"payload":{"event_id":"evt-eeeeeeeeeeeeeeee","reads":["'
        'example.path"]}}},"bindings":{"obj-0002":{"ledger_event_id":"bind-aaaaaaaaaaaaaaaa","bindi'
        'ng":{"format_version":1,"state":"bound","master_id":"master-0001","rule":"identity_key","b'
        'inding_evidence":[],"candidates_on_refusal":[],"coverage_condition":null,"reason":"fixture'
        '","evidence_absent":[],"policy_version":"p1","coverage_version":"c1","snapshot_version":"s'
        '1","provisional":null,"master_version":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'
        'aaaaaaaaaaaaaa"},"char_start":20,"char_end":31}},"master_version":"aaaaaaaaaaaaaaaaaaaaaaa'
        'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},"destination":"fake/fake","scope":{"pipeline":'
        '"example-pipeline","family":"example"},"bind_master_version":"ffffffffffffffffffffffffffff'
        'ffffffffffffffffffffffffffffffffffff"}'
    ),
    'IngestResult': (
        '{"doc_id":"doc-0001","links_written":7,"links_deleted":0,"links_removed":0,"chunks_written'
        '":2,"chunks_deleted":0,"targets_deleted":0,"attempts":1,"chunk_map_basis":"recomputed","ch'
        'unk_map_fingerprint":"7277f7179e69bf223e55264599d8efdf3eac0395a960ca820ce2240d3cc7b342","a'
        'dmit_mention_only":false,"entities_not_admitted":0,"input_ref":null,"binding_basis":"inges'
        't","bound_with":"ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff","bindin'
        'gs_by_state":{"extract_binding":{"bound":1},"linked":{"bound":1}}}'
    ),
    'Entity': (
        '{"entity_id":"obj-0002","entity_type":"ORGANIZATION","name":"Example Org","trusted":true,"'
        'master_type":null,"aliases":[],"alias_entries":[],"extraction_method":null,"corroboration_'
        'status":null,"metadata":null,"source_doc_ids":null,"event_time":null,"document_time":null,'
        '"ingestion_time":null,"valid_from":null,"valid_to":null,"superseded_by":null,"status":null'
        ',"transaction_time":null,"assertion_time":null,"provenance_stamp":null,"typed_metadata":nu'
        'll,"rule_provenance":null,"authority":null,"local_id":null,"binding_state":"bound:identity'
        '_key","identity_status":"mastered","mention_count":null,"doc_count":null}'
    ),
}


def round_trip_pre_057_payloads() -> list[tuple[str, bool]]:
    """0.57.0: ``(carrier, bytes_equal)`` for every frozen 0.56.x-readable payload (those of
    :func:`round_trip_pre_056_payloads`, plus the 0.56.0 ``IngestRequest``, ``IngestResult``
    and bound ``Entity``), validated by this release and dumped again. All ``True`` while 0.57
    stays additive (``binding_service_hash`` and ``binding_master_version`` omitted while
    None)."""
    from kgspin_interface.graph_store import Entity
    from kgspin_interface.ingest import IngestRequest, IngestResult

    models: dict[str, Any] = {"IngestRequest": IngestRequest, "IngestResult": IngestResult,
                              "Entity": Entity}
    return [*round_trip_pre_056_payloads(),
            *((name + "@0.56.0", models[name].model_validate_json(text).model_dump_json() == text)
              for name, text in _PRE_057_PAYLOADS.items())]


def assert_master_contract(expected: Any, *, models: Any = None) -> None:
    """The consumer's one-line drift test.

    ``expected`` is the digest the consumer pinned (or the field-set structure it pinned);
    ``models`` restricts the check to the master-contract models it reads. On drift this
    raises ``AssertionError`` naming each added or removed field per model
    (:func:`~kgspin_interface.master_contract.describe_master_contract_drift`).
    """
    from kgspin_interface.master_contract import describe_master_contract_drift

    lines = describe_master_contract_drift(expected, models=models)
    if lines:
        raise AssertionError("\n".join(lines))


__all__ += [
    "FIXTURE_ALIAS_KIND",
    "FIXTURE_DOMAIN",
    "FIXTURE_RULE_VERSION",
    "PROMOTION_CHAIN_CASES",
    "PROMOTION_RECEIPT_REFUSAL_CASES",
    "PromotionChainCase",
    "PromotionReceiptRefusalCase",
    "assert_master_contract",
    "fixture_floor_row",
    "fixture_master_diff",
    "fixture_master_diff_impact",
    "fixture_master_snapshot",
    "fixture_promotion_approval",
    "fixture_promotion_receipt",
    "fixture_promotion_receipt_fields",
    "round_trip_pre_055_payloads",
    "round_trip_pre_056_payloads",
    "round_trip_pre_057_payloads",
]


# ---------------------------------------------------------------------------
# 0.60.0: master growth at ingest — fixtures, a scripted candidate source, cases
# ---------------------------------------------------------------------------

#: The fixture growing type and its family (generic; for tests).
FIXTURE_GROWTH_TYPE = "ORGANIZATION"
FIXTURE_GROWTH_FAMILY = "ORG"
#: The authority of a master the fixture binder creates (``GROWN_AUTHORITY``).
FIXTURE_GROWN_AUTHORITY = "grown"
#: The second fixture master of :func:`fixture_growth_master_set`.
FIXTURE_MASTER_ID_B = "master-0002"
#: The genre every fixture document has under growth.
FIXTURE_GENRE = "example_genre"
#: The name the scripted candidate source describes itself by.
FIXTURE_SOURCE_NAME = "scripted-source"
#: A maker id the fixtures use.
FIXTURE_MAKER_ID = "maker-0001"


def _growth_steps() -> tuple[str, ...]:
    from kgspin_interface.master_growth import GROWTH_STEPS

    return GROWTH_STEPS


def fixture_growth_artifact() -> dict[str, Any]:
    """A compiled-artifact slice with the type tiers :func:`~kgspin_interface.master_growth.
    type_family_of` reads: :data:`FIXTURE_GROWTH_TYPE` under :data:`FIXTURE_GROWTH_FAMILY`,
    ``LOCATION`` under ``GPE``."""
    return {"ontology": {"children_by_parent": {FIXTURE_GROWTH_FAMILY: [FIXTURE_GROWTH_TYPE],
                                                "GPE": ["LOCATION"]}}}


def fixture_growth_settings_source(**overrides: Any) -> dict[str, Any]:
    """One documented settings record (decimal threshold; invented values): ``grow``, match
    0.85 without the maker test, admission at one document, one genre, maker test off.
    ``overrides`` replace top-level keys."""
    record: dict[str, Any] = {
        "mode": "grow", "match": {"threshold": 0.85, "maker_must_agree": False},
        "admission": {"min_documents": 1, "min_genres": 1, "min_same_maker_documents": 0}}
    record.update(overrides)
    return record


def fixture_growth_settings(**overrides: Any) -> Any:
    """:func:`fixture_growth_settings_source` read into
    :class:`~kgspin_interface.master_growth.MasterGrowthSettings`."""
    from kgspin_interface.master_growth import MasterGrowthSettings

    return MasterGrowthSettings.from_source(fixture_growth_settings_source(**overrides))


def fixture_master_state(position: int = 0, head: str | None = None,
                         snapshot_id: str = FIXTURE_BIND_MASTER_VERSION) -> Any:
    """A :class:`~kgspin_interface.master_growth.MasterStateRef` on the fixture base snapshot."""
    from kgspin_interface.master_growth import MasterStateRef

    return MasterStateRef(snapshot_id=snapshot_id, growth_log_position=position,
                          growth_log_head=head if position else None)


def fixture_growth_candidate_set(**overrides: Any) -> Any:
    """A :class:`~kgspin_interface.master_growth.GrowthCandidateSet` with two candidates, given
    out of candidate order on purpose (the model stores them by score, hits, ``master_id``),
    and the name's holding-list counts (one prior document)."""
    from kgspin_interface.master_growth import (
        GROWN_AUTHORITY,
        GrowthCandidate,
        GrowthCandidateSet,
        HeldEvidence,
        MakerCount,
        grown_master_id,
    )

    def cand(master_id: str, name: str, rank: int, aliases: tuple[str, ...] = (),
             makers: tuple[str, ...] = ()) -> Any:
        return GrowthCandidate(master_id=master_id, canonical_name=name, aliases=aliases,
                               entity_type=FIXTURE_GROWTH_TYPE,
                               type_family=FIXTURE_GROWTH_FAMILY, search_rank=rank,
                               search_score_ppm=4_200_000 // rank, search_hits=3 - rank,
                               makers=makers)

    name = overrides.get("name", "Example Organisation")
    fields: dict[str, Any] = dict(
        doc_id="doc-0001", entity_id="obj-0001", name=name,
        entity_type=FIXTURE_GROWTH_TYPE, type_family=FIXTURE_GROWTH_FAMILY,
        master_before=fixture_master_state(),
        candidates=(cand(FIXTURE_MASTER_ID_B, "Example Group", 2),
                    cand(FIXTURE_MASTER_ID, "Example Org", 1, ("Example Org Ltd", "EO"),
                         (FIXTURE_MAKER_ID,))),
        held=HeldEvidence(
            would_be_id=grown_master_id(GROWN_AUTHORITY, FIXTURE_GROWTH_FAMILY, name),
            documents=1, genres=(FIXTURE_GENRE,),
            maker_documents=(MakerCount(maker_id=FIXTURE_MAKER_ID, documents=1),)))
    fields.update(overrides)
    return GrowthCandidateSet(**fields)


def fixture_growth_decision(step: str = "fuzzy_alias", **overrides: Any) -> Any:
    """A sealed format-2 :class:`~kgspin_interface.master_growth.GrowthDecision` over
    :func:`fixture_growth_candidate_set`, one per case: ``exact_alias``, ``fuzzy_alias``,
    ``admitted``, ``none`` (admission refused, hold not met), ``ambiguous`` (a tie) or
    ``held`` (admission failed, hold passed)."""
    from kgspin_interface.master_binding import ProvisionalKey, provisional_id, raw_name_of
    from kgspin_interface.master_growth import (
        GROWN_AUTHORITY,
        GROWTH_STEP_OPS,
        AdmissionTest,
        CandidateScore,
        GrowthDecision,
        grown_master_id,
        master_growth_settings_hash,
    )

    name = ("Quillmere Example Trust" if step in ("admitted", "held")
            else "Example Organisation")

    def ranked(master_id: str, matched: str, ppm: int, rank: int) -> Any:
        return CandidateScore(master_id=master_id, origin="snapshot", matched_name=matched,
                              token_overlap_ppm=ppm, edit_similarity_ppm=ppm, score_ppm=ppm,
                              used_ppm=ppm, search_rank=rank)

    def test(name: str, required: int, observed: int) -> Any:
        return AdmissionTest(test=name, required=required, observed=observed,
                             passed=observed >= required)

    provisional = provisional_id(FIXTURE_GROWTH_TYPE, ProvisionalKey(
        raw_name=raw_name_of(name), discriminator="doc-0001",
        discriminator_rule="source_document"))
    tests: tuple[Any, ...] = ()
    state, resulting, reason = "bound", FIXTURE_MASTER_ID, step
    top, second = 400_000, 400_000
    if step == "exact_alias":
        top = 1_000_000
    elif step == "fuzzy_alias":
        top = 920_000
    elif step == "admitted":
        top = second = 300_000
        resulting = grown_master_id(GROWN_AUTHORITY, FIXTURE_GROWTH_FAMILY, name)
        tests = (test("min_documents", 1, 1), test("min_genres", 1, 1),
                 test("min_same_maker_documents", 0, 0))
    elif step == "held":
        top = second = 300_000
        state, resulting, reason = "unmastered:no_match", provisional, "admission_held"
        tests = (test("min_documents", 2, 1), test("min_genres", 1, 1),
                 test("min_same_maker_documents", 0, 0), test("min_relationships", 1, 1))
    elif step == "ambiguous":
        top = second = 900_000
        state, resulting, reason = "ambiguous", provisional, "ambiguous_tie"
    else:
        top = second = 300_000
        state, resulting, reason = "unmastered:no_match", provisional, "admission_refused"
        tests = (test("min_documents", 2, 1), test("min_genres", 1, 1),
                 test("min_same_maker_documents", 0, 0), test("min_relationships", 1, 0))
    real_step = step if step in GROWTH_STEP_OPS or step == "exact_alias" else "none"
    fields: dict[str, Any] = dict(
        doc_id="doc-0001", entity_id="obj-0001", seq=1, name=name,
        entity_type=FIXTURE_GROWTH_TYPE, type_family=FIXTURE_GROWTH_FAMILY, genre=FIXTURE_GENRE,
        mode="grow", step=real_step, state=state, op=GROWTH_STEP_OPS.get(real_step),
        candidates=(ranked(FIXTURE_MASTER_ID_B, "Example Group", second, 2),
                    ranked(FIXTURE_MASTER_ID,
                           name if step == "exact_alias" else "Example Org", top, 1)),
        ranking_used="core", tests=tests,
        settings_hash=master_growth_settings_hash(fixture_growth_settings()),
        master_before=fixture_master_state(), resulting_id=resulting, reason=reason)
    fields.update(overrides)
    return GrowthDecision.seal(**fields)


def fixture_growth_output(**overrides: Any) -> Any:
    """A :class:`~kgspin_interface.master_growth.GrowthOutput` with one of each row (lists
    given out of ``seq`` order on purpose): an alias grown onto :data:`FIXTURE_MASTER_ID` with
    its maker observation (seq 1), a new master (seq 2), a held name (seq 3)."""
    from kgspin_interface.master_growth import (
        GROWN_AUTHORITY,
        GrowthOutput,
        GrowthWrite,
        HeldRow,
        MakerObservation,
        grown_master_id,
    )

    created, pending = "Quillmere Example Trust", "Sample Pending Name"
    fields: dict[str, Any] = dict(
        settings_source="artifact", source=FIXTURE_SOURCE_NAME,
        writes=(GrowthWrite(op="master.create",
                            master_id=grown_master_id(GROWN_AUTHORITY, FIXTURE_GROWTH_FAMILY,
                                                      created),
                            name=created, entity_type=FIXTURE_GROWTH_TYPE,
                            type_family=FIXTURE_GROWTH_FAMILY, authority=GROWN_AUTHORITY,
                            makers=(FIXTURE_MAKER_ID,), decision_id="2" * 64, seq=2),
                GrowthWrite(op="alias.grow", master_id=FIXTURE_MASTER_ID,
                            name="Example Organisation", entity_type=FIXTURE_GROWTH_TYPE,
                            type_family=FIXTURE_GROWTH_FAMILY, authority=FIXTURE_MASTER_KIND,
                            makers=(FIXTURE_MAKER_ID,), decision_id="1" * 64, seq=1)),
        held=(HeldRow(would_be_id=grown_master_id(GROWN_AUTHORITY, FIXTURE_GROWTH_FAMILY,
                                                  pending),
                      doc_id="doc-0001", entity_id="obj-0003", name=pending,
                      entity_type=FIXTURE_GROWTH_TYPE, type_family=FIXTURE_GROWTH_FAMILY,
                      genre=FIXTURE_GENRE, decision_id="3" * 64, seq=3),),
        observations=(MakerObservation(master_id=FIXTURE_MASTER_ID, makers=(FIXTURE_MAKER_ID,),
                                       decision_id="1" * 64, seq=1),))
    fields.update(overrides)
    return GrowthOutput(**fields)


def fixture_growth_master_set(*, aliases: Mapping[str, tuple[str, ...]] | None = None) -> Any:
    """The growth fixture's masters: :data:`FIXTURE_MASTER_ID` "Example Org" and
    :data:`FIXTURE_MASTER_ID_B` "Example Group", both :data:`FIXTURE_GROWTH_TYPE`, protected.
    ``aliases`` adds aliases per master id (a frozen reload's sealed snapshot)."""
    from kgspin_interface.graph_store import Entity
    from kgspin_interface.ingest import MasterSet

    names = {FIXTURE_MASTER_ID: "Example Org", FIXTURE_MASTER_ID_B: "Example Group"}
    return MasterSet(kind=FIXTURE_MASTER_KIND, source=fixture_triple(), is_protected=True,
                     entities=tuple(Entity(entity_id=i, entity_type=FIXTURE_GROWTH_TYPE,
                                           name=n, master_type=FIXTURE_MASTER_KIND,
                                           aliases=tuple((aliases or {}).get(i, ())))
                                    for i, n in names.items()))


def fixture_growth_document(doc_id: str, names: tuple[str, ...]) -> Any:
    """A synthetic :class:`~kgspin_interface.ingest.ExtractDocument`: one
    :data:`FIXTURE_GROWTH_TYPE` entity per name (``obj-0001``, …, in order), each
    ``located_in`` one ``LOCATION`` "Sample City" (``obj-0999``)."""
    from kgspin_interface.graph_store import Entity, RelationshipDetail
    from kgspin_interface.ingest import ChunkMap, ExtractDocument, text_digest

    text = " ".join(f"{n} is based in Sample City." for n in names)
    city = Entity(entity_id="obj-0999", entity_type="LOCATION", name="Sample City")
    orgs = tuple(Entity(entity_id=f"obj-{i + 1:04d}", entity_type=FIXTURE_GROWTH_TYPE, name=n)
                 for i, n in enumerate(names))
    rels = tuple(RelationshipDetail(rel_id=f"rel-{i + 1:04d}", subject_id=e.entity_id,
                                    predicate="located_in", object_id=city.entity_id,
                                    provenance=None)
                 for i, e in enumerate(orgs))
    spans = FixtureChunker().plan({doc_id: text})[doc_id]
    return ExtractDocument(doc_id=doc_id, provenance_triple=fixture_triple(), text=text,
                           chunk_map=ChunkMap.of(FIXTURE_CHUNKER_FP, text_digest(text), spans),
                           entities=(*orgs, city), relationships=rels)


# --- a scripted candidate source -------------------------------------------------------------


class SeedMaster:
    """One master a candidate source starts with (a snapshot master)."""

    __slots__ = ("aliases", "canonical_name", "entity_type", "makers", "master_id",
                 "type_family")

    def __init__(self, *, master_id: str, canonical_name: str, entity_type: str,
                 type_family: str, aliases: tuple[str, ...] = (),
                 makers: tuple[str, ...] = ()) -> None:
        self.master_id, self.canonical_name = master_id, canonical_name
        self.entity_type, self.type_family = entity_type, type_family
        self.aliases, self.makers = tuple(aliases), tuple(makers)

    def __repr__(self) -> str:
        return f"SeedMaster({self.master_id!r}, {self.canonical_name!r})"


class CandidateSourceSeed:
    """What :func:`candidate_source_conformance` builds a source from: a name, the base
    snapshot id, the snapshot's masters (in insertion order) and the names the kit will look
    up against it (``queries``; a scripted test source may key canned answers on them)."""

    def __init__(self, name: str, masters: Sequence[SeedMaster], *,
                 queries: Sequence[str] = (),
                 snapshot_id: str = FIXTURE_BIND_MASTER_VERSION) -> None:
        self.name, self.snapshot_id = name, snapshot_id
        self.masters, self.queries = tuple(masters), tuple(queries)

    def reordered(self) -> CandidateSourceSeed:
        """The same seed with its masters inserted in reverse order."""
        return CandidateSourceSeed(self.name, tuple(reversed(self.masters)),
                                   queries=self.queries, snapshot_id=self.snapshot_id)

    def __repr__(self) -> str:
        return f"CandidateSourceSeed({self.name!r}, {len(self.masters)} masters)"


ScriptedHit = str | tuple[str, int | None, int | None, float | str | None]
"""A canned answer row: a master id, or ``(master_id, search_score_ppm, search_hits,
source_score)`` with the raw source score on the source's declared scale."""


class ScriptedCandidateLookup:
    """A level-1 :class:`~kgspin_interface.candidate_source.CandidateLookup` with canned
    answers: **no search and no matching**. ``answers`` maps a query name (as written) to the
    rows a search would hit; a row whose master the source does not hold, or of another
    family, is skipped, and the rest are put in the one candidate order
    (:func:`~kgspin_interface.master_growth.rank_candidates`, which refuses
    ``candidate_overflow``). It supplies no makers. A canned raw source score is carried as
    decimal text (``source_score``) with ``source_score_ppm`` made on ``score_scale``."""

    capability = "lookup"

    def __init__(self, masters: Iterable[SeedMaster], *,
                 answers: Mapping[str, Sequence[ScriptedHit]] | None = None,
                 snapshot_id: str = FIXTURE_BIND_MASTER_VERSION,
                 name: str = FIXTURE_SOURCE_NAME, score_scale: Any = None) -> None:
        self.answers = {k: tuple(v) for k, v in (answers or {}).items()}
        self.snapshot_id, self.name, self.score_scale = snapshot_id, name, score_scale
        self._rows: dict[str, dict[str, Any]] = {
            m.master_id: {"canonical_name": m.canonical_name, "aliases": tuple(m.aliases),
                          "grown_aliases": set(), "entity_type": m.entity_type,
                          "type_family": m.type_family, "origin": "snapshot",
                          "makers": set(m.makers)}
            for m in masters}

    def describe(self) -> Any:
        from kgspin_interface.candidate_source import CandidateSourceInfo

        return CandidateSourceInfo(name=self.name, capability=self.capability, version="1",
                                   score_scale=self.score_scale)

    def _makers(self, row: Mapping[str, Any]) -> tuple[str, ...] | None:
        return None

    def lookup(self, name: str, entity_type: str, type_family: str, *,
               doc_id: str) -> tuple[Any, ...]:
        from kgspin_interface.master_growth import (
            GrowthCandidate,
            decimal_text,
            rank_candidates,
            source_score_ppm,
        )

        found = []
        for hit in self.answers.get(name, ()):
            master_id, score, hits, source = (hit, None, None, None) if isinstance(hit, str) \
                else hit
            row = self._rows.get(master_id)
            if row is None or row["type_family"] != type_family:
                continue
            found.append(GrowthCandidate(
                master_id=master_id, canonical_name=row["canonical_name"],
                aliases=row["aliases"], grown_aliases=tuple(sorted(row["grown_aliases"])),
                entity_type=row["entity_type"], type_family=row["type_family"],
                origin=row["origin"], search_rank=1, search_score_ppm=score, search_hits=hits,
                makers=self._makers(row),
                source_score=None if source is None else decimal_text(source),
                source_score_ppm=None if source is None
                else source_score_ppm(source, self.score_scale)))
        return rank_candidates(found)


class ScriptedCandidateStore(ScriptedCandidateLookup):
    """A level-2 :class:`~kgspin_interface.candidate_source.CandidateStore` over
    :class:`ScriptedCandidateLookup`: it keeps a growth log (hash-chained; a line's hash is
    ``sha256_hex`` of ``{op, position, prev_head, payload}``, the fake's own definition), the
    masters and aliases growth wrote, the held rows and the maker index; it supplies makers.
    ``apply`` refuses (``growth_refused``) a ``master.create`` of a master it holds (an
    identical re-create, as on a resumed load, included), an alias or observation for a master
    it does not hold, and an alias whose ``type_family`` is not its master's, and changes
    nothing then. Not a production store: no persistence, no concurrency."""

    capability = "lookup_and_store"

    def __init__(self, masters: Iterable[SeedMaster], **kwargs: Any) -> None:
        super().__init__(masters, **kwargs)
        self.log: list[dict[str, Any]] = []
        self.held_rows: list[Any] = []

    def _makers(self, row: Mapping[str, Any]) -> tuple[str, ...] | None:
        return tuple(sorted(row["makers"]))

    def state(self) -> Any:
        return fixture_master_state(len(self.log), self.log[-1]["line_sha256"] if self.log
                                    else None, snapshot_id=self.snapshot_id)

    def held(self, would_be_id: str, *, doc_id: str) -> Any:
        from kgspin_interface.master_growth import HeldEvidence, MakerCount

        rows = [h for h in self.held_rows if h.would_be_id == would_be_id and h.doc_id != doc_id]
        if not rows:
            return None
        makers = sorted({m for h in rows for m in h.makers})
        return HeldEvidence(
            would_be_id=would_be_id, documents=len({h.doc_id for h in rows}),
            genres=tuple(sorted({h.genre for h in rows})),
            maker_documents=tuple(MakerCount(maker_id=m, documents=len(
                {h.doc_id for h in rows if m in h.makers})) for m in makers))

    def apply(self, output: Any) -> None:
        import copy

        from kgspin_interface.hashing import sha256_hex
        from kgspin_interface.master_growth import (
            ALIAS_GROW_OP,
            HELD_OP,
            MASTER_CREATE_OP,
            GrowthRefused,
        )

        rows, log, held = copy.deepcopy(self._rows), list(self.log), list(self.held_rows)
        for op, item in output.log_ops():
            if op == MASTER_CREATE_OP:
                if item.master_id in rows:
                    raise GrowthRefused("growth_refused", f"master.create of "
                                        f"{item.master_id!r}, which the source already holds")
                rows[item.master_id] = {
                    "canonical_name": item.name, "aliases": (), "grown_aliases": set(),
                    "entity_type": item.entity_type, "type_family": item.type_family,
                    "origin": "grown", "makers": set(item.makers)}
            elif op == HELD_OP:
                held.append(item)
            else:
                row = rows.get(item.master_id)
                if row is None:
                    raise GrowthRefused("growth_refused", f"{op} for {item.master_id!r}, which "
                                        "the source does not hold")
                if op == ALIAS_GROW_OP and item.type_family != row["type_family"]:
                    raise GrowthRefused("growth_refused", f"alias.grow of family "
                                        f"{item.type_family!r} onto {item.master_id!r}, of family "
                                        f"{row['type_family']!r}")
                if op == ALIAS_GROW_OP and item.name not in {row["canonical_name"],
                                                             *row["aliases"]}:
                    row["grown_aliases"].add(item.name)
                row["makers"] |= set(item.makers)
            line = {"op": op, "position": len(log) + 1,
                    "prev_head": log[-1]["line_sha256"] if log else None,
                    "payload": item.model_dump(mode="json")}
            log.append({**line, "line_sha256": sha256_hex(line)})
        self._rows, self.log, self.held_rows = rows, log, held


class _FixtureGrowthCall:
    """What :class:`InMemoryIngest` hands the fixture binder per document under a
    growth-capable binder: the candidate source, whether growth is ``on``, the document's genre,
    and (set by the binder under growth ``on``) the output block the store then applies."""

    def __init__(self, source: ScriptedCandidateStore, *, growing: bool,
                 genre: str = FIXTURE_GENRE) -> None:
        self.source, self.growing, self.genre = source, growing, genre
        self.output: Any = None


class GrowthCase:
    """0.60.0: one shared growth case. ``documents`` are ``(doc_id, names)`` pairs (built with
    :func:`fixture_growth_document`) ingested in sorted ``doc_id`` order against
    :data:`FIXTURE_BIND_MASTER_VERSION` with ``master_growth``; ``script`` is the
    :class:`FixtureBinder` growth script (an implementation maps it onto its own settings);
    ``answers`` are the candidate source's canned answers (name -> master ids); ``expect`` maps
    ``(doc_id, name)`` to ``(step, state)`` (step ``None`` = no growth decision). Build the
    store with :meth:`store`, then ``results = case.run(store, destination)`` and
    ``case.check(store, results)`` returns the problems (empty = conforms)."""

    def __init__(self, name: str, *, documents: tuple[tuple[str, tuple[str, ...]], ...],
                 script: Mapping[str, str], expect: Mapping[tuple[str, str], tuple[Any, str]],
                 answers: Mapping[str, Sequence[ScriptedHit]] | None = None,
                 master_growth: str = "on", settings: Any = None,
                 snapshot_aliases: Mapping[str, tuple[str, ...]] | None = None) -> None:
        self.name, self.documents, self.master_growth = name, documents, master_growth
        self.script, self.expect = dict(script), dict(expect)
        self.answers = {k: tuple(v) for k, v in (answers or {}).items()}
        self.settings = settings
        self.snapshot_aliases = dict(snapshot_aliases or {})

    def __repr__(self) -> str:
        return f"GrowthCase({self.name!r})"

    def binder(self, **kwargs: Any) -> FixtureBinder:
        settings = self.settings if self.settings is not None else fixture_growth_settings()
        return FixtureBinder({}, growth_settings={FIXTURE_GROWTH_TYPE: settings},
                             growth=self.script, **kwargs)

    def master_set(self) -> Any:
        return fixture_growth_master_set(aliases=self.snapshot_aliases)

    def store(self, destination: str = "fake/fake", **kwargs: Any) -> InMemoryIngest:
        """A ready :class:`InMemoryIngest` with this case's binder, answers and masters."""
        store = InMemoryIngest(destination, chunker=FixtureChunker(),
                               binder=self.binder(**kwargs), growth_answers=self.answers)
        store.ingest_master(self.master_set(), destination)
        return store

    def requests(self, destination: str) -> list[Any]:
        """The ingest requests, in load order (sorted ``doc_id``)."""
        from kgspin_interface.ingest import IngestRequest

        out = []
        for doc_id, names in sorted(self.documents):
            request = fixture_ingest_request(destination, fixture_growth_document(doc_id, names),
                                             bind_master_version=FIXTURE_BIND_MASTER_VERSION)
            out.append(IngestRequest.model_validate(
                {**request.model_dump(), "master_growth": self.master_growth}))
        return out

    def run(self, store: Any, destination: str) -> list[Any]:
        return [store.ingest_extract(request) for request in self.requests(destination)]

    def check(self, store: Any, results: list[Any]) -> list[str]:
        problems: list[str] = []
        for result in results:
            records = store.bindings_of_record.get(result.doc_id, {})
            doc = store.sidecar[result.doc_id]
            names = {e.entity_id: e.name for e in doc.entities}
            seen = set()
            for eid, record in sorted(records.items()):
                want = self.expect.get((result.doc_id, names[eid]))
                if want is None:
                    continue
                seen.add(names[eid])
                step, state = want
                got = record.growth_decision.step if record.growth_decision else None
                if (got, record.binding.state) != (step, state):
                    problems.append(f"{result.doc_id}/{names[eid]}: got ({got}, "
                                    f"{record.binding.state}), want ({step}, {state})")
            for doc_id, name in self.expect:
                if doc_id == result.doc_id and name not in seen:
                    problems.append(f"{doc_id}/{name}: no binding of record")
            if self.master_growth == "on" and result.master_after is None:
                problems.append(f"{result.doc_id}: growth on but no master_after")
            if self.master_growth != "on" and result.growth_by_step is not None:
                problems.append(f"{result.doc_id}: growth off but growth_by_step is set")
        return problems


_ORG, _ORG2, _NEW = "Example Organisation", "Example Holdings", "Quillmere Example Trust"
_HELD = "Sample Pending Name"


def _grown_fixture_id(name: str) -> str:
    from kgspin_interface.master_growth import GROWN_AUTHORITY, grown_master_id

    return grown_master_id(GROWN_AUTHORITY, FIXTURE_GROWTH_FAMILY, name)


#: 0.60.0: the shared growth cases (alias grown then exact on its next arrival, entity created,
#: ambiguous, unmastered, held, frozen reload binding the sealed alias without growth).
GROWTH_CASES: tuple[GrowthCase, ...] = (
    GrowthCase("alias grown, then exact on the next arrival",
               documents=(("doc-0001", (_ORG,)), ("doc-0002", (_ORG,))),
               script={_ORG: "fuzzy_alias"},
               answers={_ORG: (FIXTURE_MASTER_ID, FIXTURE_MASTER_ID_B)},
               expect={("doc-0001", _ORG): ("fuzzy_alias", "bound"),
                       ("doc-0002", _ORG): ("exact_alias", "bound")}),
    GrowthCase("entity created; its canonical name is the first inserted",
               documents=(("doc-0001", (_NEW,)), ("doc-0002", (_NEW,))),
               script={_NEW: "admitted"}, answers={_NEW: (_grown_fixture_id(_NEW),)},
               expect={("doc-0001", _NEW): ("admitted", "bound"),
                       ("doc-0002", _NEW): ("exact_alias", "bound")}),
    GrowthCase("tied candidates are ambiguous",
               documents=(("doc-0001", (_ORG2,)),), script={_ORG2: "ambiguous"},
               answers={_ORG2: (FIXTURE_MASTER_ID, FIXTURE_MASTER_ID_B)},
               expect={("doc-0001", _ORG2): ("none", "ambiguous")}),
    GrowthCase("no candidate, not admitted: unmastered",
               documents=(("doc-0001", ("Zzz Unrelated",)),), script={},
               expect={("doc-0001", "Zzz Unrelated"): ("none", "unmastered:no_match")}),
    GrowthCase("not admitted, held for a later document",
               documents=(("doc-0001", (_HELD,)),), script={_HELD: "held"},
               expect={("doc-0001", _HELD): ("none", "unmastered:no_match")}),
    GrowthCase("frozen reload: growth off binds the sealed alias at step 1",
               documents=(("doc-0001", (_ORG,)),), script={_ORG: "fuzzy_alias"},
               answers={_ORG: (FIXTURE_MASTER_ID,)},
               expect={("doc-0001", _ORG): (None, "bound")}, master_growth="off",
               snapshot_aliases={FIXTURE_MASTER_ID: (_ORG,)}),
)


# --- the candidate source conformance kit ----------------------------------------------------

#: The kit's synthetic type, family, another family, document ids and genres.
KIT_TYPE = "EXAMPLE_TYPE"
KIT_FAMILY = "EXAMPLE_FAMILY"
KIT_OTHER_FAMILY = "OTHER_FAMILY"
KIT_DOCS = ("doc-kit-0001", "doc-kit-0002", "doc-kit-0003")
KIT_GENRES = ("genre_one", "genre_two")
#: The names the kit looks up.
KIT_QUERY = "Sample Widget"
KIT_NEW_NAME = "Sample Novelty"
KIT_ALIAS_NAME = "Sample Widget Mark Two"
KIT_HELD_NAME = "Sample Pending"
KIT_REFUSED_NAME = "Sample Refused Name"
#: The tie group fills the ``order`` seed's family up to the ceiling beside the one exact-name
#: master, so any cut below the ceiling splits the tie or drops the exact master.
KIT_TIE_IDS = tuple(f"tie-{i:03d}" for i in range(1, _CEILING))
#: Near-name decoys in the ``exact`` seed: with the two exact masters they make exactly the
#: ceiling, so any cut below it drops an exact master.
KIT_DECOYS = _CEILING - 2


def _kit_master(master_id: str, name: str, *, family: str = KIT_FAMILY,
                aliases: tuple[str, ...] = (), makers: tuple[str, ...] = ()) -> SeedMaster:
    return SeedMaster(master_id=master_id, canonical_name=name, entity_type=KIT_TYPE,
                      type_family=family, aliases=aliases, makers=makers)


def kit_grown_id(name: str) -> str:
    """The grown id of ``name`` in the kit's family."""
    from kgspin_interface.master_growth import GROWN_AUTHORITY, grown_master_id

    return grown_master_id(GROWN_AUTHORITY, KIT_FAMILY, name)


def candidate_source_seeds() -> dict[str, CandidateSourceSeed]:
    """The kit's seeds, by name (synthetic names only):

    - ``order``: an exact-name master, an exact name in another family, and a tie group of
      masters with one identical name that fills the family to the ceiling (any cut below the
      ceiling splits the tie or drops the exact master);
    - ``exact``: near-name decoys (``KIT_DECOYS``), then two masters a cut by score would
      drop, together exactly the ceiling: one equal to the query by canonical name, one by
      alias (under ``raw_name_of``). A grown master's name always equals the name its id was
      made from, so fetching by name also fetches the query's grown id;
    - ``overflow``: one more master named as the query than the ceiling allows;
    - ``store``: two masters with makers, for the level-2 checks."""
    from kgspin_interface.master_growth import GROWTH_CANDIDATE_CEILING

    order = CandidateSourceSeed("order", (
        _kit_master("m-a", KIT_QUERY),
        _kit_master("x-a", KIT_QUERY, family=KIT_OTHER_FAMILY),
        *(_kit_master(i, f"{KIT_QUERY} Model") for i in KIT_TIE_IDS)), queries=(KIT_QUERY,))
    exact = CandidateSourceSeed("exact", (
        *(_kit_master(f"d-{i:03d}", f"{KIT_QUERY} {KIT_QUERY} Edition {i}")
          for i in range(1, KIT_DECOYS + 1)),
        _kit_master("zz-exact", KIT_QUERY),
        _kit_master("zz-alias", "Different Label", aliases=("SAMPLE  widget",))),
        queries=(KIT_QUERY,))
    overflow = CandidateSourceSeed("overflow", tuple(
        _kit_master(f"o-{i:04d}", KIT_QUERY) for i in range(1, GROWTH_CANDIDATE_CEILING + 2)),
        queries=(KIT_QUERY,))
    store = CandidateSourceSeed("store", (
        _kit_master("s-a", KIT_QUERY, makers=("maker-1",)),
        _kit_master("s-b", "Sample Gadget", makers=("maker-2",))),
        queries=(KIT_QUERY, KIT_NEW_NAME, KIT_ALIAS_NAME, KIT_HELD_NAME, KIT_REFUSED_NAME))
    return {s.name: s for s in (order, exact, overflow, store)}


class SourceCheck:
    """One named conformance check; calling it raises ``AssertionError`` on a failure."""

    def __init__(self, name: str, run: Callable[[], None]) -> None:
        self.name, self._run = name, run

    def __call__(self) -> None:
        self._run()

    def __repr__(self) -> str:
        return f"SourceCheck({self.name!r})"


def _kit_lookup(source: Any, name: str, family: str = KIT_FAMILY,
                doc_id: str = KIT_DOCS[0]) -> tuple[Any, ...]:
    return tuple(source.lookup(name, KIT_TYPE, family, doc_id=doc_id))


def _kit_bytes(result: Sequence[Any]) -> list[Any]:
    return [c.model_dump(mode="json") for c in result]


def _kit_ids(result: Sequence[Any]) -> list[str]:
    return [c.master_id for c in result]


def _kit_block(*, writes: Sequence[Any] = (), held: Sequence[Any] = (),
               observations: Sequence[Any] = ()) -> Any:
    from kgspin_interface.master_growth import GrowthOutput

    return GrowthOutput(settings_source="artifact", writes=tuple(writes), held=tuple(held),
                        observations=tuple(observations))


def _kit_create(name: str, seq: int, makers: tuple[str, ...] = ()) -> Any:
    from kgspin_interface.master_growth import GROWN_AUTHORITY, GrowthWrite

    return GrowthWrite(op="master.create", master_id=kit_grown_id(name), name=name,
                       entity_type=KIT_TYPE, type_family=KIT_FAMILY, authority=GROWN_AUTHORITY,
                       makers=makers, decision_id=f"{seq:064x}", seq=seq)


def _kit_alias(master_id: str, name: str, seq: int) -> Any:
    from kgspin_interface.master_growth import GrowthWrite

    return GrowthWrite(op="alias.grow", master_id=master_id, name=name, entity_type=KIT_TYPE,
                       type_family=KIT_FAMILY, authority="example-authority",
                       decision_id=f"{seq:064x}", seq=seq)


def _kit_held(doc_id: str, genre: str, makers: tuple[str, ...], seq: int = 1) -> Any:
    from kgspin_interface.master_growth import HeldRow

    return HeldRow(would_be_id=kit_grown_id(KIT_HELD_NAME), doc_id=doc_id,
                   entity_id="obj-kit-0001", name=KIT_HELD_NAME, entity_type=KIT_TYPE,
                   type_family=KIT_FAMILY, genre=genre, makers=makers,
                   decision_id=f"{seq:064x}", seq=seq)


def _kit_check_lookup_rules(result: Sequence[Any], seed: CandidateSourceSeed,
                            scale: Any = None) -> None:
    from pydantic import ValidationError

    try:
        _kit_lookup_rules(result, seed, scale)
    except ValidationError as exc:
        raise AssertionError(f"{seed.name}: the result does not validate: {exc}") from exc


def _kit_lookup_rules(result: Sequence[Any], seed: CandidateSourceSeed, scale: Any) -> None:
    from kgspin_interface.master_growth import (
        GROWTH_CANDIDATE_CEILING,
        GrowthCandidate,
        GrowthCandidateSet,
        candidate_order_key,
    )

    assert len(result) <= GROWTH_CANDIDATE_CEILING, \
        f"{seed.name}: {len(result)} candidates, above the ceiling (refuse, never return)"
    for c in result:
        assert isinstance(c, GrowthCandidate), f"{seed.name}: {c!r} is not a GrowthCandidate"
        assert GrowthCandidate.model_validate(c.model_dump()) == c, \
            f"{seed.name}: {c.master_id} does not re-validate (built around the validators?)"
        assert c.type_family == KIT_FAMILY, f"{seed.name}: {c.master_id} is of another family"
    assert len(set(_kit_ids(result))) == len(result), f"{seed.name}: a master appears twice"
    assert list(result) == sorted(result, key=candidate_order_key), \
        f"{seed.name}: not in the candidate order (score desc, hits desc, master_id)"
    assert [c.search_rank for c in result] == list(range(1, len(result) + 1)), \
        f"{seed.name}: search_rank does not run 1..n in order"
    GrowthCandidateSet(doc_id=KIT_DOCS[0], entity_id="obj-kit-0001", name=KIT_QUERY,
                       entity_type=KIT_TYPE, type_family=KIT_FAMILY,
                       master_before=fixture_master_state(snapshot_id=seed.snapshot_id),
                       candidates=tuple(result), score_scale=scale)


def candidate_source_conformance(
        make_source: Callable[[CandidateSourceSeed], Any]) -> list[SourceCheck]:
    """The named checks a candidate source must pass, for the implementer's own test suite::

        @pytest.mark.parametrize("check", candidate_source_conformance(make), ids=repr)
        def test_source_conforms(check):
            check()

    ``make_source(seed)`` builds a fresh source holding ``seed.masters`` as its base snapshot
    (``seed.snapshot_id``); it is called again for every check. Level-1 checks run on every
    source; the level-2 checks are added when ``describe().capability`` is
    ``lookup_and_store``. Every name is synthetic; nothing here searches or decides."""
    from kgspin_interface.candidate_source import (
        CandidateSourceInfo,
        CandidateStore,
    )
    from kgspin_interface.master_growth import GrowthRefused, MakerObservation, MasterStateRef

    seeds = candidate_source_seeds()

    def describe() -> None:
        source = make_source(seeds["store"])
        info = source.describe()
        assert isinstance(info, CandidateSourceInfo), "describe() returns CandidateSourceInfo"
        is_store = isinstance(source, CandidateStore)
        assert is_store == (info.capability == "lookup_and_store"), (
            f"capability {info.capability!r} does not match the methods "
            f"(state/held/apply {'present' if is_store else 'absent'})")

    def shapes_and_order() -> None:
        for name in ("order", "exact"):
            seed = seeds[name]
            source = make_source(seed)
            _kit_check_lookup_rules(_kit_lookup(source, KIT_QUERY), seed,
                                    source.describe().score_scale)

    def ties_kept() -> None:
        ids = set(_kit_ids(_kit_lookup(make_source(seeds["order"]), KIT_QUERY)))
        kept = sorted(ids & set(KIT_TIE_IDS))
        assert kept in ([], list(KIT_TIE_IDS)), \
            f"five masters with one name tie for any source; got {kept} of them (a tie is " \
            "kept whole at the cut, never split)"

    def exact_fetch() -> None:
        ids = _kit_ids(_kit_lookup(make_source(seeds["exact"]), KIT_QUERY))
        for want in ("zz-exact", "zz-alias"):
            assert want in ids, f"{want} equals the query under raw_name_of and must be " \
                "fetched past any cut"
        order_ids = _kit_ids(_kit_lookup(make_source(seeds["order"]), KIT_QUERY))
        assert "m-a" in order_ids, "the exact-name master m-a is missing"
        assert "x-a" not in order_ids, "x-a is of another family"

    def overflow() -> None:
        source = make_source(seeds["overflow"])
        try:
            result = _kit_lookup(source, KIT_QUERY)
        except GrowthRefused as exc:
            assert exc.reason == "candidate_overflow", f"refused {exc.reason}, not " \
                "candidate_overflow"
            return
        raise AssertionError(f"more exact masters than the ceiling: refuse candidate_overflow, "
                             f"never cut (returned {len(result)})")

    def score_scale() -> None:
        from kgspin_interface.master_growth import source_score_ppm

        for name in ("order", "exact"):
            source = make_source(seeds[name])
            scale = source.describe().score_scale
            for c in _kit_lookup(source, KIT_QUERY):
                if c.source_score is None and c.source_score_ppm is None:
                    continue
                assert scale is not None, \
                    f"no score scale declared, yet {c.master_id} carries a source score"
                assert c.source_score is not None and c.source_score_ppm is not None, \
                    f"{c.master_id}: the raw source_score and source_score_ppm come together"
                try:
                    want = source_score_ppm(c.source_score, scale)
                except GrowthRefused as exc:
                    raise AssertionError(f"{c.master_id}: raw score {c.source_score} is not on "
                                         f"the declared scale ({exc})") from exc
                assert c.source_score_ppm == want, (
                    f"{c.master_id}: source_score_ppm {c.source_score_ppm} is not the raw score "
                    f"{c.source_score} normalised on the declared scale ({want})")

    def deterministic() -> None:
        for name in ("order", "exact"):
            seed = seeds[name]
            one, two = make_source(seed), make_source(seed.reordered())
            first = _kit_bytes(_kit_lookup(one, KIT_QUERY))
            assert first == _kit_bytes(_kit_lookup(one, KIT_QUERY)), \
                f"{name}: two lookups give different bytes"
            assert first == _kit_bytes(_kit_lookup(two, KIT_QUERY)), \
                f"{name}: insertion order changes the result"

    checks = [SourceCheck(n, f) for n, f in (
        ("describe", describe), ("shapes_and_order", shapes_and_order),
        ("ties_kept", ties_kept), ("exact_fetch", exact_fetch), ("overflow", overflow),
        ("score_scale", score_scale), ("deterministic", deterministic))]
    if make_source(seeds["store"]).describe().capability != "lookup_and_store":
        return checks

    def fresh() -> Any:
        return make_source(seeds["store"])

    def visible_block() -> Any:
        return _kit_block(writes=(_kit_create(KIT_NEW_NAME, 1, ("maker-1",)),
                                  _kit_alias("s-a", KIT_ALIAS_NAME, 2)),
                          observations=(MakerObservation(master_id="s-a", makers=("maker-3",),
                                                         decision_id=f"{2:064x}", seq=2),))

    def state() -> None:
        source = fresh()
        before = source.state()
        assert isinstance(before, MasterStateRef), "state() returns a MasterStateRef"
        assert before.snapshot_id == seeds["store"].snapshot_id, "state() names another snapshot"
        _kit_lookup(source, KIT_QUERY)
        assert source.state() == before, "a lookup moved the master state"

    def apply_visible() -> None:
        source = fresh()
        before = source.state()
        source.apply(visible_block())
        after = source.state()
        assert after.snapshot_id == before.snapshot_id, "apply moved the base snapshot"
        assert after.growth_log_position == before.growth_log_position + 3, \
            "every write, held row and observation is one log op"
        created = [c for c in _kit_lookup(source, KIT_NEW_NAME)
                   if c.master_id == kit_grown_id(KIT_NEW_NAME)]
        assert created and created[0].origin == "grown", \
            "a created master is fetched by its exact name, with origin 'grown'"
        assert created[0].canonical_name == KIT_NEW_NAME
        grown = [c for c in _kit_lookup(source, KIT_ALIAS_NAME) if c.master_id == "s-a"]
        assert grown and KIT_ALIAS_NAME in grown[0].grown_aliases, \
            "a grown alias is fetched by its exact name and listed in grown_aliases"
        if grown[0].makers is not None:
            assert {"maker-1", "maker-3"} <= set(grown[0].makers), \
                "an observation adds its makers to the master's maker index"

    def held_prior_only() -> None:
        source, wb = fresh(), kit_grown_id(KIT_HELD_NAME)
        a, b, c = KIT_DOCS
        source.apply(_kit_block(held=(_kit_held(a, KIT_GENRES[0], ("maker-1",)),)))
        mine = source.held(wb, doc_id=a)
        assert mine is None or mine.documents == 0, "a document never counts itself"
        seen = source.held(wb, doc_id=b)
        assert seen is not None and (seen.documents, seen.genres) == (1, (KIT_GENRES[0],)), \
            f"one prior document in {KIT_GENRES[0]}, got {seen}"
        assert [(m.maker_id, m.documents) for m in seen.maker_documents] == [("maker-1", 1)]
        source.apply(_kit_block(held=(_kit_held(b, KIT_GENRES[1], ("maker-1",)),)))
        both = source.held(wb, doc_id=c)
        assert both is not None and (both.documents, both.genres) == (2, KIT_GENRES), \
            f"two prior documents, two genres, got {both}"
        assert [(m.maker_id, m.documents) for m in both.maker_documents] == [("maker-1", 2)]
        again = source.held(wb, doc_id=b)
        assert again is not None and again.documents == 1, \
            "counts for a document leave that document's own rows out"

    def apply_all_or_nothing() -> None:
        source = fresh()
        source.apply(_kit_block(writes=(_kit_create(KIT_NEW_NAME, 1),)))
        before = source.state()
        wb = kit_grown_id(KIT_HELD_NAME)
        foreign = _kit_alias("s-a", KIT_REFUSED_NAME, 3).model_copy(
            update={"type_family": KIT_OTHER_FAMILY})
        for bad in (
            _kit_block(writes=(_kit_create(KIT_REFUSED_NAME, 1), _kit_create(KIT_NEW_NAME, 2))),
            _kit_block(writes=(_kit_create(KIT_REFUSED_NAME, 1),
                               _kit_alias("no-such-master", KIT_REFUSED_NAME, 2))),
            _kit_block(writes=(_kit_alias("s-a", KIT_ALIAS_NAME, 1), _kit_create(KIT_NEW_NAME, 4)),
                       held=(_kit_held(KIT_DOCS[1], KIT_GENRES[0], ("maker-1",), seq=2),),
                       observations=(MakerObservation(master_id="s-a", makers=("maker-3",),
                                                      decision_id=f"{3:064x}", seq=3),)),
            _kit_block(writes=(foreign,),
                       held=(_kit_held(KIT_DOCS[1], KIT_GENRES[0], ("maker-1",), seq=1),)),
        ):
            try:
                source.apply(bad)
            except GrowthRefused as exc:
                assert exc.reason == "growth_refused", f"refused {exc.reason}"
            else:
                raise AssertionError("a write that contradicts the source is refused "
                                     "(growth_refused)")
            assert source.state() == before, "a refused block changed the master state"
            assert kit_grown_id(KIT_REFUSED_NAME) not in _kit_ids(
                _kit_lookup(source, KIT_REFUSED_NAME)), "a refused block left a write behind"
            assert source.held(wb, doc_id=KIT_DOCS[2]) is None, \
                "a refused block left a held row behind"
            alias = [c for c in _kit_lookup(source, KIT_ALIAS_NAME) if c.master_id == "s-a"]
            assert not alias or KIT_ALIAS_NAME not in alias[0].grown_aliases, \
                "a refused block left an alias behind"
            if alias and alias[0].makers is not None:
                assert "maker-3" not in alias[0].makers, \
                    "a refused block left an observation behind"

    def twice_run() -> None:
        runs = []
        for _ in range(2):
            source = fresh()
            source.apply(visible_block())
            source.apply(_kit_block(held=(_kit_held(KIT_DOCS[0], KIT_GENRES[0], ()),)))
            held = source.held(kit_grown_id(KIT_HELD_NAME), doc_id=KIT_DOCS[1])
            runs.append((source.state().model_dump(),
                         [_kit_bytes(_kit_lookup(source, q)) for q in seeds["store"].queries],
                         held.model_dump() if held is not None else None))
        assert runs[0] == runs[1], "the same seed and blocks give a different state or result"

    return checks + [SourceCheck(n, f) for n, f in (
        ("state", state), ("apply_visible", apply_visible),
        ("held_prior_only", held_prior_only), ("apply_all_or_nothing", apply_all_or_nothing),
        ("twice_run", twice_run))]


#: 0.58.0: frozen 0.57.1 payloads, dumped by the 0.57.1 code (``origin/main`` at e1ad26c;
#: no ``v0.57.1`` tag exists) from an archive of that tree: the ingest-time ``IngestRequest``,
#: a fake ``IngestResult`` with every 0.57 binding field set, a ``bound`` ``BindingRecord`` and
#: the fixture ``MasterDiff``.
_PRE_058_PAYLOADS: dict[str, str] = {
    'IngestRequest': (
        '{"document":{"schema_version":1,"doc_id":"doc-0001","provenance_triple":{"code_sha":"ccc'
        'ccccccccccccccccccccccccccccccccccccc","bundle_version":"example-v1.0.0@bbbbbbbbbbbb","p'
        'ipeline_version":"example-pipeline"},"text":"Jane Example joined Example Org in 2020. Ex'
        'ample Org is located in Sample City.","chunk_map":{"chunker_fp":"fixture-chunker-v1","te'
        'xt_digest":"d03a91ae5c7690fd480652fdd1702a93cca279816f6bdcb3d42bc2f34668b2b0","spans":[['
        '0,41],[41,79]],"fingerprint":"7277f7179e69bf223e55264599d8efdf3eac0395a960ca820ce2240d3c'
        'c7b342"},"entities":[{"entity_id":"obj-0001","entity_type":"PERSON","name":"Jane Example'
        '","trusted":true,"master_type":null,"aliases":[],"alias_entries":[],"extraction_method":'
        'null,"corroboration_status":null,"metadata":null,"source_doc_ids":null,"event_time":null'
        ',"document_time":null,"ingestion_time":null,"valid_from":null,"valid_to":null,"supersede'
        'd_by":null,"status":null,"transaction_time":null,"assertion_time":null,"provenance_stamp'
        '":null,"typed_metadata":null,"rule_provenance":null,"authority":null,"local_id":null,"bi'
        'nding_state":null,"identity_status":null,"mention_count":null,"doc_count":null},{"entity'
        '_id":"obj-0002","entity_type":"ORGANIZATION","name":"Example Org","trusted":true,"master'
        '_type":null,"aliases":[],"alias_entries":[],"extraction_method":null,"corroboration_stat'
        'us":null,"metadata":null,"source_doc_ids":null,"event_time":null,"document_time":null,"i'
        'ngestion_time":null,"valid_from":null,"valid_to":null,"superseded_by":null,"status":null'
        ',"transaction_time":null,"assertion_time":null,"provenance_stamp":null,"typed_metadata":'
        'null,"rule_provenance":null,"authority":null,"local_id":null,"binding_state":null,"ident'
        'ity_status":null,"mention_count":null,"doc_count":null},{"entity_id":"obj-0003","entity_'
        'type":"LOCATION","name":"Sample City","trusted":true,"master_type":null,"aliases":[],"al'
        'ias_entries":[],"extraction_method":null,"corroboration_status":null,"metadata":null,"so'
        'urce_doc_ids":null,"event_time":null,"document_time":null,"ingestion_time":null,"valid_f'
        'rom":null,"valid_to":null,"superseded_by":null,"status":null,"transaction_time":null,"as'
        'sertion_time":null,"provenance_stamp":null,"typed_metadata":null,"rule_provenance":null,'
        '"authority":null,"local_id":null,"binding_state":null,"identity_status":null,"mention_co'
        'unt":null,"doc_count":null}],"relationships":[{"rel_id":"rel-0001","subject_id":"obj-000'
        '1","predicate":"member_of","object_id":"obj-0002","provenance":{"source_span":{"char_sta'
        'rt":0,"char_end":40},"source_sentence":"Jane Example joined Example Org in 2020.","sourc'
        'e_doc_id":"doc-0001","event_time":null,"document_time":null,"ingestion_time":null,"valid'
        '_from":null,"valid_to":null,"superseded_by":null,"status":null,"transaction_time":null,"'
        'assertion_time":null,"provenance_stamp":null,"span_status":"located","doc_text_digest":"'
        'd03a91ae5c7690fd480652fdd1702a93cca279816f6bdcb3d42bc2f34668b2b0","subject_span":{"char_'
        'start":0,"char_end":12},"object_span":{"char_start":20,"char_end":31}},"trusted":true,"c'
        'onfidence":0.81,"event_time":null,"document_time":null,"ingestion_time":null,"valid_from'
        '":null,"valid_to":null,"superseded_by":null,"status":null,"transaction_time":null,"asser'
        'tion_time":null,"provenance_stamp":null,"assertion_semantics":null,"typed_metadata":null'
        ',"rule_provenance":{"event_id":"evt-eeeeeeeeeeeeeeee","mechanism":"example","step":"admi'
        't","formation_step":null,"direction_basis":null,"direction_determined":null},"assertions'
        '":null},{"rel_id":"rel-0002","subject_id":"obj-0002","predicate":"located_in","object_id'
        '":"obj-0003","provenance":{"source_span":{"char_start":41,"char_end":79},"source_sentenc'
        'e":"Example Org is located in Sample City.","source_doc_id":"doc-0001","event_time":null'
        ',"document_time":null,"ingestion_time":null,"valid_from":null,"valid_to":null,"supersede'
        'd_by":null,"status":null,"transaction_time":null,"assertion_time":null,"provenance_stamp'
        '":null,"span_status":"located","doc_text_digest":"d03a91ae5c7690fd480652fdd1702a93cca279'
        '816f6bdcb3d42bc2f34668b2b0","subject_span":{"char_start":41,"char_end":52},"object_span"'
        ':{"char_start":67,"char_end":78}},"trusted":true,"confidence":0.77,"event_time":null,"do'
        'cument_time":null,"ingestion_time":null,"valid_from":null,"valid_to":null,"superseded_by'
        '":null,"status":null,"transaction_time":null,"assertion_time":null,"provenance_stamp":nu'
        'll,"assertion_semantics":null,"typed_metadata":null,"rule_provenance":null,"assertions":'
        'null}],"decisions":{"evt-eeeeeeeeeeeeeeee":{"decision":{"ledger_event_id":"evt-eeeeeeeee'
        'eeeeeee","mechanism":"example","step":"admit"},"payload":{"event_id":"evt-eeeeeeeeeeeeee'
        'ee","reads":["example.path"]}}},"bindings":{"obj-0002":{"ledger_event_id":"bind-aaaaaaaa'
        'aaaaaaaa","binding":{"format_version":1,"state":"bound","master_id":"master-0001","rule"'
        ':"identity_key","binding_evidence":[],"candidates_on_refusal":[],"coverage_condition":nu'
        'll,"reason":"fixture","evidence_absent":[],"policy_version":"p1","coverage_version":"c1"'
        ',"snapshot_version":"s1","provisional":null,"master_version":"aaaaaaaaaaaaaaaaaaaaaaaaaa'
        'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},"char_start":20,"char_end":31}},"master_version'
        '":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"},"destination":"fak'
        'e/fake","scope":{"pipeline":"example-pipeline","family":"example"},"bind_master_version"'
        ':"ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"}'
    ),
    'IngestResult': (
        '{"doc_id":"doc-0001","links_written":7,"links_deleted":0,"links_removed":0,"chunks_writt'
        'en":2,"chunks_deleted":0,"targets_deleted":0,"attempts":1,"chunk_map_basis":"recomputed"'
        ',"chunk_map_fingerprint":"7277f7179e69bf223e55264599d8efdf3eac0395a960ca820ce2240d3cc7b3'
        '42","admit_mention_only":false,"entities_not_admitted":0,"input_ref":null,"binding_basis'
        '":"ingest","bound_with":"fffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff'
        'f","bindings_by_state":{"extract_binding":{"bound":1},"linked":{"bound":1}},"binding_ser'
        'vice_hash":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}'
    ),
    'BindingRecord': (
        '{"ledger_event_id":"bind-aaaaaaaaaaaaaaaa","binding":{"format_version":1,"state":"bound"'
        ',"master_id":"master-0001","rule":"identity_key","binding_evidence":[],"candidates_on_re'
        'fusal":[],"coverage_condition":null,"reason":"fixture","evidence_absent":[],"policy_vers'
        'ion":"p1","coverage_version":"c1","snapshot_version":"s1","provisional":null},"char_star'
        't":20,"char_end":31}'
    ),
    'MasterDiff': (
        '{"format_version":1,"domain":"example-domain","from_snapshot":"52e4b5e361a9d93186f6f9ed9'
        '1b300785077951657a0ff46de1e6fe404cd0ab1","to_snapshot":"8a2508b3741db715af27e64c6255bc1c'
        '806aec1f1a33146b295c511306e71a4e","changes":[{"change":"alias_stoplisted","master_id":nu'
        'll,"surface":"alias-0002","alias_kind_before":null,"alias_kind_after":"example-alias-kin'
        'd","merged_into":null,"source":null,"change_id":"d9f4177ece9ffcb94e16d0cff11b6756c89d472'
        'fb3c51b9ca01e2a69f3394133"},{"change":"alias_stoplisted","master_id":null,"surface":"ali'
        'as-0001","alias_kind_before":null,"alias_kind_after":"example-alias-kind","merged_into":'
        'null,"source":null,"change_id":"e73314e37947cc38ff034f77e685add7b2fd72acf0b974ed5545dd8d'
        '35ecb13b"}],"diff_id":"ba3d47c0d988f84e2d85df4b7c0e40e935a96bf0c8bf33be9942e728cdccb59f"'
        '}'
    ),
}


def round_trip_pre_058_payloads() -> list[tuple[str, bool]]:
    """0.58.0: ``(carrier, bytes_equal)`` for every frozen 0.57.x-readable payload (those of
    :func:`round_trip_pre_057_payloads`, plus the 0.57.1 payloads above), validated by this
    release and dumped again. All ``True`` while 0.58 stays additive (``master_growth``,
    ``growth_decision``, ``growth_by_step`` and ``master_after`` omitted while unset)."""
    from kgspin_interface.ingest import BindingRecord, IngestRequest, IngestResult
    from kgspin_interface.master_diff import MasterDiff

    models: dict[str, Any] = {"IngestRequest": IngestRequest, "IngestResult": IngestResult,
                              "BindingRecord": BindingRecord, "MasterDiff": MasterDiff}
    return [*round_trip_pre_057_payloads(),
            *((name + "@0.57.1", models[name].model_validate_json(text).model_dump_json() == text)
              for name, text in _PRE_058_PAYLOADS.items())]


__all__ += [
    "CandidateSourceSeed",
    "FIXTURE_GENRE",
    "FIXTURE_GROWN_AUTHORITY",
    "FIXTURE_GROWTH_FAMILY",
    "FIXTURE_GROWTH_TYPE",
    "FIXTURE_MAKER_ID",
    "FIXTURE_MASTER_ID_B",
    "FIXTURE_SOURCE_NAME",
    "GROWTH_CASES",
    "GrowthCase",
    "KIT_FAMILY",
    "KIT_TYPE",
    "ScriptedCandidateLookup",
    "ScriptedCandidateStore",
    "ScriptedHit",
    "SeedMaster",
    "SourceCheck",
    "candidate_source_conformance",
    "candidate_source_seeds",
    "fixture_growth_artifact",
    "fixture_growth_candidate_set",
    "fixture_growth_decision",
    "fixture_growth_document",
    "fixture_growth_master_set",
    "fixture_growth_output",
    "fixture_growth_settings",
    "fixture_growth_settings_source",
    "fixture_master_state",
    "kit_grown_id",
    "round_trip_pre_058_payloads",
]


# ---------------------------------------------------------------------------------------------
# Compiled list fields and their per-entry origins (0.59.0)
# ---------------------------------------------------------------------------------------------

from dataclasses import dataclass  # noqa: E402 - the 0.59.0 section's own import

#: Synthetic reference files for the compiled-list cases (no real pack is named).
FIXTURE_LIST_FILE_A = "fixtures/lists@1.0.0"
FIXTURE_LIST_FILE_B = "fixtures/more-lists@2.1.0"
FIXTURE_LIST_REF_A = FIXTURE_LIST_FILE_A + "#tokens"
FIXTURE_LIST_REF_B = FIXTURE_LIST_FILE_B + "#tokens"


def _origin(source: Any) -> dict[str, Any]:
    return {"source": source, "removed_by_not": False}


@dataclass(frozen=True)
class CompiledListCase:
    """One compiled field (or a whole compiled-lists record) as core's resolver writes it, with its
    pinned canonical hash.

    ``kind`` is ``list`` / ``map`` / ``single`` (a
    :class:`~kgspin_interface.compiled_lists.CompiledListField` /
    :class:`~kgspin_interface.compiled_lists.CompiledMapField` /
    :class:`~kgspin_interface.compiled_lists.CompiledSingleField`) or ``record`` (a
    :class:`~kgspin_interface.compiled_lists.CompiledListsRecord`). ``sha256`` is the SHA-256 of the
    payload's canonical JSON, recomputable with ``hashlib`` and ``json`` alone.
    """

    name: str
    kind: Literal["list", "map", "single", "record"]
    payload: Mapping[str, Any]
    sha256: str
    note: str


COMPILED_LIST_CASES: tuple[CompiledListCase, ...] = (
    CompiledListCase(
        name="words_mixed_origins",
        kind="list",
        payload={
            "entry_type": "words",
            "entries": ["alpha", "beta", "gamma", "-"],
            "origins": [
                _origin("inline"),
                _origin(FIXTURE_LIST_REF_A),
                _origin([FIXTURE_LIST_REF_A, "inline"]),
                _origin("inline"),
            ],
            "removed": [
                {"value": "delta", "source": FIXTURE_LIST_REF_B, "removed_by_not": True,
                 "not_position": 4, "not_source": "inline"},
            ],
        },
        sha256="1b95559fc884d78b6300a5b8d6e7bf9319c304ec84415dac14c6404f5c4c16a7",
        note="inline; reference; arrived twice (a two-source origin: reference content); a "
             "literal '-' token; one value removed by {not} (the F__removed record)",
    ),
    CompiledListCase(
        name="pattern_field",
        kind="list",
        payload={
            "entry_type": "pattern",
            "entries": [
                {"key": "capital_first", "pattern": "^\\p{Lu}", "meaning": "Opens with a capital.",
                 "enabled": True},
                {"key": "digits_only", "pattern": "^\\d+$", "meaning": "Digits only.",
                 "enabled": False},
            ],
            "origins": [_origin(FIXTURE_LIST_REF_A), _origin("inline")],
            "removed": [],
        },
        sha256="91cc4a1dd5719abfe85a828148b9d5a22f167817032c9259e8742eebdea5b001",
        note="pattern records; enabled always written; a disabled entry is kept",
    ),
    CompiledListCase(
        name="legal_form_field",
        kind="list",
        payload={
            "entry_type": "legal_form",
            "entries": [
                {"form": "Xyz Co", "aliases": ["XyzCo"], "enabled": True},
                {"form": "Qrs Ltd", "enabled": True, "note": "fixture", "codes": ["0000"]},
            ],
            "origins": [_origin("inline"), _origin(FIXTURE_LIST_REF_B)],
            "removed": [],
        },
        sha256="15ed97381de2fd5a0f7c31d7dc42a71718d9eb08a428b4eab4b1d9844bbc7c47",
        note="legal-form records; aliases only when given; provenance keys as the schema declares",
    ),
    CompiledListCase(
        name="map_field",
        kind="map",
        payload={
            "entry_type": "words",
            "keys": {
                "first_role": {"entry_type": "words", "entries": ["r1", "r2"],
                               "origins": [_origin(FIXTURE_LIST_REF_A), _origin("inline")],
                               "removed": []},
                "second_role": {"entry_type": "words", "entries": [], "origins": [],
                                "removed": []},
            },
        },
        sha256="698772acdbce7940fc09edb8ff0142c540916ee468e0d23326354dd6942ca8cb",
        note="a map field: fixed keys, each a flat list; a declared-empty key reads as empty",
    ),
    CompiledListCase(
        name="single_field",
        kind="single",
        payload={"value": "sov", "origin": _origin(FIXTURE_LIST_FILE_A)},
        sha256="6c87c291c8d10c8d379553ab0239268002b7cd71fdf6453f423baa0828baf761",
        note="a single value with ONE origin; here a literal from an include file",
    ),
    CompiledListCase(
        name="lists_record",
        kind="record",
        payload={
            "lists": {
                "words": ["alpha", "beta"],
                "words__origins": [_origin("inline"), _origin(FIXTURE_LIST_REF_A)],
                "words__removed": [],
                "order": "sov",
                "order__origins": _origin(FIXTURE_LIST_FILE_B),
            },
            "files": {
                FIXTURE_LIST_FILE_A: {"path": FIXTURE_LIST_FILE_A + ".yaml", "sha256": "a" * 64},
                FIXTURE_LIST_FILE_B: {"path": FIXTURE_LIST_FILE_B + ".yaml", "sha256": "b" * 64},
            },
            "includes": [FIXTURE_LIST_FILE_B],
            "resolver": {"module": "kgspin_core.compile.includes", "version": "1.0.0"},
        },
        sha256="ac7aaf2a4b44fffffbae21200fa20324cc4c01d4fb8e2b1e21c6c0fe22caa1da",
        note="the whole record: lists, every file read, the applied includes, the resolver stamp",
    ),
)

#: The declared field types of ``lists_record`` (what blueprint's schema would say).
COMPILED_LIST_RECORD_FIELD_TYPES: dict[str, dict[str, Any]] = {
    "words": {"kind": "list", "entry_type": "words"},
    "order": {"kind": "single"},
}


def compiled_list_case_model(case: CompiledListCase) -> Any:
    """Validate a :data:`COMPILED_LIST_CASES` payload with this release's models."""
    from kgspin_interface.compiled_lists import (
        CompiledListField,
        CompiledListsRecord,
        CompiledMapField,
        CompiledSingleField,
    )

    model = {"list": CompiledListField, "map": CompiledMapField, "single": CompiledSingleField,
             "record": CompiledListsRecord}[case.kind]
    return model.model_validate(case.payload)


def assert_compiled_lists_contract(expected: Any, *, models: Any = None) -> None:
    """The consumer's one-line drift test for the compiled-list contract (0.59.0).

    ``expected`` is the pinned
    :data:`~kgspin_interface.compiled_lists.COMPILED_LISTS_CONTRACT_DIGEST` or the pinned field-set
    structure; on drift this raises ``AssertionError`` naming each added or removed field per model.
    """
    from kgspin_interface.compiled_lists import describe_compiled_lists_drift

    lines = describe_compiled_lists_drift(expected, models=models)
    if lines:
        raise AssertionError("\n".join(lines))


__all__ += [
    "COMPILED_LIST_CASES",
    "COMPILED_LIST_RECORD_FIELD_TYPES",
    "FIXTURE_LIST_FILE_A",
    "FIXTURE_LIST_FILE_B",
    "FIXTURE_LIST_REF_A",
    "FIXTURE_LIST_REF_B",
    "CompiledListCase",
    "assert_compiled_lists_contract",
    "compiled_list_case_model",
]


# ---------------------------------------------------------------------------
# Relationship fields and the mentions record (0.60.0, experimental)
# ---------------------------------------------------------------------------

#: Two sentences that state one fact. Generic names; every field span indexes into it.
FIXTURE_FIELDS_TEXT = (
    "Sample Holdings acquired Example Widgets on 1 September 2023 for about $47.6 million. "
    "Sample Holdings signed in June 2023 and completed its purchase of Example Widgets in 2023."
)
#: The two producers of the fixture's fields: a model fill and a rule set.
FIXTURE_FIELDS_MODEL_BY = "example-model@1"
FIXTURE_FIELDS_RULES_BY = "example-rules@1"
#: The detector that wrote the fixture mentions record.
FIXTURE_MENTIONS_BY = "example-detector@1"


def _fixture_fields_sentences() -> tuple[str, str]:
    first, second = FIXTURE_FIELDS_TEXT.split(". ")
    return first + ".", second


def fixture_fields_entry(field: str, raw: str, value: Any = None, *, sentence: int = 0,
                         occurrence: int = 0, by: str = FIXTURE_FIELDS_MODEL_BY,
                         experimental: bool = True) -> Any:
    """One :class:`~kgspin_interface.relationship_fields.RelationshipFieldEntry` whose ``raw``
    is the ``occurrence``-th (zero-based) find in fixture sentence ``sentence``;
    ``value=None`` makes it ``unparsed``."""
    from kgspin_interface.graph_store import SourceSpan
    from kgspin_interface.relationship_fields import RelationshipFieldEntry

    start = FIXTURE_FIELDS_TEXT.index(_fixture_fields_sentences()[sentence]) - 1
    for _ in range(occurrence + 1):
        start = FIXTURE_FIELDS_TEXT.index(raw, start + 1)
    return RelationshipFieldEntry.model_validate({
        "field": field, "value": value, "raw": raw,
        "span": SourceSpan(char_start=start, char_end=start + len(raw)),
        "status": "unparsed" if value is None else "parsed", "by": by,
        "experimental": experimental})


def fixture_fields_evidence(sentence: int) -> EvidenceProvenance:
    """The located evidence of fixture sentence ``sentence`` (0 or 1)."""
    from kgspin_interface.graph_store import SourceSpan

    text = _fixture_fields_sentences()[sentence]
    start = FIXTURE_FIELDS_TEXT.index(text)
    return EvidenceProvenance(
        source_span=SourceSpan(char_start=start, char_end=start + len(text)),
        source_sentence=text, source_doc_id="doc-f001", span_status=SpanStatus.LOCATED,
        doc_text_digest="sha256:" + hashlib.sha256(FIXTURE_FIELDS_TEXT.encode()).hexdigest())


def fixture_fields_relationship() -> Any:
    """One :class:`~kgspin_interface.graph_store.RelationshipDetail` over
    :data:`FIXTURE_FIELDS_TEXT`: an ``acquired`` fact stated by two sentences, each assertion
    carrying its fields, and the fact carrying their roll-up. Two producers read the first
    sentence: they agree on the tense and disagree on the date (``2023-09-01`` against
    ``2023-09``), so the roll-up holds both dates."""
    from kgspin_interface.graph_store import FactAssertion, RelationshipDetail
    from kgspin_interface.relationship_fields import (
        assertion_fields_container,
        build_fact_rollup,
    )

    entry = fixture_fields_entry
    first = (
        entry("when", "1 September 2023", {"on": "2023-09-01"}),
        entry("when", "September 2023", {"on": "2023-09"}, by=FIXTURE_FIELDS_RULES_BY),
        entry("tense", "acquired", "past"),
        entry("tense", "acquired", "past", by=FIXTURE_FIELDS_RULES_BY),
        entry("amount", "about $47.6 million",
              {"value": "47600000", "currency": "USD", "approximate": True}),
    )
    second = (
        entry("when", "June 2023", {"on": "2023-06"}, sentence=1),
        entry("when", "2023", {"on": "2023"}, sentence=1, occurrence=1),
        entry("tense", "completed", "past", sentence=1),
    )
    assertions = tuple(
        FactAssertion(provenance=fixture_fields_evidence(n), confidence=None,
                      typed_metadata=assertion_fields_container("acquired", entries))
        for n, entries in enumerate((first, second)))
    return RelationshipDetail(
        rel_id="rel-f001", subject_id="obj-f001", predicate="acquired", object_id="obj-f002",
        provenance=assertions[0].provenance, assertions=assertions,
        typed_metadata=build_fact_rollup("acquired", assertions))


def fixture_mentions_record() -> Any:
    """One :class:`~kgspin_interface.relationship_fields.MentionsRecord` over
    :data:`FIXTURE_FIELDS_TEXT`: the organisations (linked to their entities), the dates and
    the money amount a detector labelled, and the verb of each sentence that carries the
    fixture fact."""
    from kgspin_interface.relationship_fields import MentionsRecord

    text = FIXTURE_FIELDS_TEXT

    def piece(surface: str, occurrence: int = 0) -> dict[str, Any]:
        start = -1
        for _ in range(occurrence + 1):
            start = text.index(surface, start + 1)
        return {"text": surface, "span": {"char_start": start, "char_end": start + len(surface)}}

    mentions = [
        {**piece("Sample Holdings"), "label": "ORG", "sentence": 0, "linked": "obj-f001"},
        {**piece("Example Widgets"), "label": "ORG", "sentence": 0, "linked": "obj-f002"},
        {**piece("1 September 2023"), "label": "DATE", "sentence": 0},
        {**piece("about $47.6 million"), "label": "MONEY", "sentence": 0},
        {**piece("Sample Holdings", 1), "label": "ORG", "sentence": 1, "linked": "obj-f001"},
        {**piece("June 2023"), "label": "DATE", "sentence": 1},
        {**piece("Example Widgets", 1), "label": "ORG", "sentence": 1, "linked": "obj-f002"},
        {**piece("2023", 2), "label": "DATE", "sentence": 1},
    ]
    verbs = [
        {"sentence": 0, "verb": piece("acquired"), "morphology": {"Tense": "Past",
                                                                  "VerbForm": "Fin"},
         "edge_ids": ["rel-f001"]},
        {"sentence": 1, "verb": piece("completed"), "morphology": {"Tense": "Past",
                                                                   "VerbForm": "Fin"},
         "edge_ids": ["rel-f001"]},
    ]
    return MentionsRecord.model_validate({
        "doc_id": "doc-f001",
        "doc_text_digest": "sha256:" + hashlib.sha256(text.encode()).hexdigest(),
        "by": FIXTURE_MENTIONS_BY, "labels": ["DATE", "MONEY", "ORG"],
        "mentions": mentions, "edge_verbs": verbs})


__all__ += [
    "FIXTURE_FIELDS_MODEL_BY",
    "FIXTURE_FIELDS_RULES_BY",
    "FIXTURE_FIELDS_TEXT",
    "FIXTURE_MENTIONS_BY",
    "fixture_fields_entry",
    "fixture_fields_evidence",
    "fixture_fields_relationship",
    "fixture_mentions_record",
]
