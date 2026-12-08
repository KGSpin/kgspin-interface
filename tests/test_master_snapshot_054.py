"""0.54.0 — the MasterSnapshot manifest and the master version.

Cases (a)–(h).
"""

from __future__ import annotations

import json
import random

import pytest
from pydantic import ValidationError

from kgspin_interface import (
    ExtractionProvenance,
    MasterSnapshot,
    MasterSourceProgram,
    MasterSourceRef,
    ProvenanceTriple,
    master_set_export_hash,
    master_snapshot_id,
    master_version_problem,
)
from kgspin_interface.exceptions import UnknownFormatVersion
from kgspin_interface.extraction_record import CacheKeyParts, RunHeader, RunTier
from kgspin_interface.ingest import ExtractDocument, IngestRefused, MasterSet
from kgspin_interface.master_binding import MasterBinding, master_binding_link_decision
from kgspin_interface.source_links import LinkDecision
from kgspin_interface.testing import (
    FIXTURE_MASTER_ID,
    INGEST_REFUSAL_CASES,
    FixtureChunker,
    InMemoryIngest,
    fixture_extract_document,
    fixture_ingest_request,
    fixture_master_set,
)

DEST = "fake/fake"
H1, H2, H3, H4 = ("1" * 64, "2" * 64, "3" * 64, "4" * 64)


def _source(name: str, export_hash: str = H1, *, program: MasterSourceProgram | None = None,
            kind: str = "example_kind") -> MasterSourceRef:
    return MasterSourceRef(name=name, kind=kind, export_hash=export_hash, entity_count=3,
                           program=program)


def _fields(**over: object) -> dict[str, object]:
    base: dict[str, object] = dict(
        domain="example-domain", content_hash=H2,
        sources=(_source("source-a", H1), _source("source-b", H3)),
        edit_log_position=0, rule_version="rules-1")
    base.update(over)
    return base


def _snapshot(**over: object) -> MasterSnapshot:
    return MasterSnapshot.seal(**_fields(**over))


# --- (a) determinism -------------------------------------------------------------------------


@pytest.mark.parametrize("seed", range(8))
def test_manifest_id_determinism_across_key_and_source_order(seed: int) -> None:
    reference = _snapshot()
    rng = random.Random(seed)
    data = reference.model_dump(mode="json")
    rng.shuffle(data["sources"])
    keys = list(data)
    rng.shuffle(keys)
    shuffled = {k: data[k] for k in keys}
    again = MasterSnapshot.model_validate(shuffled)
    assert again.snapshot_id == reference.snapshot_id
    assert master_snapshot_id(again) == reference.snapshot_id
    assert [s.name for s in again.sources] == ["source-a", "source-b"]
    # through JSON text, too
    assert MasterSnapshot.model_validate_json(json.dumps(shuffled)) == reference


def test_id_is_full_sha256_and_moves_with_content() -> None:
    snap = _snapshot()
    assert len(snap.snapshot_id) == 64 and master_version_problem(snap.snapshot_id) is None
    assert _snapshot(rule_version="rules-2").snapshot_id != snap.snapshot_id
    # 0.55.0: a position > 0 must carry the edit log's chain head.
    assert _snapshot(edit_log_position=1, edit_log_head=H3).snapshot_id != snap.snapshot_id
    assert _snapshot(content_hash=H4).snapshot_id != snap.snapshot_id


# --- (b) tampering and shape refusals --------------------------------------------------------


def test_a_tampered_id_is_refused() -> None:
    data = _snapshot().model_dump(mode="json")
    data["snapshot_id"] = H4
    with pytest.raises(ValidationError, match="derived, never stated"):
        MasterSnapshot.model_validate(data)
    data = _snapshot().model_dump(mode="json")
    data["rule_version"] = "rules-tampered"
    with pytest.raises(ValidationError, match="not the id of its manifest"):
        MasterSnapshot.model_validate(data)


def test_manifest_shape_refusals() -> None:
    with pytest.raises(ValidationError, match="repeats source"):
        _snapshot(sources=(_source("source-a"), _source("source-a", H3)))
    with pytest.raises(ValidationError, match="64 lowercase hex"):
        _snapshot(content_hash="abc")
    with pytest.raises(ValidationError):
        _snapshot(edit_log_position=-1)
    with pytest.raises(ValidationError, match="non-blank"):
        _snapshot(rule_version="  ")
    with pytest.raises(ValidationError, match="banned"):
        _snapshot(rule_version="unknown")
    with pytest.raises(ValidationError):
        MasterSnapshot.model_validate({**_snapshot().model_dump(mode="json"), "extra": 1})
    with pytest.raises(UnknownFormatVersion):
        _snapshot(format_version=2)
    with pytest.raises(TypeError):
        MasterSnapshot.seal(**_fields(), snapshot_id=H1)


