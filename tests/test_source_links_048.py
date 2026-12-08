"""Interface 0.48.0 — the source-link port (``kgspin_interface.source_links``).

Pins: a round trip per DTO and a rejection per validator; the ``scope_key``
golden value; format gating on ``SourceLink`` and ``Chunk``; the
``SourceLinkStore`` Protocol and the in-memory fake's semantics; that
``GraphStore`` is unchanged; and the domain lint over the new module.
"""

from __future__ import annotations

import hashlib
import inspect
import json
import pickle
import re
import typing
from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError

import kgspin_interface
from kgspin_interface import source_links as sl_module
from kgspin_interface.exceptions import (
    KGSpinInterfaceError,
    ReplaceRetryExhausted,
    SidecarCorrupt,
    SidecarMissing,
    UnknownFormatVersion,
)
from kgspin_interface.graph_store import (
    Entity,
    EvidenceProvenance,
    GraphStore,
    GraphWithProvenance,
    RelationshipDetail,
    RuleProvenanceSummary,
    SourceSpan,
)
from kgspin_interface.provenance import ProvenanceTriple
from kgspin_interface.source_links import (
    CHUNK_FORMAT_VERSION,
    SCORE_KINDS,
    SOURCE_LINK_FORMAT_VERSION,
    Chunk,
    LinkDecision,
    LinkScope,
    PayloadRef,
    ProtectedTargets,
    ReplaceDocumentResult,
    SourceDocumentMetadata,
    SourceLink,
    SourceLinkStore,
    scope_key,
)
from kgspin_interface.testing import InMemorySourceLinkStore
from tests.test_graph_store_contract import InMemoryGraphStore

HEX = "ab" * 32
KEY = f"sha256:{HEX}"
SCOPE = LinkScope(pipeline="pipe-v1", family="bundle-a")
OTHER_SCOPE = LinkScope(pipeline="pipe-v2", family="bundle-a")
TRIPLE = ProvenanceTriple(
    code_sha="dist-0.48.0", bundle_version="bundle-a-v1.0.0", pipeline_version="pipe-v1"
)
DECISION = LinkDecision(
    ledger_event_id="0123456789abcdef",
    mechanism="edge_admission",
    step="admit",
    rule_id="rule-1",
    declared_weight=0.75,
    score=0.9,
    score_kind="cue_sum",
    status="typed",
)


def _link(link_id: str = "L1", **over) -> SourceLink:
    fields = dict(
        link_id=link_id,
        target_kind="relationship",
        target_id="r1",
        chunk_id="doc-1::CH::0",
        doc_id="doc-1",
        char_start=0,
        char_end=10,
        span_basis="located",
        scope=SCOPE,
        link_class="evidence",
        decision=DECISION,
        payload_ref=PayloadRef(key=KEY, kind="decision", bytes=120),
    )
    fields.update(over)
    return SourceLink(**fields)


def _chunk(chunk_id: str = "doc-1::CH::0", **over) -> Chunk:
    fields = dict(
        chunk_id=chunk_id,
        doc_id="doc-1",
        ordinal=0,
        char_start=0,
        char_end=40,
        content_hash="c0",
        chunker_fp="fp-1",
        payload_ref=PayloadRef(key=KEY, kind="chunk_map", bytes=400),
    )
    fields.update(over)
    return Chunk(**fields)


UNPLACED = Chunk(chunk_id="doc-1::CH::unplaced", doc_id="doc-1", ordinal=-1, chunker_fp="fp-1")


# ---------------------------------------------------------------------------
# Release and exports
# ---------------------------------------------------------------------------

