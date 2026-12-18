"""0.56.0 — the ingest-time binding fields.

Covers: the request / result fields and their omit-while-unset dumps, the basis rule (an
ingest-time binding wins; extract bindings are retained as ``extract_binding`` provenance and
never linked), the ingest-time binding-conflict rule, the three new refusal reasons, the fake's
binder and re-bind paths, the shared accept cases, and the drift kit's carriers.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

import kgspin_interface
from kgspin_interface.ingest import (
    BINDING_BASES,
    BINDING_ROLES,
    INGEST_REFUSAL_REASONS,
    BindingRecord,
    IngestRefusalReason,
    IngestRefused,
    IngestRequest,
    IngestResult,
    check_request,
    ingest_binding_conflict,
    master_version_conflict,
)
from kgspin_interface.master_binding import MASTER_BINDING_MECHANISM
from kgspin_interface.master_contract import (
    MASTER_CONTRACT_DIGEST,
    describe_master_contract_drift,
    master_contract_field_sets,
)
from kgspin_interface.testing import (
    _PRE_056_PAYLOADS,
    FIXTURE_BIND_MASTER_VERSION,
    FIXTURE_EXTRACT_MASTER_VERSION,
    FIXTURE_MASTER_ID,
    INGEST_ACCEPT_CASES,
    INGEST_BINDER_STATES,
    INGEST_REFUSAL_CASES,
    INGEST_STORE_STATES,
    FixtureBinder,
    FixtureChunker,
    InMemoryIngest,
    assert_master_contract,
    fixture_extract_document,
    fixture_ingest_request,
    fixture_master_set,
    fixture_versioned_extract_document,
    round_trip_pre_056_payloads,
)

DEST = "fake/fake"
V = FIXTURE_BIND_MASTER_VERSION
_PIN_0551 = Path(__file__).parent / "fixtures" / "master-contract-field-sets-0.55.1.json"


def _store(binder: FixtureBinder | None = None, *, with_binder: bool = True) -> InMemoryIngest:
    store = InMemoryIngest(DEST, chunker=FixtureChunker(),
                           binder=(binder or FixtureBinder()) if with_binder else None)
    store.ingest_master(fixture_master_set(), DEST)
    return store


def _bind_links(store: InMemoryIngest, doc_id: str = "doc-0001") -> list:
    return [link for link in store.links.values()
            if link.doc_id == doc_id and link.decision is not None
            and link.decision.mechanism == MASTER_BINDING_MECHANISM]


def _rows(store: InMemoryIngest) -> tuple:
    return (dict(store.links), dict(store.chunks), dict(store.targets))


# --- backward compatibility: 0.55.x payloads re-dump byte-equal ------------------------------


def test_pre_056_payloads_round_trip_byte_equal() -> None:
    results = dict(round_trip_pre_056_payloads())
    assert results == {name: True for name in (
        "MasterSnapshot", "ExtractionProvenance", "ExtractDocument", "RunHeader",
        "MasterBinding", "LinkDecision", "IngestRequest", "IngestResult")}


def test_a_0551_result_reads_with_no_basis_and_derives_it() -> None:
    result = IngestResult.model_validate_json(_PRE_056_PAYLOADS["IngestResult"])
    assert result.binding_basis is None and result.bound_with is None
    assert result.bindings_by_state == {}
    assert result.effective_binding_basis == "none"


def test_unset_binding_fields_are_absent_from_the_dump() -> None:
    request = fixture_ingest_request(DEST)
    assert "bind_master_version" not in request.model_dump()
    assert "bind_master_version" not in json.loads(request.model_dump_json())
    result = _store().ingest_extract(request)
    body = json.loads(result.model_dump_json())
    assert body["binding_basis"] == "none"
    assert "bound_with" not in body and "bindings_by_state" not in body


# --- IngestRequest.bind_master_version -------------------------------------------------------


@pytest.mark.parametrize("bad", ["@current", "@pinned", V[:12], V.upper(), "unknown", ""])
def test_bind_master_version_must_be_a_full_snapshot_id(bad: str) -> None:
    with pytest.raises(ValidationError):
        fixture_ingest_request(DEST, bind_master_version=bad)


def test_bind_master_version_is_dumped_when_set() -> None:
    request = fixture_ingest_request(DEST, bind_master_version=V)
    assert request.model_dump()["bind_master_version"] == V
    assert IngestRequest.model_validate_json(request.model_dump_json()) == request


def test_check_request_refuses_an_unvalidated_current_pointer() -> None:
    request = fixture_ingest_request(DEST).model_copy(update={"bind_master_version": "@current"})
    with pytest.raises(IngestRefused) as caught:
        check_request(request, DEST)
    assert caught.value.reason == "contract_violation"
    assert "@current" in caught.value.detail


def test_check_request_has_no_basis_refusal() -> None:
    # extract bindings plus bind_master_version is accepted, not refused
    doc = fixture_versioned_extract_document()
    check_request(fixture_ingest_request(DEST, doc, bind_master_version=V), DEST)


# --- the ingest-time binding-conflict rule ---------------------------------------------------


def _record(version: str | None) -> BindingRecord:
    doc = fixture_extract_document(bound=True)
    record = doc.bindings["obj-0002"]
    return record.model_copy(update={"binding": record.binding.model_copy(
        update={"master_version": version})})


def test_ingest_binding_conflict_compares_only_with_the_request() -> None:
    # the document names another snapshot: not compared (the extract's own axis)
    doc = fixture_versioned_extract_document()
    request = fixture_ingest_request(DEST, doc, bind_master_version=V)
    assert doc.master_version != V
    assert ingest_binding_conflict(request, {"obj-0002": _record(V)}) is None
    assert ingest_binding_conflict(request, [_record(V)]) is None
    problem = ingest_binding_conflict(request, {"obj-0002": _record("0" * 64)})
    assert problem and "differs from the request's bind_master_version" in problem
    assert ingest_binding_conflict(request, {}) is None


def test_ingest_binding_conflict_without_a_bind_version() -> None:
    request = fixture_ingest_request(DEST)
    assert ingest_binding_conflict(request, {}) is None
    assert ingest_binding_conflict(request, {"obj-0002": _record(None)}) is not None


def test_extract_time_d2_is_unchanged_under_an_ingest_basis() -> None:
    # an extract binding naming another snapshot than its document is still refused
    doc = fixture_versioned_extract_document()
    record = doc.bindings["obj-0002"]
    bad = doc.model_copy(update={"bindings": {"obj-0002": record.model_copy(update={
        "binding": record.binding.model_copy(update={"master_version": "b" * 64})})}})
    assert master_version_conflict(bad) is not None
    store = _store()
    with pytest.raises(IngestRefused) as caught:
        store.ingest_extract(fixture_ingest_request(DEST, bind_master_version=V).model_copy(
            update={"document": bad}))
    assert caught.value.reason == "contract_violation"
    assert store.links == {}


# --- the supersede path -----------------------------------------------------------------------


def test_ingest_time_binding_supersedes_the_extract_bindings() -> None:
    store = _store()
    doc = fixture_versioned_extract_document()
    before = doc.model_dump_json()
    result = store.ingest_extract(fixture_ingest_request(DEST, doc, bind_master_version=V))
    assert result.binding_basis == "ingest" and result.effective_binding_basis == "ingest"
    assert result.bound_with == V
    assert result.bindings_by_state == {"linked": {"bound": 1}, "extract_binding": {"bound": 1}}
    links = _bind_links(store)
    assert len(links) == sum(result.bindings_by_state["linked"].values())
    assert {link.decision.resolved_with for link in links} == {V}
    # the extract binding is retained, unlinked, and the source document is untouched
    retained = store.extract_binding["doc-0001"]
    assert len(retained) == sum(result.bindings_by_state["extract_binding"].values())
    assert retained[0].binding.master_version == FIXTURE_EXTRACT_MASTER_VERSION
    assert retained[0].ledger_event_id not in {link.decision.ledger_event_id for link in links}
    assert store.sidecar["doc-0001"].model_dump_json() == before
    assert doc.model_dump_json() == before
    assert store.bindings_for_masters(frozenset({FIXTURE_MASTER_ID})) == {
        FIXTURE_MASTER_ID: (("doc-0001", "obj-0002"),)}


def test_linked_counts_every_state_of_record() -> None:
    store = _store(FixtureBinder({"obj-0002": FIXTURE_MASTER_ID, "obj-0003": None}))
    result = store.ingest_extract(fixture_ingest_request(
        DEST, fixture_extract_document(), bind_master_version=V))
    assert result.bindings_by_state == {"linked": {"bound": 1, "unmastered:no_match": 1}}
    assert len(_bind_links(store)) == 1  # only a bound binding adds a link


def test_extract_basis_has_no_extract_binding_role() -> None:
    # under basis "extract" the extract_binding role key is absent
    store = _store()
    result = store.ingest_extract(fixture_ingest_request(
        DEST, fixture_extract_document(bound=True)))
    assert result.binding_basis == "extract" and result.bound_with is None
    assert result.bindings_by_state == {"linked": {"bound": 1}}
    assert "extract_binding" not in result.bindings_by_state
    assert "extract_binding" not in json.loads(result.model_dump_json())["bindings_by_state"]
    assert store.extract_binding["doc-0001"] == []
    assert store.binder.calls == []  # no ingest-time binding was asked for


def test_an_ingest_basis_with_no_extract_bindings_has_no_extract_binding_role() -> None:
    result = _store().ingest_extract(fixture_ingest_request(
        DEST, fixture_extract_document(), bind_master_version=V))
    assert result.bindings_by_state == {"linked": {"bound": 1}}


def test_ingest_twice_under_an_ingest_basis_is_a_no_op() -> None:
    store = _store()
    request = fixture_ingest_request(DEST, fixture_versioned_extract_document(),
                                     bind_master_version=V)
    first = store.ingest_extract(request)
    state = _rows(store)
    second = store.ingest_extract(request)
    assert _rows(store) == state
    assert second.links_removed == 0 and second.targets_deleted == 0
    assert first.bindings_by_state == second.bindings_by_state


@pytest.mark.parametrize("case", INGEST_ACCEPT_CASES, ids=lambda c: c.name)
def test_the_fake_accepts_each_accept_case(case) -> None:
    store = _store()
    result = store.ingest_extract(case.edit(fixture_ingest_request(DEST)))
    assert result.binding_basis == case.basis
    assert sum(store.ingest_refusals().values()) == 0


# --- re-bind ----------------------------------------------------------------------------------


def test_rebind_rebinds_the_stored_extract_without_rewriting_it() -> None:
    store = _store()
    doc = fixture_versioned_extract_document()
    request = fixture_ingest_request(DEST, doc)
    first = store.ingest_extract(request)
    assert first.binding_basis == "extract"
    assert {link.decision.resolved_with for link in _bind_links(store)} == {
        FIXTURE_EXTRACT_MASTER_VERSION}
    result = store.rebind_document("doc-0001", request.scope, master_version=V)
    assert result.binding_basis == "ingest" and result.bound_with == V
    assert {link.decision.resolved_with for link in _bind_links(store)} == {V}
    assert store.sidecar["doc-0001"] == doc
    assert store.binder.calls == [("doc-0001", V)]


def test_rebind_refusals() -> None:
    store = _store()
    request = fixture_ingest_request(DEST)
    with pytest.raises(IngestRefused) as caught:
        store.rebind_document("doc-never", request.scope, master_version=V)
    assert caught.value.reason == "no_ingest_record" and caught.value.doc_id == "doc-never"
    store.ingest_extract(request)
    with pytest.raises(IngestRefused) as caught:
        store.rebind_document("doc-0001", request.scope, master_version="@current")
    assert caught.value.reason == "contract_violation"
    assert store.ingest_refusals()["no_ingest_record"] == 1
    assert store.ingest_refusals()["contract_violation"] == 1


# --- the shared refusal rows (the adapter runs the same table) -------------------------------


_NEW_CASES = [c for c in INGEST_REFUSAL_CASES if c.name in {
    "bind_master_version is @current", "bind_master_version is truncated", "binder absent",
    "binder reports another version", "ingest-time binding names another version",
    "re-bind with no ingest record"}]


def test_the_six_new_rows_exist_with_their_reasons() -> None:
    assert {c.name: c.reason for c in _NEW_CASES} == {
        "bind_master_version is @current": "contract_violation",
        "bind_master_version is truncated": "contract_violation",
        "binder absent": "binder_unavailable",
        "binder reports another version": "binder_version_mismatch",
        "ingest-time binding names another version": "binder_version_mismatch",
        "re-bind with no ingest record": "no_ingest_record",
    }
    assert not [c for c in INGEST_REFUSAL_CASES if "both" in c.name]
    assert set(INGEST_BINDER_STATES) <= set(INGEST_STORE_STATES)


@pytest.mark.parametrize("case", _NEW_CASES, ids=lambda c: c.name)
def test_each_new_row_refuses_in_the_fake_and_writes_nothing(case) -> None:
    mode = INGEST_BINDER_STATES.get(case.store_state, "normal")
    store = _store(FixtureBinder(mode=mode) if mode else None, with_binder=mode is not None)
    before = _rows(store)
    with pytest.raises(IngestRefused) as caught:
        case.run(store, case.edit(fixture_ingest_request(DEST)))
    assert caught.value.reason == case.reason
    assert _rows(store) == before
    assert store.ingest_refusals()[case.reason] == 1


def test_a_failing_binder_program_is_binder_unavailable() -> None:
    store = _store(FixtureBinder(mode="fails"))
    with pytest.raises(IngestRefused) as caught:
        store.ingest_extract(fixture_ingest_request(DEST, bind_master_version=V))
    assert caught.value.reason == "binder_unavailable"
    assert store.links == {}


# --- IngestResult consistency ----------------------------------------------------------------


def _result(**binding: object) -> IngestResult:
    fields = json.loads(_PRE_056_PAYLOADS["IngestResult"])
    return IngestResult.model_validate({**fields, **binding})


def test_bound_with_is_set_iff_the_basis_is_ingest() -> None:
    _result(binding_basis="ingest", bound_with=V)
    for bad in (dict(binding_basis="ingest"), dict(binding_basis="extract", bound_with=V),
                dict(bound_with=V), dict(binding_basis="none", bound_with=V)):
        with pytest.raises(ValidationError, match="bound_with is set iff"):
            _result(**bad)
    with pytest.raises(ValidationError):
        _result(binding_basis="ingest", bound_with="@current")


def test_extract_binding_role_requires_an_ingest_basis() -> None:
    _result(binding_basis="ingest", bound_with=V,
            bindings_by_state={"extract_binding": {"bound": 2}})
    for basis in ("extract", None):
        with pytest.raises(ValidationError, match="requires binding_basis 'ingest'"):
            _result(binding_basis=basis, bindings_by_state={"extract_binding": {"bound": 1}})


def test_basis_none_requires_an_empty_map() -> None:
    _result(binding_basis="none")
    with pytest.raises(ValidationError, match="'none' requires an empty"):
        _result(binding_basis="none", bindings_by_state={"linked": {"bound": 1}})


def test_bindings_by_state_keys_are_closed_and_counts_non_negative() -> None:
    with pytest.raises(ValidationError):
        _result(binding_basis="extract", bindings_by_state={"other": {"bound": 1}})
    with pytest.raises(ValidationError):
        _result(binding_basis="extract", bindings_by_state={"linked": {"other": 1}})
    with pytest.raises(ValidationError, match="negative"):
        _result(binding_basis="extract", bindings_by_state={"linked": {"bound": -1}})


@pytest.mark.parametrize(("fields", "want"), [
    (dict(), "none"),                                                    # a 0.55.x result
    (dict(bindings_by_state={"linked": {"bound": 1}}), "extract"),       # pre-basis, counted
    (dict(binding_basis="none"), "none"),
    (dict(binding_basis="extract", bindings_by_state={"linked": {"bound": 1}}), "extract"),
    (dict(binding_basis="extract"), "extract"),                          # set wins over derived
    (dict(binding_basis="ingest", bound_with=V), "ingest"),
])
def test_effective_binding_basis(fields: dict, want: str) -> None:
    # the accessor, every branch
    assert _result(**fields).effective_binding_basis == want


def test_vocabularies_are_exported() -> None:
    assert BINDING_ROLES == ("linked", "extract_binding")
    assert BINDING_BASES == ("none", "extract", "ingest")
    assert kgspin_interface.BindingRole is not None
    assert kgspin_interface.BINDING_ROLES == BINDING_ROLES
    assert "BindingRole" in kgspin_interface.__all__


# --- the refusal reasons: known answer ---------------------------------------------------------


def test_ingest_refusal_reasons_known_answer() -> None:
    # The value set and order are pinned: 0.55.1's nine, then 0.56.0's three, appended.
    assert INGEST_REFUSAL_REASONS == (
        "migration_state_unreadable", "migration_partial", "guard_unresolvable",
        "kind_unregistered", "chunk_map_mismatch", "chunk_map_absent", "provenance_missing",
        "contract_version_unknown", "contract_violation",
        "binder_unavailable", "binder_version_mismatch", "no_ingest_record",
    )
    for member in ("BINDER_UNAVAILABLE", "BINDER_VERSION_MISMATCH", "NO_INGEST_RECORD"):
        assert IngestRefusalReason[member].value == member.lower()
    assert set(InMemoryIngest().ingest_refusals()) == set(INGEST_REFUSAL_REASONS)


# --- the drift kit ------------------------------------------------------------------------------


def _since_0571() -> set[str]:
    """0.58.0: the drift lines a 0.57.1 pin sees (the master-growth additions)."""
    pin = json.loads((Path(__file__).parent / "fixtures" /
                      "master-contract-field-sets-0.57.1.json").read_text())
    return set(describe_master_contract_drift(pin)[1:])


def test_drift_against_0551_names_exactly_the_added_fields() -> None:
    pinned = json.loads(_PIN_0551.read_text())
    lines = describe_master_contract_drift(pinned["field_sets"])
    assert lines[0].startswith("master contract drift")
    # 0.57.0 adds Entity.binding_master_version and IngestResult.binding_service_hash on top
    # (pinned against the 0.56.0 field sets in tests/test_ingest_read_back_057.py); 0.58.0 adds
    # the growth fields and models (pinned against 0.57.1 in tests/test_master_growth_060.py)
    later = {line for line in _since_0571()
             if not line.startswith(("IngestRequest", "IngestResult"))}
    assert sorted(lines[1:]) == sorted({
        "Entity: added model (fields ['binding_master_version'])",
        "IngestRequest: added model (fields ['bind_master_version', 'master_growth'])",
        "IngestResult: added model (fields ['binding_basis', 'binding_service_hash', "
        "'bindings_by_state', 'bound_with', 'growth_by_step', 'master_after'])",
    } | later)
    assert describe_master_contract_drift(pinned["digest"])  # a digest pin also fails
    with pytest.raises(AssertionError, match="bind_master_version"):
        assert_master_contract(pinned["field_sets"])
    assert pinned["digest"] != MASTER_CONTRACT_DIGEST


def test_carriers_list_only_the_binding_fields() -> None:
    sets = master_contract_field_sets(["IngestRequest", "IngestResult"])
    # 0.58.0: + master_growth, growth_by_step, master_after
    assert sets["IngestRequest"]["fields"] == ["bind_master_version", "master_growth"]
    assert sets["IngestResult"]["fields"] == ["binding_basis", "binding_service_hash",
                                              "bindings_by_state", "bound_with",
                                              "growth_by_step", "master_after"]
    assert sets["IngestResult"]["literals"]["binding_basis"] == ["extract", "ingest", "none"]