def test_parent_is_never_self() -> None:
    child = _snapshot(parent_snapshot=_snapshot().snapshot_id)
    assert child.parent_snapshot != child.snapshot_id
    # A self-parent cannot be sealed honestly (the id covers the parent); a stated one is refused
    data = _snapshot().model_dump(mode="json")
    data["parent_snapshot"] = data["snapshot_id"]
    with pytest.raises(ValidationError):
        MasterSnapshot.model_validate(data)


def test_program_follows_sentinel_discipline() -> None:
    assert MasterSourceProgram(name="exporter", code_sha="dist-1.0.0").code_sha == "dist-1.0.0"
    for bad in ("", "unknown", "N/A"):
        with pytest.raises(ValidationError):
            MasterSourceProgram(name="exporter", code_sha=bad)


# --- (c) the stoplist hash moves the id; the program does not -------------------------------


def test_stoplist_hash_moves_the_id_d1() -> None:
    baseline = _snapshot(stoplist_hash=H1)
    candidate = _snapshot(stoplist_hash=H4)
    unset = _snapshot()
    assert len({baseline.snapshot_id, candidate.snapshot_id, unset.snapshot_id}) == 3


def test_program_does_not_move_the_id_r62() -> None:
    a = _snapshot(sources=(_source("source-a", program=MasterSourceProgram(
        name="exporter", code_sha="abc1234")),))
    b = _snapshot(sources=(_source("source-a", program=MasterSourceProgram(
        name="exporter-refactored", code_sha="def5678")),))
    c = _snapshot(sources=(_source("source-a"),))
    assert a.snapshot_id == b.snapshot_id == c.snapshot_id
    assert a.sources[0].program is not None  # recorded on the manifest


def test_export_hash_is_order_free_and_content_bound() -> None:
    one = fixture_master_set(ids=("m-1", "m-2", "m-3"))
    reordered = one.model_copy(update={"entities": tuple(reversed(one.entities))})
    assert master_set_export_hash(one) == master_set_export_hash(reordered)
    assert master_set_export_hash(one) != master_set_export_hash(
        fixture_master_set(ids=("m-1", "m-2")))
    assert len(master_set_export_hash(one)) == 64


# --- (d) the master-version validator and its carriers ---------------------------------------

BAD_VERSIONS = ("@current", "@latest", "unknown", "a" * 12, "A" * 64, "g" * 64, "", " ")


@pytest.mark.parametrize("bad", BAD_VERSIONS)
def test_master_version_problem_refuses(bad: str) -> None:
    assert master_version_problem(bad) is not None


def test_current_pointer_names_the_named_snapshot_rule() -> None:
    problem = master_version_problem("@current")
    assert problem is not None and "named snapshot" in problem
    assert master_version_problem("a" * 64) is None
    assert master_version_problem(None) is not None


def _provenance(**over: object) -> ExtractionProvenance:
    base = dict(core_code_hash="c1", interface_code_hash="i1", bundle_yaml_hash="b1",
                pipeline_yaml_hash="p1", installation_yaml_hash="n1")
    base.update(over)
    return ExtractionProvenance(**base)  # type: ignore[arg-type]


def _run_header(**over: object) -> RunHeader:
    base: dict[str, object] = dict(
        doc_id="doc-1", doc_text_digest="d1", genre="g", flow_id="f1", flow_sha="fs",
        bundle_id="b", bundle_sha="bs", core_sha="cs", tier=RunTier.DETERMINISTIC,
        created_at="2026-10-31T00:00:00Z",
        cache_key=CacheKeyParts(idempotency_key="k", flow_id="f1", doc_text_digest="d1"))
    base.update(over)
    return RunHeader(**base)  # type: ignore[arg-type]


def _binding(**over: object) -> MasterBinding:
    base: dict[str, object] = dict(state="bound", master_id=FIXTURE_MASTER_ID,
                                   rule="identity_key", reason="r", policy_version="p",
                                   coverage_version="c", snapshot_version="label")
    base.update(over)
    return MasterBinding(**base)  # type: ignore[arg-type]


CARRIERS = {
    "ExtractionProvenance": lambda v: _provenance(master_version=v),
    "ExtractDocument": lambda v: ExtractDocument.model_validate(
        {**fixture_extract_document().model_dump(), "master_version": v}),
    "RunHeader": lambda v: _run_header(master_version=v),
    "MasterBinding": lambda v: _binding(master_version=v),
    "LinkDecision.resolved_with": lambda v: LinkDecision(
        ledger_event_id="e", mechanism="master_binding", step="bind_master", resolved_with=v),
}


@pytest.mark.parametrize("carrier", sorted(CARRIERS))
@pytest.mark.parametrize("bad", ("@current", "unknown", "a" * 12, "A" * 64))
def test_each_carrier_refuses_a_bad_master_version(carrier: str, bad: str) -> None:
    with pytest.raises(ValidationError):
        CARRIERS[carrier](bad)


@pytest.mark.parametrize("carrier", sorted(CARRIERS))
def test_each_carrier_carries_a_snapshot_id(carrier: str) -> None:
    sid = _snapshot().snapshot_id
    dumped = CARRIERS[carrier](sid).model_dump(mode="json")
    key = "resolved_with" if carrier.startswith("LinkDecision") else "master_version"
    assert dumped[key] == sid