_NEW_NAMES = (
    "SourceLinkStore", "SourceLink", "Chunk", "PayloadRef", "LinkDecision", "LinkScope",
    "scope_key", "ProtectedTargets", "SourceDocumentMetadata", "ReplaceDocumentResult",
    "TargetKind", "SpanBasis", "LinkClass", "MetadataBasis", "TARGET_KINDS", "SPAN_BASES",
    "LINK_CLASSES", "METADATA_BASES", "ScoreKind", "SCORE_KINDS",
    "SOURCE_LINK_FORMAT_VERSION", "CHUNK_FORMAT_VERSION",
    "UNPLACED_ORDINAL", "SCOPE_KEY_LENGTH", "SidecarMissing", "SidecarCorrupt",
    "ReplaceRetryExhausted", "UnknownFormatVersion",
)


def test_version_is_at_least_0_48_0_and_every_new_name_is_exported() -> None:
    major, minor, *_ = (int(p) for p in kgspin_interface.__version__.split("."))
    assert (major, minor) >= (0, 48)
    for name in _NEW_NAMES:
        assert name in kgspin_interface.__all__, name
        assert hasattr(kgspin_interface, name), name


def test_the_wave_0_summary_is_still_there() -> None:
    assert kgspin_interface.RuleProvenanceSummary is RuleProvenanceSummary
    assert RelationshipDetail.model_fields["rule_provenance"].default is None
    assert Entity.model_fields["rule_provenance"].default is None


# ---------------------------------------------------------------------------
# GraphStore is unchanged; SourceLinkStore is a separate Protocol
# ---------------------------------------------------------------------------

_GRAPH_STORE_METHODS = frozenset({
    "get_entity", "get_relationship", "get_relationship_by_edge", "incidence_store_stats",
    "incidences_by_canonical_ids", "incidences_by_documents", "kg_scopes_for_document",
    "match_text", "materialize_incidences", "neighborhood_subgraph", "neighbors", "persist",
    "query", "referencing_documents",
})


def _protocol_attrs(proto: type) -> frozenset[str]:
    # `__protocol_attrs__` is set on Protocol classes from Python 3.12; 3.11 computes the same set on demand.
    attrs = getattr(proto, "__protocol_attrs__", None)
    return frozenset(attrs if attrs is not None else typing._get_protocol_attrs(proto))  # type: ignore[attr-defined]


def test_graph_store_method_set_is_unchanged() -> None:
    assert _protocol_attrs(GraphStore) == _GRAPH_STORE_METHODS


def test_source_link_store_method_set() -> None:
    assert _protocol_attrs(SourceLinkStore) == {
        "replace_document", "links_for_document", "links_for_targets", "links_moved_by",
        "documents_metadata",
    }
    assert not _protocol_attrs(SourceLinkStore) & _GRAPH_STORE_METHODS


def test_fakes_satisfy_their_own_protocol_only() -> None:
    graph_fake, link_fake = InMemoryGraphStore(), InMemorySourceLinkStore()
    assert isinstance(graph_fake, GraphStore)
    assert not isinstance(graph_fake, SourceLinkStore)
    assert isinstance(link_fake, SourceLinkStore)
    assert not isinstance(link_fake, GraphStore)


def test_replace_document_signature() -> None:
    params = list(inspect.signature(SourceLinkStore.replace_document).parameters)
    assert params == ["self", "doc_id", "scope", "graph", "links", "chunks", "protected"]
    # `protected` has no default: the caller passes it on every call.
    sig = inspect.signature(SourceLinkStore.replace_document)
    assert sig.parameters["protected"].default is inspect.Parameter.empty


def test_batched_reads_take_sets() -> None:
    hints = typing.get_type_hints(SourceLinkStore.links_for_targets)
    assert hints["target_ids"] == frozenset[str]
    assert typing.get_type_hints(SourceLinkStore.links_moved_by)["paths"] == frozenset[str]
    assert typing.get_type_hints(SourceLinkStore.documents_metadata)["doc_ids"] == frozenset[str]
    assert "INTERACTIVE" in SourceLinkStore.links_for_targets.__doc__


# ---------------------------------------------------------------------------
# Round trips
# ---------------------------------------------------------------------------

