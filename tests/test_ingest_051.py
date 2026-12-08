"""0.51.0 — the ingest contract: types, refusals, the fake, the shared helpers."""

from __future__ import annotations

import inspect
import pickle
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from kgspin_interface import ingest as ingest_module
from kgspin_interface.graph_store import Entity, GraphWithProvenance, RelationshipDetail
from kgspin_interface.ingest import (
    INGEST_REFUSAL_REASONS,
    BindingUnresolvable,
    ChunkMap,
    ExtractDocument,
    IngestRefusalReason,
    IngestRefused,
    IngestStore,
    KindEntry,
    MasterSet,
    chunk_map_fingerprint,
    is_protected,
    kind_of,
    load_extract_document,
    resolve_chunk_map,
    sidecar_kinds,
    text_digest,
)
from kgspin_interface.source_links import (
    Chunk,
    LinkScope,
    ProtectedTargets,
    SourceLink,
    present_fields,
)
from kgspin_interface.testing import (
    FIXTURE_CHUNK_SPANS,
    FIXTURE_MASTER_ID,
    INGEST_BINDER_STATES,
    INGEST_REFUSAL_CASES,
    INGEST_STORE_STATES,
    FixtureBinder,
    FixtureChunker,
    InMemoryIngest,
    InMemorySourceLinkStore,
    fixture_extract_document,
    fixture_ingest_request,
    fixture_master_set,
    fixture_triple,
)

DEST = "fake/fake"


def _ready(state: str = "ready") -> InMemoryIngest:
    # 0.56.0: the binder_* states are "ready" with the fixture binder absent or misbehaving
    mode = INGEST_BINDER_STATES.get(state, "normal")
    ready_like = state in ("ready", "no_chunker") or state in INGEST_BINDER_STATES
    store = InMemoryIngest(DEST, chunker=None if state == "no_chunker" else FixtureChunker(),
                           state="ready" if ready_like else state,
                           binder=FixtureBinder(mode=mode) if mode is not None else None)
    if ready_like:
        store.ingest_master(fixture_master_set(), DEST)
    return store


# --- the shared refusal cases (review F9: the adapter runs the same table) -------------------


def test_every_reason_has_a_case_and_every_case_a_known_state() -> None:
    assert {c.reason for c in INGEST_REFUSAL_CASES} == set(INGEST_REFUSAL_REASONS)
    assert {c.store_state for c in INGEST_REFUSAL_CASES} <= set(INGEST_STORE_STATES)


@pytest.mark.parametrize("case", INGEST_REFUSAL_CASES, ids=lambda c: c.name)
def test_the_fake_refuses_each_case_and_writes_nothing(case) -> None:
    store = _ready(case.store_state)
    before = (dict(store.links), dict(store.chunks), dict(store.targets))
    request = case.edit(fixture_ingest_request(DEST))
    with pytest.raises(IngestRefused) as caught:
        case.run(store, request)
    assert caught.value.reason == case.reason
    assert (store.links, store.chunks, store.targets) == before
    assert store.ingest_refusals()[case.reason] == 1
    assert sum(store.ingest_refusals().values()) == 1


def test_the_fake_is_an_ingest_store() -> None:
    assert isinstance(InMemoryIngest(), IngestStore)


# --- idempotency and the cascade -------------------------------------------------------------


def test_ingest_twice_is_a_no_op() -> None:
    store = _ready()
    request = fixture_ingest_request(DEST, fixture_extract_document(bound=True))
    first = store.ingest_extract(request)
    state = (dict(store.links), dict(store.chunks), dict(store.targets))
    second = store.ingest_extract(request)
    assert (store.links, store.chunks, store.targets) == state
    assert second.links_removed == 0 and second.targets_deleted == 0
    assert second.links_written == first.links_written
    assert first.chunk_map_basis == "recomputed"


def test_a_master_is_never_cascaded() -> None:
    store = _ready()
    store.ingest_extract(fixture_ingest_request(DEST, fixture_extract_document(bound=True)))
    empty = fixture_extract_document().model_copy(
        update={"entities": (), "relationships": (), "decisions": {}, "bindings": {}})
    result = store.ingest_extract(fixture_ingest_request(DEST, empty))
    assert result.targets_deleted == 5  # 3 entities + 2 relationships; the master is kept
    assert ("entity", FIXTURE_MASTER_ID) in store.targets