# --- (e) additive: None is absent, pre-0.54 payloads round-trip byte-equal --------------------


@pytest.mark.parametrize("carrier", sorted(CARRIERS))
def test_none_is_absent_from_each_dump(carrier: str) -> None:
    model = CARRIERS[carrier](None)
    for mode in ("json", "python"):
        dumped = model.model_dump(mode=mode)
        assert "master_version" not in dumped and "resolved_with" not in dumped
    assert "master_version" not in model.model_dump_json()
    assert "resolved_with" not in model.model_dump_json()


def test_pre_054_payloads_round_trip_byte_equal() -> None:
    payloads = {
        ExtractionProvenance: _provenance().model_dump_json(),
        ExtractDocument: fixture_extract_document(bound=True).model_dump_json(),
        RunHeader: _run_header().model_dump_json(),
        MasterBinding: _binding().model_dump_json(),
    }
    for cls, text in payloads.items():
        assert "master_version" not in text
        again = cls.model_validate_json(text)  # type: ignore[attr-defined]
        assert again.master_version is None
        assert again.model_dump_json() == text


def test_triple_is_not_widened() -> None:
    assert sorted(ProvenanceTriple.model_fields) == [
        "bundle_version", "code_sha", "pipeline_version"]


def test_legacy_aliases_still_emitted_with_master_version() -> None:
    dumped = _provenance(master_version="a" * 64).model_dump()
    assert dumped["pipeline_version_hash"] == "c1" and dumped["master_version"] == "a" * 64


# --- (f) resolved_with on the decision -------------------------------------------------------


def test_resolved_with_on_a_master_binding_decision_only() -> None:
    sid = _snapshot().snapshot_id
    decision = master_binding_link_decision("bind-1", _binding(master_version=sid))
    assert decision.resolved_with == sid
    assert decision.model_dump()["resolved_with"] == sid
    assert "resolved_with" not in master_binding_link_decision("bind-1", _binding()).model_dump()
    with pytest.raises(ValidationError, match="resolved_with is set only"):
        LinkDecision(ledger_event_id="e", mechanism="example", step="admit", resolved_with=sid)


# --- (g) the fake end to end -----------------------------------------------------------------


def _bound_document(master_version: str) -> ExtractDocument:
    doc = fixture_extract_document(bound=True)
    record = doc.bindings["obj-0002"]
    binding = record.binding.model_copy(update={"master_version": master_version})
    data = doc.model_dump()
    data["master_version"] = master_version
    data["bindings"] = {"obj-0002": {**record.model_dump(), "binding": binding.model_dump()}}
    return ExtractDocument.model_validate(data)


def test_fake_end_to_end_resolved_with_is_the_snapshot_id() -> None:
    master_set: MasterSet = fixture_master_set()
    snapshot = MasterSnapshot.seal(
        domain="example-domain", content_hash=master_set_export_hash(master_set),
        sources=(MasterSourceRef(name="source-a", kind=master_set.kind,
                                 export_hash=master_set_export_hash(master_set),
                                 entity_count=len(master_set.entities),
                                 program=MasterSourceProgram(name="exporter",
                                                             code_sha="abc1234")),),
        rule_version="rules-1")
    store = InMemoryIngest(DEST, chunker=FixtureChunker())
    store.ingest_master(master_set, DEST)
    doc = _bound_document(snapshot.snapshot_id)
    store.ingest_extract(fixture_ingest_request(DEST, doc))
    bind_links = [link for link in store.links.values()
                  if link.decision is not None and link.decision.mechanism == "master_binding"]
    assert len(bind_links) == 1
    assert bind_links[0].target_id == FIXTURE_MASTER_ID
    assert bind_links[0].decision.resolved_with == snapshot.snapshot_id
    # the other decisions carry none
    assert all(link.decision.resolved_with is None for link in store.links.values()
               if link.decision is not None and link.decision.mechanism != "master_binding")


# --- (h) a disagreeing master version is refused and counted ------------------------------


def test_d2_mismatch_is_refused_by_the_model() -> None:
    doc = _bound_document("a" * 64)
    data = doc.model_dump()
    data["master_version"] = "b" * 64
    with pytest.raises(ValidationError, match="differs from the document's"):
        ExtractDocument.model_validate(data)
    data["master_version"] = None
    with pytest.raises(ValidationError, match="differs from the document's"):
        ExtractDocument.model_validate(data)


def test_d2_mismatch_is_refused_by_the_fake_and_counted() -> None:
    (case,) = [c for c in INGEST_REFUSAL_CASES
               if c.name == "binding master_version differs from the document's"]
    assert case.reason == "contract_violation"
    store = InMemoryIngest(DEST, chunker=FixtureChunker())
    store.ingest_master(fixture_master_set(), DEST)
    with pytest.raises(IngestRefused, match="differs from the document's"):
        store.ingest_extract(case.edit(fixture_ingest_request(DEST)))
    assert store.ingest_refusals()["contract_violation"] == 1
    assert store.links == {}