_SAMPLES: list[BaseModel] = [
    PayloadRef(key=KEY, kind="decision", bytes=0),
    DECISION,
    LinkDecision(ledger_event_id="e", mechanism="m", step="s", verification_status="verified"),
    SCOPE,
    _link(),
    _link(link_class="source_text", decision=None, payload_ref=None),
    _link(span_basis="unplaced", char_start=None, char_end=None, chunk_id=UNPLACED.chunk_id,
          link_class="source_text", decision=None, payload_unavailable="sidecar missing"),
    _chunk(),
    UNPLACED,
    ProtectedTargets(),
    ProtectedTargets(id_prefixes=("reg:",), fields_present=("master_type",)),
    SourceDocumentMetadata(doc_id="doc-1", title="T", source_url="https://example.org/d",
                     source_class="filing", published_at="2026-10-20T00:00:00Z",
                     metadata_basis="ingest_record"),
    SourceDocumentMetadata(doc_id="doc-2", metadata_basis="prefix_fallback"),
    ReplaceDocumentResult(links_written=2, links_deleted=0, chunks_written=2,
                          chunks_deleted=0, targets_deleted=0, attempts=1),
]


@pytest.mark.parametrize("obj", _SAMPLES, ids=lambda o: type(o).__name__)
def test_round_trip(obj: BaseModel) -> None:
    cls = type(obj)
    assert cls.model_validate(obj.model_dump()) == obj
    assert cls.model_validate_json(obj.model_dump_json()) == obj


@pytest.mark.parametrize("obj", _SAMPLES, ids=lambda o: type(o).__name__)
def test_frozen_and_extra_forbid(obj: BaseModel) -> None:
    cls = type(obj)
    assert cls.model_config["frozen"] is True
    assert cls.model_config["extra"] == "forbid"
    with pytest.raises(ValidationError):
        cls.model_validate({**obj.model_dump(), "unexpected": 1})


def test_link_decision_trims_unknowns_and_keeps_zero() -> None:
    bare = LinkDecision(ledger_event_id="e", mechanism="m", step="s")
    assert bare.model_dump() == {"ledger_event_id": "e", "mechanism": "m", "step": "s"}
    zero = LinkDecision(
        ledger_event_id="e", mechanism="m", step="s", score=0.0, score_kind="cue_ratio"
    )
    assert zero.model_dump()["score"] == 0.0
    assert "declared_weight" not in zero.model_dump()


def test_link_decision_declared_weight_replaces_winning_weight() -> None:
    assert "declared_weight" in LinkDecision.model_fields
    assert "winning_weight" not in LinkDecision.model_fields
    with pytest.raises(ValidationError):
        LinkDecision(ledger_event_id="e", mechanism="m", step="s", winning_weight=0.5)
    anchor = LinkDecision(ledger_event_id="e", mechanism="m", step="s", declared_weight=0.6)
    assert anchor.model_dump() == {
        "ledger_event_id": "e", "mechanism": "m", "step": "s", "declared_weight": 0.6,
    }


def test_score_kind_vocabulary() -> None:
    assert SCORE_KINDS == (
        "declared_weight", "cue_sum", "cue_ratio", "model_proposal", "evidence_mass",
    )
    with pytest.raises(ValidationError):
        LinkDecision(ledger_event_id="e", mechanism="m", step="s", score=0.5,
                     score_kind="probability")


@pytest.mark.parametrize(
    "over",
    [{"score": 0.5}, {"score_kind": "cue_sum"}, {"score": 0.0}],
    ids=["score-without-kind", "kind-without-score", "zero-without-kind"],
)
def test_score_and_score_kind_are_set_together(over: dict) -> None:
    with pytest.raises(ValidationError, match="score and score_kind are set together"):
        LinkDecision(ledger_event_id="e", mechanism="m", step="s", **over)