def test_the_admit_filter_is_declared_on_every_result() -> None:
    from kgspin_interface.graph_store import Entity

    doc = fixture_extract_document()
    doc = doc.model_copy(update={"entities": (*doc.entities, Entity(
        entity_id="obj-lone", entity_type="T", name="Lone"))})
    off = _ready().ingest_extract(fixture_ingest_request(DEST, doc))
    assert (off.admit_mention_only, off.entities_not_admitted) == (False, 1)
    store = InMemoryIngest(DEST, chunker=FixtureChunker(), admit_mention_only=True)
    store.ingest_master(fixture_master_set(), DEST)
    on = store.ingest_extract(fixture_ingest_request(DEST, doc))
    assert (on.admit_mention_only, on.entities_not_admitted) == (True, 0)
    assert ("entity", "obj-lone") in store.targets


def test_the_emitted_map_is_used_when_there_is_no_chunker() -> None:
    store = _ready("no_chunker")
    result = store.ingest_extract(fixture_ingest_request(DEST))
    assert result.chunk_map_basis == "emitted"


def test_ingest_master_is_idempotent_and_refuses_a_flipped_kind() -> None:
    store = _ready()
    again = store.ingest_master(fixture_master_set(), DEST)
    assert again.registry_written is False
    with pytest.raises(IngestRefused) as caught:
        store.ingest_master(fixture_master_set(is_protected=False), DEST)
    assert caught.value.reason == "contract_violation"


# --- the contract types ----------------------------------------------------------------------


def test_sidecar_kinds_are_derived_from_the_contract() -> None:
    assert sidecar_kinds() == {
        "decision-record": "derived",
        "document-text": "derived",
        "extract-document": "source",
        "growth-decision": "derived",
        "master-set": "source",
        "master_binding": "derived",
        "replace-input": "source",
    }


def test_the_module_never_enumerates_sidecar_kinds_by_hand() -> None:
    src = Path(inspect.getfile(ingest_module)).read_text()
    # Each kind literal is written exactly once, at its declaration.
    for kind in sidecar_kinds():
        assert len(re.findall(rf'"{re.escape(kind)}"', src)) == 1, kind


def test_chunk_map_checks_its_own_fingerprint() -> None:
    digest = text_digest("abc")
    good = ChunkMap.of("fp", digest, [(0, 3)])
    assert good.fingerprint == chunk_map_fingerprint("fp", digest, ((0, 3),))
    with pytest.raises(ValidationError):
        ChunkMap(chunker_fp="fp", text_digest=digest, spans=((0, 3),), fingerprint="x")


def test_resolve_chunk_map_rules() -> None:
    doc = fixture_extract_document()
    recomputed = ChunkMap.of("fixture-chunker-v1", text_digest(doc.text), FIXTURE_CHUNK_SPANS)
    assert resolve_chunk_map(doc, recomputed)[1] == "recomputed"
    assert resolve_chunk_map(doc, None)[1] == "emitted"
    other = doc.model_copy(update={"text": doc.text + " More."})
    with pytest.raises(IngestRefused) as caught:
        resolve_chunk_map(other, None)
    assert caught.value.reason == "chunk_map_mismatch"


def test_extract_document_references_must_resolve() -> None:
    doc = fixture_extract_document()
    data = doc.model_dump(mode="json")
    data["relationships"][0]["object_id"] = "obj-9999"
    with pytest.raises(IngestRefused) as caught:
        load_extract_document(data)
    assert caught.value.reason == "contract_violation"
    data = doc.model_dump(mode="json")
    data["schema_version"] = 99
    with pytest.raises(IngestRefused) as caught:
        load_extract_document(data)
    assert caught.value.reason == "contract_version_unknown"
    assert load_extract_document(doc.model_dump_json()) == doc


def test_master_set_entities_carry_its_kind() -> None:
    with pytest.raises(ValidationError):
        MasterSet(kind="k", source=fixture_triple(), entities=(
            Entity(entity_id="m", entity_type="T", name="M", master_type="other"),))


def test_refused_round_trips_through_pickle() -> None:
    exc = IngestRefused(IngestRefusalReason.CHUNK_MAP_ABSENT, "why", doc_id="d")
    back = pickle.loads(pickle.dumps(exc))
    assert (back.reason, back.detail, back.doc_id) == (exc.reason, "why", "d")


