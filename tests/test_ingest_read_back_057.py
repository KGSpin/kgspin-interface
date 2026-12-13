"""0.57.0 — ingest-then-read (LOREM-TESTING-AUDIT-20261103 T2 / T-b).

Covers: the fake's entity reads (``get_entity``, ``neighbors``, ``neighborhood_subgraph``,
``iter_entities``); the shared behavioural contract that every row ``ingest_extract`` writes, in
every binding state, reads back as a valid ``Entity`` whose ``identity_status`` matches its
``binding_state`` (``INGEST_READ_BACK_CASES``), and that the contract catches a written row the
read would reject;
``Entity.binding_master_version``; ``IngestResult.binding_service_hash``; the byte-equal 0.56.0
payloads; and the drift kit against the 0.56.0 field sets.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from kgspin_interface.graph_store import Entity, GraphQuery, NeighborhoodQuery
from kgspin_interface.ingest import IngestRefusalReason, IngestRefused, IngestResult
from kgspin_interface.master_binding import (
    BINDING_STATES,
    ProvisionalKey,
    provisional_id,
    provisional_local_id,
)
from kgspin_interface.master_contract import (
    MASTER_CONTRACT_DIGEST,
    describe_master_contract_drift,
    master_contract_field_sets,
)
from kgspin_interface.testing import (
    _PRE_057_PAYLOADS,
    FIXTURE_AMBIGUOUS,
    FIXTURE_BIND_MASTER_VERSION,
    FIXTURE_BINDING_SERVICE_HASH,
    FIXTURE_MASTER_ID,
    FIXTURE_OUT_OF_COVERAGE,
    INGEST_READ_BACK_CASES,
    FixtureBinder,
    FixtureChunker,
    IngestReadBackCase,
    InMemoryIngest,
    assert_master_contract,
    fixture_extract_document,
    fixture_ingest_request,
    fixture_master_set,
    round_trip_pre_056_payloads,
    round_trip_pre_057_payloads,
)

DEST = "fake/fake"
V = FIXTURE_BIND_MASTER_VERSION
_PIN_056 = Path(__file__).parent / "fixtures" / "master-contract-field-sets-0.56.0.json"
_EVERY_STATE = {"obj-0001": FIXTURE_AMBIGUOUS, "obj-0002": FIXTURE_MASTER_ID,
                "obj-0003": FIXTURE_OUT_OF_COVERAGE}


def _store(binder: Any = None, store_type: type[InMemoryIngest] = InMemoryIngest
           ) -> InMemoryIngest:
    store = store_type(DEST, chunker=FixtureChunker(), binder=binder)
    store.ingest_master(fixture_master_set(), DEST)
    return store


def _run(case: IngestReadBackCase, store_type: type[InMemoryIngest] = InMemoryIngest
         ) -> tuple[InMemoryIngest, IngestResult]:
    store = _store(case.binder(), store_type)
    return store, case.run(store, DEST)


# --- the shared behavioural contract ---------------------------------------------------------


@pytest.mark.parametrize("case", INGEST_READ_BACK_CASES, ids=lambda c: c.name)
def test_every_row_ingest_writes_reads_back_as_entity(case: IngestReadBackCase) -> None:
    store, result = _run(case)
    assert case.check(store, result) == []


def test_the_cases_cover_every_binding_state_and_basis() -> None:
    states = {s for case in INGEST_READ_BACK_CASES if case.assignments
              for s in map(_summary_state, case.assignments.values())}
    assert states == set(BINDING_STATES)  # bound, ambiguous, no_match, out_of_coverage
    bases = set()
    for case in INGEST_READ_BACK_CASES:
        _, result = _run(case)
        bases.add(result.binding_basis)
    assert bases == {"ingest", "extract", "none"}
    assert {c.action for c in INGEST_READ_BACK_CASES} == {"ingest", "rebind"}


def _summary_state(value: str | None) -> str:
    return {None: "unmastered:no_match", FIXTURE_AMBIGUOUS: "ambiguous",
            FIXTURE_OUT_OF_COVERAGE: "unmastered:out_of_coverage"}.get(value, "bound")


def test_every_state_reads_back_with_its_identity_status() -> None:
    store, _ = _run(INGEST_READ_BACK_CASES[0])
    got = {eid: (store.get_entity(eid).binding_state, store.get_entity(eid).identity_status)
           for eid in ("obj-0001", "obj-0002", "obj-0003")}
    assert got == {"obj-0001": ("ambiguous", "provisional"),
                   "obj-0002": ("bound:identity_key", "mastered"),
                   "obj-0003": ("unmastered:out_of_coverage", "provisional")}
    assert {store.get_entity(e).binding_master_version for e in got} == {V}


class _UnstampedIngest(InMemoryIngest):
    """The T2 defect: the ingest-time binding is linked but never written onto the rows."""

    @staticmethod
    def _bound_rows(entities: Any, of_record: Any, master_version: str, doc_id: str) -> Any:
        return tuple(entities)


def test_the_contract_catches_rows_written_without_their_binding() -> None:
    store, result = _run(INGEST_READ_BACK_CASES[0], _UnstampedIngest)
    problems = INGEST_READ_BACK_CASES[0].check(store, result)
    assert len(problems) == 3 and all("want ('" in p for p in problems)


def test_the_contract_catches_the_bug_818_row_shape() -> None:
    """A row with ``binding_state`` but no ``identity_status``: its read raises, and the check
    reports it instead of crashing (the adapter's entity_from_row raises the same error)."""
    case = INGEST_READ_BACK_CASES[0]
    store, result = _run(case)
    store.targets[("entity", "obj-0002")]["identity_status"] = None
    problems = case.check(store, result)
    assert any(p.startswith("get_entity('obj-0002') raised") and "mastered" in p
               for p in problems)
    assert any(p.startswith("an entity read raised") for p in problems)


def test_the_contract_catches_a_read_path_that_disagrees_with_get_entity() -> None:
    class _StaleScan(InMemoryIngest):
        def iter_entities(self, q: Any = None, *, page_size: int | None = None) -> Any:
            for page in super().iter_entities(q, page_size=page_size):
                yield tuple(e.model_copy(update={"binding_master_version": None,
                                                 "binding_state": None,
                                                 "identity_status": None}) for e in page)

    store, result = _run(INGEST_READ_BACK_CASES[0], _StaleScan)
    problems = INGEST_READ_BACK_CASES[0].check(store, result)
    assert problems and all(p.startswith("iter_entities returns") for p in problems)


def test_the_contract_checks_the_basis() -> None:
    case = IngestReadBackCase("probe", extract="bound")
    store, result = _run(case)
    wrong = result.model_copy(update={"binding_basis": "none", "bindings_by_state": {}})
    assert case.check(store, wrong)[0] == "binding_basis 'none', want 'extract'"


# --- the fake's write side (as the adapter) ---------------------------------------------------


def test_an_ingest_binding_refuses_a_row_the_read_would_reject() -> None:
    """A provisional (``prov:``) node bound to a master: refused ``contract_violation`` before
    any row is written, never written and left to fail on read."""
    key = ProvisionalKey(raw_name="example org", discriminator="doc-0001",
                         discriminator_rule="source_document")
    pid = provisional_id("ORGANIZATION", key)
    doc = fixture_extract_document()
    entities = tuple(e.model_copy(update={"entity_id": pid, "authority": "prov",
                                          "local_id": provisional_local_id(pid)})
                     if e.entity_id == "obj-0002" else e for e in doc.entities)
    rels = tuple(r.model_copy(update={k: pid for k in ("subject_id", "object_id")
                                      if getattr(r, k) == "obj-0002"})
                 for r in doc.relationships)
    doc = doc.model_copy(update={"entities": entities, "relationships": rels})
    store = _store(FixtureBinder({pid: FIXTURE_MASTER_ID}))
    before = (dict(store.targets), dict(store.links), dict(store.chunks))
    with pytest.raises(IngestRefused) as caught:
        store.ingest_extract(fixture_ingest_request(DEST, doc, bind_master_version=V))
    assert caught.value.reason is IngestRefusalReason.CONTRACT_VIOLATION
    assert "never presented as mastered" in str(caught.value)
    assert (dict(store.targets), dict(store.links), dict(store.chunks)) == before
    assert store.ingest_refusals()["contract_violation"] == 1


def test_an_entity_the_binder_left_out_carries_no_binding() -> None:
    """Under an ingest basis the ingest-time binding wins: an entity with no record of this
    ingest carries no binding, even one the extract stamped."""
    doc = fixture_extract_document()
    stamped = tuple(e.model_copy(update={"binding_state": "ambiguous",
                                         "identity_status": "provisional"})
                    if e.entity_id == "obj-0001" else e for e in doc.entities)
    doc = doc.model_copy(update={"entities": stamped})
    store = _store(FixtureBinder())  # binds obj-0002 only
    store.ingest_extract(fixture_ingest_request(DEST, doc, bind_master_version=V))
    left = store.get_entity("obj-0001")
    assert (left.binding_state, left.identity_status, left.binding_master_version) == (
        None, None, None)
    assert store.get_entity("obj-0002").binding_master_version == V


def test_an_extract_basis_row_is_the_extract_s_own() -> None:
    doc = fixture_extract_document(bound=True)
    store = _store()
    store.ingest_extract(fixture_ingest_request(DEST, doc))
    for entity in doc.entities:
        assert store.get_entity(entity.entity_id) == entity


def test_a_rebind_rewrites_the_rows_to_the_new_bindings() -> None:
    store = _store(FixtureBinder({"obj-0001": None, "obj-0002": None, "obj-0003": None}))
    request = fixture_ingest_request(DEST, bind_master_version=V)
    store.ingest_extract(request)
    assert store.get_entity("obj-0002").binding_state == "unmastered:no_match"
    store.binder = FixtureBinder(_EVERY_STATE)
    store.rebind_document("doc-0001", request.scope, master_version=V)
    assert store.get_entity("obj-0002").binding_state == "bound:identity_key"
    assert store.get_entity("obj-0002").identity_status == "mastered"


# --- the fake's reads ------------------------------------------------------------------------


def test_reads_of_an_absent_entity() -> None:
    store = _store()
    assert store.get_entity("obj-9999") is None
    assert store.neighbors("obj-9999", 2).entities == ()
    view = store.neighborhood_subgraph(NeighborhoodQuery(seed_ids=()))
    assert view.entities == () and view.complete


def test_neighbors_walks_hops() -> None:
    store, _ = _run(INGEST_READ_BACK_CASES[0])
    one = store.neighbors("obj-0001", 1)
    assert [e.entity_id for e in one.entities] == ["obj-0001", "obj-0002"]
    assert [r.rel_id for r in one.relationships] == ["rel-0001"]
    assert one.relationships[0].source_doc_id == "doc-0001"
    two = store.neighbors("obj-0001", 2)
    assert [e.entity_id for e in two.entities] == ["obj-0001", "obj-0002", "obj-0003"]
    assert len(two.relationships) == 2


def test_neighborhood_subgraph_declares_what_it_withheld() -> None:
    store, _ = _run(INGEST_READ_BACK_CASES[0])
    cut = store.neighborhood_subgraph(NeighborhoodQuery(seed_ids=("obj-0001",), hops=1))
    assert [e.entity_id for e in cut.entities] == ["obj-0001", "obj-0002"]
    assert (cut.hops_traversed, cut.nodes_beyond_hops, cut.complete) == (1, 1, False)
    budget = store.neighborhood_subgraph(NeighborhoodQuery(seed_ids=("obj-0001",), hops=2,
                                                           node_budget=2))
    assert (budget.nodes_beyond_budget, budget.complete) == (1, False)
    whole = store.neighborhood_subgraph(NeighborhoodQuery(seed_ids=("obj-0002",), hops=2))
    assert whole.complete and len(whole.entities) == 3 and whole.hops_traversed == 1
    no_located = store.neighborhood_subgraph(NeighborhoodQuery(
        seed_ids=("obj-0002",), exclude_predicates=("located_in",)))
    assert [e.entity_id for e in no_located.entities] == ["obj-0002", "obj-0001"]


def test_iter_entities_pages_every_row_in_id_order() -> None:
    store, _ = _run(INGEST_READ_BACK_CASES[0])
    pages = list(store.iter_entities(page_size=3))
    assert [len(p) for p in pages] == [3, 1]
    assert [e.entity_id for p in pages for e in p] == [
        FIXTURE_MASTER_ID, "obj-0001", "obj-0002", "obj-0003"]
    people = [e.entity_id for p in store.iter_entities(GraphQuery(node_types=("PERSON",)))
              for e in p]
    assert people == ["obj-0001"]


# --- Entity.binding_master_version ------------------------------------------------------------


def _bound_entity(**update: Any) -> dict[str, Any]:
    return {"entity_id": "obj-0002", "entity_type": "ORGANIZATION", "name": "Example Org",
            "binding_state": "bound:identity_key", "identity_status": "mastered", **update}


def test_binding_master_version_round_trips_and_is_omitted_while_none() -> None:
    entity = Entity(**_bound_entity(binding_master_version=V))
    assert json.loads(entity.model_dump_json())["binding_master_version"] == V
    assert Entity.model_validate_json(entity.model_dump_json()) == entity
    assert "binding_master_version" not in Entity(**_bound_entity()).model_dump()
    assert "binding_master_version" not in Entity(**_bound_entity()).model_dump_json()


@pytest.mark.parametrize("bad", ["@current", V[:12], V.upper(), ""])
def test_binding_master_version_must_be_a_snapshot_id(bad: str) -> None:
    with pytest.raises(ValidationError, match="binding_master_version"):
        Entity(**_bound_entity(binding_master_version=bad))


def test_binding_master_version_needs_a_binding_state() -> None:
    with pytest.raises(ValidationError, match="only beside binding_state"):
        Entity(entity_id="x", entity_type="T", name="n", binding_master_version=V)


# --- IngestResult.binding_service_hash --------------------------------------------------------


def test_the_fake_reports_the_binders_binding_service_hash() -> None:
    store = _store(FixtureBinder(binding_service_hash=FIXTURE_BINDING_SERVICE_HASH))
    result = store.ingest_extract(fixture_ingest_request(DEST, bind_master_version=V))
    assert (result.bound_with, result.binding_service_hash) == (V, FIXTURE_BINDING_SERVICE_HASH)
    assert json.loads(result.model_dump_json())["binding_service_hash"] == (
        FIXTURE_BINDING_SERVICE_HASH)


def test_no_hash_from_the_binder_or_no_ingest_binding_means_none_omitted() -> None:
    store = _store(FixtureBinder())
    result = store.ingest_extract(fixture_ingest_request(DEST, bind_master_version=V))
    assert result.binding_service_hash is None
    assert "binding_service_hash" not in result.model_dump_json()
    store = _store(FixtureBinder(binding_service_hash=FIXTURE_BINDING_SERVICE_HASH))
    extract = store.ingest_extract(fixture_ingest_request(DEST))  # no ingest-time binding
    assert extract.binding_service_hash is None


def _result(**update: Any) -> dict[str, Any]:
    store = _store(FixtureBinder())
    base = store.ingest_extract(fixture_ingest_request(DEST, bind_master_version=V))
    return {**base.model_dump(), **update}


def test_binding_service_hash_is_set_only_beside_bound_with() -> None:
    with pytest.raises(ValidationError, match="only beside bound_with"):
        IngestResult.model_validate(_result(binding_basis="extract", bound_with=None,
                                            bindings_by_state={"linked": {"bound": 1}},
                                            binding_service_hash=FIXTURE_BINDING_SERVICE_HASH))
    ok = IngestResult.model_validate(_result(binding_service_hash=FIXTURE_BINDING_SERVICE_HASH))
    assert ok.binding_service_hash == FIXTURE_BINDING_SERVICE_HASH


@pytest.mark.parametrize("bad", ["b" * 63, "B" * 64, "g" * 64, "", "sha256:" + "b" * 64])
def test_binding_service_hash_is_64_lowercase_hex(bad: str) -> None:
    with pytest.raises(ValidationError, match="64 lowercase hex"):
        IngestResult.model_validate(_result(binding_service_hash=bad))


# --- backward compatibility and drift ---------------------------------------------------------


def test_frozen_0560_payloads_redump_byte_equal() -> None:
    results = round_trip_pre_057_payloads()
    assert [name for name, ok in results if not ok] == []
    assert len(results) == len(round_trip_pre_056_payloads()) + 3
    assert {"IngestRequest@0.56.0", "IngestResult@0.56.0", "Entity@0.56.0"} <= {
        n for n, _ in results}
    result = IngestResult.model_validate_json(_PRE_057_PAYLOADS["IngestResult"])
    assert result.binding_basis == "ingest" and result.binding_service_hash is None
    entity = Entity.model_validate_json(_PRE_057_PAYLOADS["Entity"])
    assert entity.binding_master_version is None


def _since_0571() -> set[str]:
    """0.58.0: the drift lines a 0.57.1 pin sees (master-growth additions)."""
    pin = json.loads((Path(__file__).parent / "fixtures" /
                      "master-contract-field-sets-0.57.1.json").read_text())
    return set(describe_master_contract_drift(pin)[1:])


def test_drift_against_0560_names_exactly_the_added_fields() -> None:
    pinned = json.loads(_PIN_056.read_text())
    assert pinned["interface_version"] == "0.56.0"
    assert pinned["digest"] == "8db6bb34b7c8282f946ae1303534af25478c6217deffd646d681dac7f97573c6"
    lines = describe_master_contract_drift(pinned["field_sets"])
    assert lines[0].startswith("master contract drift")
    # 0.58.0 adds the growth fields and models on top (pinned against 0.57.1 in
    # tests/test_master_growth_058.py)
    assert sorted(lines[1:]) == sorted({
        "Entity: added model (fields ['binding_master_version'])",
        "IngestResult: added binding_service_hash",
    } | _since_0571())
    assert describe_master_contract_drift(pinned["digest"])  # a digest pin also fails
    with pytest.raises(AssertionError, match="binding_service_hash"):
        assert_master_contract(pinned["field_sets"])
    assert pinned["digest"] != MASTER_CONTRACT_DIGEST
    # every 0.56.0 model other than IngestResult (and, 0.58.0, the models growth extends) is
    # unchanged, field for field
    now = master_contract_field_sets()
    moved = {"IngestResult", "IngestRequest", "MasterBinding", "MasterAliasChange"}
    assert {k: v for k, v in pinned["field_sets"].items() if k not in moved} == {
        k: v for k, v in now.items() if k in pinned["field_sets"] and k not in moved}


def test_carriers_list_only_the_master_fields() -> None:
    sets = master_contract_field_sets(["Entity", "IngestResult"])
    assert sets["Entity"]["fields"] == ["binding_master_version"]
    assert "binding_service_hash" in sets["IngestResult"]["fields"]


def test_exports() -> None:
    import kgspin_interface
    import kgspin_interface.testing as testing

    assert kgspin_interface.__version__ == "0.59.1"
    for name in ("INGEST_READ_BACK_CASES", "IngestReadBackCase", "FIXTURE_AMBIGUOUS",
                 "FIXTURE_OUT_OF_COVERAGE", "FIXTURE_BINDING_SERVICE_HASH",
                 "round_trip_pre_057_payloads"):
        assert name in testing.__all__