def test_agentic_decision_carries_no_score_and_relies_on_verification() -> None:
    agentic = LinkDecision(
        ledger_event_id="e", mechanism="m", step="s", verification_status="verified"
    )
    dumped = agentic.model_dump()
    assert "score" not in dumped and "score_kind" not in dumped
    assert dumped["verification_status"] == "verified"
    assert "no placeholder" in " ".join((LinkDecision.__doc__ or "").split())


def test_none_means_not_emitted_documented_per_field() -> None:
    for name in ("rule_id", "declared_weight", "score", "status", "verification_status"):
        description = LinkDecision.model_fields[name].description or ""
        assert "None =" in description, name
    assert "never 0" in (LinkDecision.model_fields["score"].description or "")
    assert "never a domain type name" in (LinkDecision.model_fields["status"].description or "")


def test_scores_of_different_kinds_are_documented_as_not_comparable() -> None:
    # The contract documents it; the evaluation harness enforces it.
    doc = " ".join((LinkDecision.__doc__ or "").split())
    assert "must not be compared" in doc and "pooled" in doc
    assert "never compared or pooled across kinds" in (
        LinkDecision.model_fields["score"].description or ""
    )
    a = LinkDecision(ledger_event_id="e", mechanism="m", step="s", score=0.8,
                     score_kind="cue_ratio")
    b = LinkDecision(ledger_event_id="e", mechanism="m", step="s", score=0.8,
                     score_kind="model_proposal")
    assert a != b  # same number, different quantity


def test_ledger_event_id_is_the_rule_provenance_event_id() -> None:
    doc = LinkDecision.__doc__ or ""
    assert "RuleProvenanceSummary.event_id" in doc
    summary = RuleProvenanceSummary(event_id="0123456789abcdef", mechanism="edge_admission")
    assert DECISION.ledger_event_id == summary.event_id


# ---------------------------------------------------------------------------
# Rejections — one per validator
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "key",
    ["ab" * 32, "sha256:" + "AB" * 32, "sha256:" + "ab" * 31, "md5:" + "ab" * 32, ""],
)
def test_payload_ref_rejects_a_bad_key(key: str) -> None:
    with pytest.raises(ValidationError, match="sha256"):
        PayloadRef(key=key, kind="k", bytes=1)


def test_payload_ref_rejects_negative_bytes_and_has_no_path() -> None:
    with pytest.raises(ValidationError):
        PayloadRef(key=KEY, kind="k", bytes=-1)
    assert not {"path", "file", "uri", "url"} & set(PayloadRef.model_fields)


@pytest.mark.parametrize("field", ["ledger_event_id", "mechanism", "step"])
def test_link_decision_requires_its_anchor_fields(field: str) -> None:
    data = DECISION.model_dump()
    data[field] = ""
    with pytest.raises(ValidationError):
        LinkDecision.model_validate(data)
    del data[field]
    with pytest.raises(ValidationError):
        LinkDecision.model_validate(data)


def test_link_decision_verification_status_is_the_evidence_vocabulary() -> None:
    with pytest.raises(ValidationError):
        LinkDecision(ledger_event_id="e", mechanism="m", step="s", verification_status="maybe")


def test_link_scope_rejects_empty() -> None:
    with pytest.raises(ValidationError):
        LinkScope(pipeline="", family="f")


def test_evidence_link_requires_a_decision() -> None:
    with pytest.raises(ValidationError, match="evidence SourceLink requires a decision"):
        _link(decision=None)


def test_source_text_link_carries_no_decision() -> None:
    with pytest.raises(ValidationError, match="source_text SourceLink carries no decision"):
        _link(link_class="source_text")


def test_unplaced_link_carries_no_offsets() -> None:
    with pytest.raises(ValidationError, match="unplaced"):
        _link(span_basis="unplaced", char_start=0, char_end=None)


@pytest.mark.parametrize("basis", ["located", "endpoint_of_relationship", "backfill_rel_span"])
def test_placed_link_needs_both_offsets(basis: str) -> None:
    with pytest.raises(ValidationError, match="needs both"):
        _link(span_basis=basis, char_end=None)