# --- the shared predicates (review W6/F3/F6) -------------------------------------------------


def test_is_protected_reads_the_registry_and_refuses_an_unknown_kind() -> None:
    registry = {"k": KindEntry(kind="k", is_protected=True, source="s"),
                "open": KindEntry(kind="open", is_protected=False, source="s")}
    assert is_protected(None, registry) is False
    assert is_protected("k", registry) is True
    assert is_protected("open", registry) is False
    with pytest.raises(IngestRefused) as caught:
        is_protected("nope", registry)
    assert caught.value.reason == "kind_unregistered"


def test_kind_of_is_the_top_level_field_only() -> None:
    assert kind_of({"master_type": "k"}) == "k"
    assert kind_of({"metadata": {"master_type": "k"}}) is None
    assert kind_of(Entity(entity_id="e", entity_type="T", name="E")) is None


def test_present_fields_counts_metadata_keys() -> None:
    assert present_fields({"a": 1, "b": None, "metadata": {"c": None}}) == {"a", "metadata", "c"}


@pytest.mark.parametrize("bad", ["metadata.identity", "master-type", "1x"])
def test_a_guard_field_must_be_a_plain_name(bad: str) -> None:
    with pytest.raises(ValidationError):
        ProtectedTargets(fields_present=(bad,))


# --- the source-link fake refuses what the adapter refuses (review F9) -----------------------


def _sl_input(link_target: str, rel: bool = True):
    triple = fixture_triple()
    scope = LinkScope(pipeline=triple.pipeline_version, family="f")
    ents = (Entity(entity_id="a", entity_type="T", name="A"),
            Entity(entity_id="b", entity_type="T", name="B"))
    rels = (RelationshipDetail(rel_id="r", subject_id="a", predicate="p", object_id="b"),) \
        if rel else ()
    graph = GraphWithProvenance(entities=ents, relationships=rels, provenance_triple=triple)
    chunk = Chunk(chunk_id="c", doc_id="d", ordinal=-1, chunker_fp="fp")
    link = SourceLink(link_id="l", target_kind="relationship" if rel else "entity",
                      target_id=link_target, chunk_id="c", doc_id="d", span_basis="unplaced",
                      scope=scope, link_class="source_text")
    return scope, graph, (link,), (chunk,)


def test_fake_refuses_a_link_to_a_target_with_no_row() -> None:
    store = InMemorySourceLinkStore()
    scope, graph, links, chunks = _sl_input("missing")
    with pytest.raises(ValueError, match="no row"):
        store.replace_document("d", scope, graph, links, chunks, ProtectedTargets())
    assert not store.targets and not store.links


def test_fake_refuses_a_cascade_that_strands_a_relationship_endpoint() -> None:
    store = InMemorySourceLinkStore()
    scope, graph, links, chunks = _sl_input("r")  # links the relationship, not its endpoints
    with pytest.raises(ValueError, match="live relationship"):
        store.replace_document("d", scope, graph, links, chunks, ProtectedTargets())
    assert not store.targets


# --- bindings_for_masters (0.52.0) ------------------------------------------------------------


def test_bindings_for_masters_resolves_master_to_bound_entities() -> None:
    store = _ready()
    for doc_id in ("doc-a", "doc-b"):
        store.ingest_extract(fixture_ingest_request(
            DEST, fixture_extract_document(doc_id, bound=True)))
    store.ingest_extract(fixture_ingest_request(DEST, fixture_extract_document("doc-c")))
    got = store.bindings_for_masters(frozenset({FIXTURE_MASTER_ID, "master-none"}))
    assert got == {FIXTURE_MASTER_ID: (("doc-a", "obj-0002"), ("doc-b", "obj-0002"))}
    assert store.bindings_for_masters(frozenset({"master-none"})) == {}


def test_bindings_for_masters_refuses_a_bind_link_with_no_record() -> None:
    store = _ready()
    store.ingest_extract(fixture_ingest_request(
        DEST, fixture_extract_document("doc-legacy", bound=True)))
    del store.sidecar["doc-legacy"]  # a bind link written before the ingest API
    with pytest.raises(BindingUnresolvable) as caught:
        store.bindings_for_masters(frozenset({FIXTURE_MASTER_ID}))
    assert len(caught.value.link_ids) == 1
    back = pickle.loads(pickle.dumps(caught.value))
    assert back.link_ids == caught.value.link_ids
