"""0.58.0: growth on the ingest shapes and in the fake.

The carrier fields (``master_growth``, ``growth_decision``, ``growth_by_step``,
``master_after``), the unchanged binding-conflict rule, the pre-0.58 round trip, and the fake's
grown path (``FixtureBinder`` + ``InMemoryIngest``).
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from kgspin_interface.hashing import sha256_hex
from kgspin_interface.ingest import (
    BindingRecord,
    IngestRefusalReason,
    IngestRefused,
    IngestRequest,
    IngestResult,
    check_request,
    growth_decision_binding_conflict,
    ingest_binding_conflict,
    sidecar_kinds,
)
from kgspin_interface.master_binding import MasterBinding, ProvisionalKey, raw_name_of
from kgspin_interface.testing import (
    FIXTURE_BIND_MASTER_VERSION,
    FIXTURE_MASTER_ID,
    GROWTH_CASES,
    FixtureBinder,
    FixtureChunker,
    GrowthCase,
    InMemoryIngest,
    fixture_growth_decision,
    fixture_growth_declarations,
    fixture_growth_document,
    fixture_ingest_request,
    fixture_master_state,
    round_trip_pre_057_payloads,
    round_trip_pre_058_payloads,
)

DEST = "fake/fake"


def _binding(decision: Any, **changes: Any) -> MasterBinding:
    common: dict[str, Any] = {"reason": "r", "policy_version": "p1", "coverage_version": "c1",
                              "snapshot_version": "s1",
                              "master_version": FIXTURE_BIND_MASTER_VERSION}
    if decision.state == "bound":
        common.update(state="bound", master_id=decision.resulting_id, rule=decision.rule)
    else:
        common.update(state=decision.state, provisional=ProvisionalKey(
            raw_name=raw_name_of(decision.name), discriminator=decision.doc_id,
            discriminator_rule="source_document"))
        if decision.state == "ambiguous":
            from kgspin_interface.master_binding import BindingCandidate

            common["candidates_on_refusal"] = (BindingCandidate(
                master_id=FIXTURE_MASTER_ID, rule="fuzzy_alias", key=decision.name),)
    common.update(changes)
    return MasterBinding(**common)


def _store(binder: Any, case: GrowthCase | None = None) -> InMemoryIngest:
    store = InMemoryIngest(DEST, chunker=FixtureChunker(), binder=binder)
    store.ingest_master((case or GROWTH_CASES[0]).master_set(), DEST)
    return store


def _request(doc: Any, growth: str | None = "on") -> IngestRequest:
    request = fixture_ingest_request(DEST, doc, bind_master_version=FIXTURE_BIND_MASTER_VERSION)
    return IngestRequest.model_validate({**request.model_dump(), "master_growth": growth})


# --- carrier fields --------------------------------------------------------------------------


def test_growth_requires_bind_master_version() -> None:
    plain = fixture_ingest_request(DEST)
    with pytest.raises(ValidationError, match="needs bind_master_version"):
        IngestRequest.model_validate({**plain.model_dump(), "master_growth": "on"})
    assert IngestRequest.model_validate({**plain.model_dump(), "master_growth": "off"})
    # a request built without validation is refused by the shared check, as contract_violation
    sneaky = plain.model_copy(update={"master_growth": "on"})
    with pytest.raises(IngestRefused) as info:
        check_request(sneaky, DEST)
    assert info.value.reason is IngestRefusalReason.CONTRACT_VIOLATION
    on = _request(plain.document)
    assert on.growth_on and on.model_dump()["master_growth"] == "on"
    assert "master_growth" not in plain.model_dump()  # None-omitted


def test_growth_decision_agrees_with_binding() -> None:
    for step in ("exact_alias", "fuzzy_alias", "admitted", "none", "ambiguous"):
        decision = fixture_growth_decision(step)
        record = BindingRecord(ledger_event_id="bind-1", binding=_binding(decision),
                               growth_decision=decision)
        assert BindingRecord.model_validate(record.model_dump()) == record
        assert "growth_decision" in record.model_dump()
    fuzzy = fixture_growth_decision("fuzzy_alias")
    for wrong in ({"master_id": "master-0002"}, {"rule": "exact_alias"},
                  {"master_version": "e" * 64}):
        binding = _binding(fuzzy, **wrong)
        assert growth_decision_binding_conflict(fuzzy, binding) is not None
        with pytest.raises(ValidationError, match="growth_decision"):
            BindingRecord(ledger_event_id="bind-1", binding=binding, growth_decision=fuzzy)
    none = fixture_growth_decision("none")
    other_doc = _binding(none, provisional=ProvisionalKey(
        raw_name=raw_name_of(none.name), discriminator="doc-9999",
        discriminator_rule="source_document"))
    assert growth_decision_binding_conflict(none, other_doc) is not None
    assert growth_decision_binding_conflict(none, _binding(fixture_growth_decision("none"),
                                                           state="unmastered:no_match")) is None
    # the sidecar kind is declared on the field, with its role
    assert sidecar_kinds()["growth-decision"] == "derived"
    # unset: absent from the dump (0.57 bytes)
    assert "growth_decision" not in BindingRecord(
        ledger_event_id="b", binding=_binding(fuzzy)).model_dump()


def test_result_growth_fields_only_under_ingest_basis() -> None:
    base: dict[str, Any] = dict(
        doc_id="d", links_written=0, links_deleted=0, links_removed=0, chunks_written=0,
        chunks_deleted=0, targets_deleted=0, attempts=1, chunk_map_basis="emitted",
        chunk_map_fingerprint="x", admit_mention_only=False, entities_not_admitted=0)
    growth = {"growth_by_step": {"fuzzy_alias": 1}, "master_after": fixture_master_state()}
    ok = IngestResult(**base, binding_basis="ingest", bound_with=FIXTURE_BIND_MASTER_VERSION,
                      **growth)
    assert ok.model_dump()["master_after"]["growth_log_position"] == 0
    with pytest.raises(ValidationError, match="binding_basis 'ingest'"):
        IngestResult(**base, binding_basis="extract", **growth)
    with pytest.raises(ValidationError, match="set together"):
        IngestResult(**base, binding_basis="ingest", bound_with=FIXTURE_BIND_MASTER_VERSION,
                     growth_by_step={"none": 1})
    with pytest.raises(ValidationError, match="not bound_with"):
        IngestResult(**base, binding_basis="ingest", bound_with="e" * 64, **growth)
    with pytest.raises(ValidationError):
        IngestResult(**base, binding_basis="ingest", bound_with=FIXTURE_BIND_MASTER_VERSION,
                     growth_by_step={"step_five": 1}, master_after=fixture_master_state())
    plain = IngestResult(**base, binding_basis="ingest", bound_with=FIXTURE_BIND_MASTER_VERSION)
    assert "growth_by_step" not in plain.model_dump()
    assert "master_after" not in plain.model_dump()


def test_binding_conflict_rule_unchanged_under_growth() -> None:
    doc = fixture_growth_document("doc-0001", ("Example Organisation",))
    decision = fixture_growth_decision("fuzzy_alias")
    good = BindingRecord(ledger_event_id="b", binding=_binding(decision),
                         growth_decision=decision)
    on, off = _request(doc), _request(doc, "off")
    assert ingest_binding_conflict(on, {"obj-0001": good}) is None
    # every binding still names the base snapshot, even though the master state moved
    moved = BindingRecord(ledger_event_id="b", binding=_binding(
        decision, master_version="e" * 64))
    assert "differs from the request's" in (ingest_binding_conflict(on, {"obj-0001": moved})
                                            or "")
    # a growth decision only under master_growth on, keyed by its own entity
    assert "master_growth is not 'on'" in (ingest_binding_conflict(off, {"obj-0001": good})
                                           or "")
    assert "growth decision of entity" in (ingest_binding_conflict(on, {"obj-0002": good})
                                           or "")


def test_round_trip_pre_058_payloads() -> None:
    pairs = round_trip_pre_058_payloads()
    assert len(pairs) == len(round_trip_pre_057_payloads()) + 4
    assert all(ok for _, ok in pairs), [name for name, ok in pairs if not ok]


# --- the fake learns the grown path ----------------------------------------------------------


@pytest.mark.parametrize("case", GROWTH_CASES, ids=lambda c: c.name)
def test_fake_runs_growth_cases(case: GrowthCase) -> None:
    store = _store(case.binder(), case)
    results = case.run(store, DEST)
    assert case.check(store, results) == []


def test_fake_alias_then_exact_on_second_arrival() -> None:
    org = "Example Organisation"
    store = _store(FixtureBinder({}, declarations=fixture_growth_declarations(),
                                 growth={org: "fuzzy_alias"}))
    rb = store.ingest_extract(_request(fixture_growth_document("doc-000b", (org,))))
    rc = store.ingest_extract(_request(fixture_growth_document("doc-000c", (org,))))
    b = store.bindings_of_record["doc-000b"]["obj-0001"]
    c = store.bindings_of_record["doc-000c"]["obj-0001"]
    assert (b.growth_decision.step, b.binding.rule) == ("fuzzy_alias", "fuzzy_alias")
    assert b.binding.master_id == c.binding.master_id == FIXTURE_MASTER_ID
    assert (c.growth_decision.step, c.binding.rule) == ("exact_alias", "exact_alias")
    assert rb.growth_by_step == {"exact_alias": 0, "fuzzy_alias": 1, "admitted": 0, "none": 0}
    assert rb.master_after.growth_log_position == 1 == rc.master_after.growth_log_position
    assert c.growth_decision.master_before == c.growth_decision.master_after == rb.master_after
    # every binding names the base snapshot; the entity row reads the new rung
    assert {b.binding.master_version, c.binding.master_version} == {FIXTURE_BIND_MASTER_VERSION}
    assert store.get_entity("obj-0001").binding_state in ("bound:exact_alias",
                                                          "bound:fuzzy_alias")
    log = store.growth_logs[FIXTURE_BIND_MASTER_VERSION]
    assert [e["op"] for e in log] == ["alias.grow"]
    assert log[0]["payload"]["alias_kind"] == "grown"
    # the LOCATION (curated) entity gets no growth decision and no binding
    assert "obj-0999" not in store.bindings_of_record["doc-000b"]


def test_fake_created_entity_canonical_first_inserted() -> None:
    first, second = "Northwind Example Trust", "Northwind Example Trust"
    store = _store(FixtureBinder({}, declarations=fixture_growth_declarations(),
                                 growth={first: "admitted"}))
    store.ingest_extract(_request(fixture_growth_document("doc-0001", (first,))))
    store.ingest_extract(_request(fixture_growth_document("doc-0002", (second,))))
    a = store.bindings_of_record["doc-0001"]["obj-0001"]
    b = store.bindings_of_record["doc-0002"]["obj-0001"]
    assert (a.growth_decision.step, a.binding.rule) == ("admitted", "grown_entity")
    assert a.growth_decision.growth_log_entry.op == "master.create"
    assert b.growth_decision.step == "exact_alias"
    assert a.binding.master_id == b.binding.master_id
    master = store.targets[("entity", a.binding.master_id)]
    assert master["name"] == first and master["master_type"] is not None
    cset_origin = [e for e in store.grown[FIXTURE_BIND_MASTER_VERSION]["masters"]]
    assert cset_origin == [a.binding.master_id]


def test_fake_frozen_reload_no_growth() -> None:
    org = "Example Organisation"
    binder = FixtureBinder({}, declarations=fixture_growth_declarations(),
                           growth={org: "fuzzy_alias"})
    store = _store(binder)
    grown = store.ingest_extract(_request(fixture_growth_document("doc-0001", (org,))))
    assert grown.master_after.growth_log_position == 1
    frozen = store.ingest_extract(_request(fixture_growth_document("doc-0002", (org,)), "off"))
    assert frozen.growth_by_step is None and frozen.master_after is None
    assert len(store.growth_logs[FIXTURE_BIND_MASTER_VERSION]) == 1  # position unchanged
    record = store.bindings_of_record["doc-0002"]["obj-0001"]
    assert record.growth_decision is None
    # off reads the base snapshot only: the in-load grown alias is not a master alias
    assert record.binding.state == "unmastered:no_match"
    # a binder without a growth path refuses growth, never binds silently without it
    plain = InMemoryIngest(DEST, chunker=FixtureChunker(), binder=FixtureBinder())
    with pytest.raises(IngestRefused) as info:
        plain.ingest_extract(_request(fixture_growth_document("doc-0003", (org,))))
    assert info.value.reason is IngestRefusalReason.BINDER_UNAVAILABLE


def _all_decisions_digest() -> str:
    docs = (("doc-0001", ("Example Organisation",)),
            ("doc-0002", ("Example Organisation", "Northwind Example Trust")),
            ("doc-0003", ("Example Holdings",)))
    case = GrowthCase("demo", documents=docs,
                      script={"Example Organisation": "fuzzy_alias",
                              "Northwind Example Trust": "admitted",
                              "Example Holdings": "ambiguous"}, expect={})
    store = _store(case.binder(), case)
    results = case.run(store, DEST)
    decisions = [record.growth_decision.model_dump(mode="json")
                 for doc_id in sorted(store.bindings_of_record)
                 for _, record in sorted(store.bindings_of_record[doc_id].items())
                 if record.growth_decision is not None]
    return sha256_hex({"decisions": decisions,
                       "results": [r.model_dump(mode="json") for r in results]})


def test_fake_same_inputs_same_bytes() -> None:
    assert _all_decisions_digest() == _all_decisions_digest()