def test_link_offsets_are_ordered() -> None:
    with pytest.raises(ValidationError, match="char_end"):
        _link(char_start=9, char_end=3)


def test_link_rejects_blank_ids_and_unknown_vocabulary() -> None:
    with pytest.raises(ValidationError):
        _link(target_id="  ")
    with pytest.raises(ValidationError):
        _link(target_kind="document")
    with pytest.raises(ValidationError):
        _link(span_basis="guessed")
    with pytest.raises(ValidationError):
        _link(link_class="mention")


def test_unplaced_chunk_carries_no_offsets_or_hash() -> None:
    with pytest.raises(ValidationError, match="unplaced"):
        Chunk(chunk_id="c", doc_id="d", ordinal=-1, chunker_fp="fp", char_start=0, char_end=1)
    with pytest.raises(ValidationError, match="unplaced"):
        Chunk(chunk_id="c", doc_id="d", ordinal=-1, chunker_fp="fp", content_hash="h")


def test_placed_chunk_needs_offsets_and_hash() -> None:
    with pytest.raises(ValidationError, match="placed Chunk"):
        _chunk(content_hash=None)
    with pytest.raises(ValidationError, match="placed Chunk"):
        _chunk(char_end=None)


def test_chunk_offsets_ordinal_and_count_are_bounded() -> None:
    with pytest.raises(ValidationError, match="char_end"):
        _chunk(char_start=9, char_end=3)
    with pytest.raises(ValidationError):
        _chunk(ordinal=-2)
    with pytest.raises(ValidationError):
        _chunk(link_count=-1)


def test_protected_targets_reject_blank_entries() -> None:
    with pytest.raises(ValidationError):
        ProtectedTargets(id_prefixes=("",))
    with pytest.raises(ValidationError):
        ProtectedTargets(fields_present=(" ",))


def test_document_metadata_rejects_bad_basis_and_timestamp() -> None:
    with pytest.raises(ValidationError):
        SourceDocumentMetadata(doc_id="d", metadata_basis="guess")
    with pytest.raises(ValidationError):
        SourceDocumentMetadata(doc_id="d", metadata_basis="ingest_record", published_at="yesterday")


def test_replace_result_counts_are_bounded() -> None:
    base = dict(links_written=0, links_deleted=0, chunks_written=0, chunks_deleted=0,
                targets_deleted=0, attempts=1)
    with pytest.raises(ValidationError):
        ReplaceDocumentResult(**{**base, "attempts": 0})
    with pytest.raises(ValidationError):
        ReplaceDocumentResult(**{**base, "links_written": -1})
    assert "lock" not in " ".join(ReplaceDocumentResult.model_fields)


# ---------------------------------------------------------------------------
# Format gating — SourceLink and Chunk, the same typed error
# ---------------------------------------------------------------------------


def test_source_link_above_known_format_is_refused() -> None:
    data = _link().model_dump()
    data["format_version"] = SOURCE_LINK_FORMAT_VERSION + 1
    with pytest.raises(UnknownFormatVersion) as info:
        SourceLink.model_validate(data)
    assert info.value.found == SOURCE_LINK_FORMAT_VERSION + 1
    assert info.value.known == SOURCE_LINK_FORMAT_VERSION
    with pytest.raises(UnknownFormatVersion):
        SourceLink.model_validate_json(json.dumps(data))


def test_chunk_above_known_format_is_refused() -> None:
    data = _chunk().model_dump()
    data["format_version"] = CHUNK_FORMAT_VERSION + 1
    with pytest.raises(UnknownFormatVersion):
        Chunk.model_validate(data)


def test_format_version_defaults_to_known_and_rejects_zero() -> None:
    assert _link().format_version == SOURCE_LINK_FORMAT_VERSION
    assert _chunk().format_version == CHUNK_FORMAT_VERSION
    with pytest.raises(ValidationError):
        _link(format_version=0)


# ---------------------------------------------------------------------------
# scope_key — one helper, golden value
# ---------------------------------------------------------------------------

_GOLDEN_SCOPE_KEY = "a806840fa4d63f5c"


def test_scope_key_golden_value() -> None:
    assert scope_key(TRIPLE) == _GOLDEN_SCOPE_KEY


def test_scope_key_matches_its_documented_algorithm() -> None:
    canonical = json.dumps(
        {"bundle_version": TRIPLE.bundle_version, "code_sha": TRIPLE.code_sha,
         "pipeline_version": TRIPLE.pipeline_version},
        sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    ).encode("utf-8")
    assert scope_key(TRIPLE) == hashlib.sha256(canonical).hexdigest()[:16]


def test_scope_key_moves_with_every_triple_field() -> None:
    keys = {
        scope_key(TRIPLE),
        scope_key(TRIPLE.model_copy(update={"code_sha": "dist-0.48.1"})),
        scope_key(TRIPLE.model_copy(update={"bundle_version": "bundle-a-v1.0.1"})),
        scope_key(TRIPLE.model_copy(update={"pipeline_version": "pipe-v2"})),
    }
    assert len(keys) == 4
    assert all(re.fullmatch(r"[0-9a-f]{16}", k) for k in keys)


# ---------------------------------------------------------------------------
# ProtectedTargets.covers
# ---------------------------------------------------------------------------


def test_protection_is_empty_by_default_and_covers_by_prefix_or_field() -> None:
    assert ProtectedTargets().is_empty
    assert not ProtectedTargets().covers("reg:1", {"master_type"})
    guard = ProtectedTargets(id_prefixes=("reg:",), fields_present=("master_type",))
    assert guard.covers("reg:1")
    assert guard.covers("e1", {"name", "master_type"})
    assert not guard.covers("e1", {"name"})


# ---------------------------------------------------------------------------
# Typed errors
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "exc",
    [SidecarMissing(KEY, "decision", "L1"), SidecarCorrupt(KEY, "decision", "L1"),
     ReplaceRetryExhausted("doc-1", 5), UnknownFormatVersion(2, 1)],
    ids=lambda e: type(e).__name__,
)
def test_typed_errors_carry_their_fields_and_pickle(exc: Exception) -> None:
    assert isinstance(exc, KGSpinInterfaceError)
    clone = pickle.loads(pickle.dumps(exc))
    assert type(clone) is type(exc) and str(clone) == str(exc)
    assert vars(clone) == vars(exc)


def test_sidecar_errors_name_key_kind_row() -> None:
    exc = SidecarCorrupt(KEY, "chunk_map", "doc-1::CH::0")
    assert (exc.key, exc.kind, exc.row_id) == (KEY, "chunk_map", "doc-1::CH::0")
    assert "corrupt" in str(exc) and "missing" in str(SidecarMissing(KEY, "k", "r"))


# ---------------------------------------------------------------------------
# The in-memory fake implements the port's semantics
# ---------------------------------------------------------------------------


def _graph(*entity_ids: str, rels: tuple[str, ...] = ("r1",), **entity_over) -> GraphWithProvenance:
    return GraphWithProvenance(
        entities=tuple(
            Entity(entity_id=e, entity_type="type_a", name=e, **entity_over) for e in entity_ids
        ),
        relationships=tuple(
            RelationshipDetail(
                rel_id=r, subject_id="e1", predicate="p", object_id="e2",
                provenance=EvidenceProvenance(
                    source_span=SourceSpan(char_start=0, char_end=10),
                    source_sentence="s", source_doc_id="doc-1",
                ),
            )
            for r in rels
        ),
        provenance_triple=TRIPLE,
    )


def _doc_links() -> tuple[SourceLink, ...]:
    return (
        _link("L-rel"),
        _link("L-e1", target_kind="entity", target_id="e1", link_class="source_text",
              decision=None, span_basis="endpoint_of_relationship"),
        _link("L-e2", target_kind="entity", target_id="e2", link_class="source_text",
              decision=None, span_basis="unplaced", char_start=None, char_end=None,
              chunk_id=UNPLACED.chunk_id),
    )


def test_replace_writes_and_reads_back() -> None:
    store = InMemorySourceLinkStore()
    result = store.replace_document(
        "doc-1", SCOPE, _graph("e1", "e2"), _doc_links(), (_chunk(), UNPLACED), ProtectedTargets()
    )
    assert result == ReplaceDocumentResult(
        links_written=3, links_deleted=0, chunks_written=2, chunks_deleted=0,
        targets_deleted=0, attempts=1,
    )
    assert [link.link_id for link in store.links_for_document("doc-1")] == ["L-e1", "L-e2", "L-rel"]
    assert store.chunks["doc-1::CH::0"].link_count == 2
    assert store.chunks[UNPLACED.chunk_id].link_count == 1
    got = store.links_for_targets(frozenset({"e1", "r1"}))
    assert {link.link_id for link in got} == {"L-e1", "L-rel"}
    entities = store.links_for_targets(frozenset({"e1", "r1"}), "entity")
    assert [link.link_id for link in entities] == ["L-e1"]


def test_replace_again_that_strands_live_endpoints_is_refused() -> None:
    # 0.51.0 (review F9): the fake refuses what the adapter refuses. Keeping only the
    # relationship link would cascade e1 and e2, which r1 still names.
    store = InMemorySourceLinkStore()
    store.replace_document(
        "doc-1", SCOPE, _graph("e1", "e2"), _doc_links(), (_chunk(), UNPLACED), ProtectedTargets()
    )
    before = (dict(store.links), dict(store.chunks), dict(store.targets))
    with pytest.raises(ValueError, match="live relationship"):
        store.replace_document(
            "doc-1", SCOPE, _graph(), (_link("L-rel"),), (_chunk(),), ProtectedTargets()
        )
    assert (store.links, store.chunks, store.targets) == before


def test_protected_targets_are_never_deleted() -> None:
    store = InMemorySourceLinkStore()
    store.replace_document(
        "doc-1", SCOPE, _graph("reg:e1", "e2", rels=()),
        (_link("L-a", target_kind="entity", target_id="reg:e1", link_class="source_text",
               decision=None),
         _link("L-b", target_kind="entity", target_id="e2", link_class="source_text",
               decision=None)),
        (_chunk(),), ProtectedTargets(),
    )
    result = store.replace_document(
        "doc-1", SCOPE, _graph(rels=()), (), (), ProtectedTargets(id_prefixes=("reg:",))
    )
    assert result.targets_deleted == 1
    assert ("entity", "reg:e1") in store.targets
    assert ("entity", "e2") not in store.targets


def test_protection_by_field_present() -> None:
    store = InMemorySourceLinkStore()
    store.replace_document(
        "doc-1", SCOPE, _graph("e1", rels=(), metadata={"registry_ref": "x"}),
        (_link("L-a", target_kind="entity", target_id="e1", link_class="source_text",
               decision=None),),
        (_chunk(),), ProtectedTargets(),
    )
    result = store.replace_document(
        "doc-1", SCOPE, _graph(rels=()), (), (), ProtectedTargets(fields_present=("registry_ref",))
    )
    assert result.targets_deleted == 0 and ("entity", "e1") in store.targets


def test_scopes_own_separate_links() -> None:
    store = InMemorySourceLinkStore()
    store.replace_document(
        "doc-1", SCOPE, _graph(), (_link("L-1"),), (_chunk(),), ProtectedTargets()
    )
    store.replace_document(
        "doc-1", OTHER_SCOPE, _graph(), (_link("L-2", scope=OTHER_SCOPE),), (), ProtectedTargets()
    )
    store.replace_document("doc-1", SCOPE, _graph(), (), (), ProtectedTargets())
    assert [link.link_id for link in store.links_for_document("doc-1")] == ["L-2"]
    assert store.links_for_document("doc-1", SCOPE) == ()
    # The chunk survives: the other scope's link still names it.
    assert store.chunks["doc-1::CH::0"].link_count == 1


@pytest.mark.parametrize(
    "links, chunks, match",
    [
        ((_link("L"), _link("L")), (_chunk(),), "duplicate"),
        ((_link(doc_id="doc-2"),), (_chunk(),), "not in document"),
        ((_link(scope=OTHER_SCOPE),), (_chunk(),), "not in document"),
        ((_link(),), (_chunk(doc_id="doc-2"),), "not in document"),
        ((_link(chunk_id="nowhere"),), (_chunk(),), "unknown chunk"),
    ],
)
def test_fake_refuses_inconsistent_replaces(links, chunks, match) -> None:
    with pytest.raises(ValueError, match=match):
        InMemorySourceLinkStore().replace_document(
            "doc-1", SCOPE, _graph(), links, chunks, ProtectedTargets()
        )


def test_links_moved_by_and_documents_metadata() -> None:
    store = InMemorySourceLinkStore()
    store.replace_document(
        "doc-1", SCOPE, _graph("e1", "e2"), _doc_links(), (_chunk(), UNPLACED), ProtectedTargets()
    )
    store.set_reads("L-rel", frozenset({"relationships.p.cues"}))
    assert store.links_moved_by(frozenset({"relationships.p.cues", "x"}), SCOPE) == {"L-rel"}
    assert store.links_moved_by(frozenset({"relationships.p.cues"}), OTHER_SCOPE) == frozenset()
    meta = SourceDocumentMetadata(doc_id="doc-1", metadata_basis="prefix_fallback")
    store.put_document_metadata(meta)
    assert store.documents_metadata(frozenset({"doc-1", "doc-9"})) == {"doc-1": meta}


# ---------------------------------------------------------------------------
# Domain lint — the new module, no exemption
# ---------------------------------------------------------------------------

_SL_MODELS = [
    PayloadRef, LinkDecision, LinkScope, SourceLink, Chunk, ProtectedTargets,
    SourceDocumentMetadata, ReplaceDocumentResult,
]
_DOMAIN_IDENTIFIER_FIELD_NAMES = {"ticker", "cik", "sic", "nct_id", "lei", "isin", "cusip"}
_DOMAIN_WORDS = re.compile(
    r"\b(ticker|cik|sic|nct_id|lei|isin|cusip|sec|edgar|10-k|nvidia|apple|pfizer|"
    r"johnson|clinical|trial|drug|pharma|company|companies|person|filing)\b",
    re.IGNORECASE,
)
_RAW_QUERY_NAME_TOKENS = ("query", "raw", "where", "expr", "clause", "sql", "dsl", "statement")


@pytest.mark.parametrize("model", _SL_MODELS, ids=lambda m: m.__name__)
def test_no_domain_identifier_or_raw_query_field(model: type[BaseModel]) -> None:
    assert not _DOMAIN_IDENTIFIER_FIELD_NAMES & set(model.model_fields)
    for name in model.model_fields:
        for token in _RAW_QUERY_NAME_TOKENS:
            assert token not in name.lower(), f"{model.__name__}.{name} ~ {token}"


def test_module_source_carries_no_domain_words() -> None:
    src = Path(inspect.getfile(sl_module)).read_text()
    hits = sorted({m.group(0) for m in _DOMAIN_WORDS.finditer(src)})
    assert not hits, f"source_links.py carries domain vocabulary: {hits}"


def test_source_class_is_an_open_string() -> None:
    assert typing.get_type_hints(SourceDocumentMetadata)["source_class"] == str | None
    assert SourceDocumentMetadata(doc_id="d", source_class="anything-the-caller-says",
                            metadata_basis="ingest_record").source_class
