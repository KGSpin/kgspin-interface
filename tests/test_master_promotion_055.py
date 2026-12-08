"""0.55.0 — the promotion receipt, the master diff, the drift kit, and the manifest's
``sets`` / ``edit_log_head``.

Cases (a)–(q).
"""

from __future__ import annotations

import importlib.resources
import json
import random
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

import kgspin_interface
from kgspin_interface.exceptions import UnknownFormatVersion
from kgspin_interface.master_contract import (
    MASTER_CONTRACT_DIGEST,
    _without_field,
    describe_master_contract_drift,
    master_contract_digest,
    master_contract_field_sets,
    render_master_contract_json,
)
from kgspin_interface.master_diff import (
    AffectedDocument,
    MasterAliasChange,
    MasterDiff,
    MasterDiffImpact,
    check_impact_against_diff,
    master_alias_change_id,
    master_diff_id,
)
from kgspin_interface.master_promotion import (
    MasterCurrentPointer,
    PromotionApproval,
    PromotionReceipt,
    check_promotion_chain,
    check_receipt_against_manifest,
    promotion_receipt_id,
)
from kgspin_interface.master_snapshot import MasterSetRef, MasterSnapshot, master_snapshot_id
from kgspin_interface.testing import (
    PROMOTION_CHAIN_CASES,
    PROMOTION_RECEIPT_REFUSAL_CASES,
    assert_master_contract,
    fixture_floor_row,
    fixture_master_diff,
    fixture_master_diff_impact,
    fixture_master_snapshot,
    fixture_promotion_approval,
    fixture_promotion_receipt,
    fixture_promotion_receipt_fields,
    round_trip_pre_055_payloads,
)

H = {c: c * 64 for c in "0123456789abcdef"}


# --- (a) receipt id determinism ----------------------------------------------------------------


@pytest.mark.parametrize("seed", range(5))
def test_receipt_id_determinism_across_key_and_tuple_order(seed: int) -> None:
    rng = random.Random(seed)
    rows = [fixture_floor_row(candidate=f"candidate-{i}") for i in range(4)]
    base = fixture_promotion_receipt_fields(
        floor=tuple(rows), escalations=("esc-b", "esc-a"))
    reference = PromotionReceipt.seal(**base)
    shuffled_rows = rows[:]
    rng.shuffle(shuffled_rows)
    docs = list(base["measurement_doc_ids"])
    rng.shuffle(docs)
    items = list({**base, "floor": tuple(shuffled_rows), "measurement_doc_ids": tuple(docs),
                  "escalations": ("esc-a", "esc-b")}.items())
    rng.shuffle(items)
    again = PromotionReceipt.seal(**dict(items))
    assert again.receipt_id == reference.receipt_id
    assert again == reference


def test_receipt_id_is_the_one_rule_and_moves_with_content() -> None:
    receipt = fixture_promotion_receipt()
    assert receipt.receipt_id == promotion_receipt_id(receipt)
    assert re.fullmatch(r"[0-9a-f]{64}", receipt.receipt_id)
    assert fixture_promotion_receipt(recall_cost_edges_removed=3).receipt_id != receipt.receipt_id


def test_receipt_round_trips_through_json() -> None:
    receipt = fixture_promotion_receipt()
    assert PromotionReceipt.model_validate_json(receipt.model_dump_json()) == receipt


# --- (b) tampering, seal, format gate ----------------------------------------------------------


def test_a_tampered_receipt_id_is_refused() -> None:
    data = fixture_promotion_receipt().model_dump(mode="json")
    data["receipt_id"] = "0" * 64
    with pytest.raises(ValidationError, match="the id is derived, never stated"):
        PromotionReceipt.model_validate(data)


def test_a_tampered_field_is_refused_by_the_stated_id() -> None:
    data = fixture_promotion_receipt().model_dump(mode="json")
    data["recall_cost_edges_removed"] = 9
    with pytest.raises(ValidationError, match="never stated"):
        PromotionReceipt.model_validate(data)


def test_seal_refuses_a_stated_id() -> None:
    with pytest.raises(TypeError):
        PromotionReceipt.seal(**fixture_promotion_receipt_fields(), receipt_id="0" * 64)


def test_unknown_format_version_is_refused() -> None:
    with pytest.raises(UnknownFormatVersion):
        PromotionReceipt.seal(**fixture_promotion_receipt_fields(format_version=2))


def test_receipt_is_frozen_and_forbids_extras() -> None:
    receipt = fixture_promotion_receipt()
    with pytest.raises(ValidationError):
        receipt.outcome = "refused"  # type: ignore[misc]
    with pytest.raises(ValidationError, match="Extra inputs"):
        PromotionReceipt.seal(**fixture_promotion_receipt_fields(), sets=())


# --- (c) the shared refusal table --------------------------------------------------------------


def test_the_refusal_table_has_at_least_eight_rows() -> None:
    assert len(PROMOTION_RECEIPT_REFUSAL_CASES) >= 8
    assert len({c.name for c in PROMOTION_RECEIPT_REFUSAL_CASES}) == len(
        PROMOTION_RECEIPT_REFUSAL_CASES)


@pytest.mark.parametrize("case", PROMOTION_RECEIPT_REFUSAL_CASES, ids=lambda c: c.name)
def test_each_refusal_case_is_refused_by_the_model(case) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError, match=re.escape(case.reason)):
        PromotionReceipt.seal(**case.fields())


@pytest.mark.parametrize("case", PROMOTION_RECEIPT_REFUSAL_CASES, ids=lambda c: c.name)
def test_each_refusal_case_is_refused_by_the_table_runner(case) -> None:  # type: ignore[no-untyped-def]
    refusal = case.refusal()
    assert refusal is not None and case.reason in refusal


# --- (d) the refused receipt -------------------------------------------------------------------


def test_a_refused_receipt_with_an_inconclusive_floor_and_no_approval_validates() -> None:
    receipt = fixture_promotion_receipt(outcome="refused")
    assert receipt.outcome == "refused" and receipt.approval is None
    assert receipt.floor[0].verdict == "inconclusive" and receipt.refusal_reason
    assert "approval" not in receipt.model_dump(exclude_none=True)


def test_a_promoted_receipt_carries_no_refusal_reason() -> None:
    with pytest.raises(ValidationError, match="no refusal_reason"):
        fixture_promotion_receipt(refusal_reason="floor")


def test_a_refused_receipt_may_record_an_overlap() -> None:
    receipt = fixture_promotion_receipt(outcome="refused", overlap_check="FAIL",
                                        discovery_doc_ids=("doc-m01",))
    assert receipt.overlap_check == "FAIL"


# --- (e) receipt vs manifest -------------------------------------------------------------------


def test_receipt_matches_its_manifest() -> None:
    assert check_receipt_against_manifest(fixture_promotion_receipt(),
                                          fixture_master_snapshot()) is None


@pytest.mark.parametrize("field,manifest_override", [
    ("snapshot_id", {"content_hash": H["9"]}),
    ("parent_snapshot", {"parent_snapshot": H["8"]}),
    ("rule_version", {"rule_version": "rules-2"}),
    ("domain", {"domain": "other-domain"}),
])
def test_receipt_against_manifest_refuses_each_mismatch(field: str,
                                                        manifest_override: dict) -> None:
    manifest = fixture_master_snapshot(**manifest_override)
    refusal = check_receipt_against_manifest(fixture_promotion_receipt(), manifest)
    assert refusal is not None and field in refusal


# --- (f) floor consistency ---------------------------------------------------------------------


def test_floor_confidence_is_adjusted_for_m() -> None:
    row = fixture_floor_row(m=3, per_candidate_confidence=1 - 0.05 / 3)
    assert row.per_candidate_confidence == pytest.approx(0.983333, abs=1e-6)


def test_floor_unadjusted_confidence_is_refused_naming_the_rule() -> None:
    with pytest.raises(ValidationError, match=re.escape("1 - 0.05/3 = 0.983333")):
        fixture_floor_row(m=3, per_candidate_confidence=0.95)


@pytest.mark.parametrize("over,match", [
    (dict(verdict="pass", upper_bound=0.26), "contradicts"),
    (dict(verdict="inconclusive", upper_bound=0.05), "contradicts"),
    (dict(confirmed_contexts=40), "exceeds fired_documents"),
    (dict(m=0), "greater than or equal to 1"),
    (dict(method="wilson"), "clopper_pearson_one_sided"),
    (dict(upper_bound=1.5), "less than or equal to 1"),
    (dict(candidate="unknown"), "banned silent constant"),
])
def test_floor_row_refusals(over: dict, match: str) -> None:
    with pytest.raises(ValidationError, match=match):
        fixture_floor_row(**over)


def test_floor_verdict_at_the_threshold_passes() -> None:
    assert fixture_floor_row(upper_bound=0.10).verdict == "pass"


def test_floor_rows_are_unique_by_candidate() -> None:
    with pytest.raises(ValidationError, match="repeats candidate"):
        fixture_promotion_receipt(floor=(fixture_floor_row(), fixture_floor_row()))


# --- (g) the diff ------------------------------------------------------------------------------


@pytest.mark.parametrize("seed", range(3))
def test_diff_id_determinism_across_change_order(seed: int) -> None:
    diff = fixture_master_diff()
    changes = list(diff.changes)
    random.Random(seed).shuffle(changes)
    again = MasterDiff.seal(domain=diff.domain, from_snapshot=diff.from_snapshot,
                            to_snapshot=diff.to_snapshot, changes=tuple(changes))
    assert again.diff_id == diff.diff_id == master_diff_id(diff)


def test_diff_stoplist_only_pair_yields_only_stoplist_changes() -> None:
    diff = fixture_master_diff()
    assert {c.change for c in diff.changes} == {"alias_stoplisted"}
    assert len(diff.changes) == 2 and len(diff.diff_id) == 64


def test_diff_from_equal_to_is_refused() -> None:
    with pytest.raises(ValidationError, match="does not diff against itself"):
        fixture_master_diff(to_snapshot=fixture_master_snapshot().snapshot_id)


def test_diff_tampered_id_is_refused() -> None:
    data = fixture_master_diff().model_dump(mode="json")
    data["diff_id"] = "0" * 64
    with pytest.raises(ValidationError, match="never stated"):
        MasterDiff.model_validate(data)


def test_diff_repeated_change_is_refused() -> None:
    diff = fixture_master_diff()
    with pytest.raises(ValidationError, match="repeats change"):
        fixture_master_diff(changes=(diff.changes[0], diff.changes[0]))


def test_diff_change_id_is_the_one_rule() -> None:
    change = fixture_master_diff().changes[0]
    assert change.change_id == master_alias_change_id(change)
    data = change.model_dump(mode="json")
    data["change_id"] = "0" * 64
    with pytest.raises(ValidationError, match="never stated"):
        MasterAliasChange.model_validate(data)


VALID_CHANGES = [
    dict(change="alias_added", master_id="m-1", surface="s", alias_kind_after="k"),
    dict(change="alias_dropped", master_id="m-1", surface="s", alias_kind_before="k"),
    dict(change="alias_kind_changed", master_id="m-1", surface="s", alias_kind_before="k",
         alias_kind_after="k2"),
    dict(change="masters_merged", master_id="m-1", surface="s", merged_into="m-2"),
    dict(change="alias_stoplisted", surface="s", alias_kind_after="k"),
    dict(change="alias_unstoplisted", surface="s", alias_kind_after="k", source="src-1"),
]


@pytest.mark.parametrize("fields", VALID_CHANGES, ids=lambda f: f["change"])
def test_diff_each_change_kind_seals(fields: dict) -> None:
    assert MasterAliasChange.seal(**fields).change == fields["change"]


@pytest.mark.parametrize("fields,match", [
    (dict(change="alias_added", surface="s", alias_kind_after="k"), "master_id is required"),
    (dict(change="alias_added", master_id="m", surface="s"), "alias_kind_after is required"),
    (dict(change="alias_dropped", master_id="m", surface="s", alias_kind_before="k",
          alias_kind_after="k"), "alias_kind_after must be unset"),
    (dict(change="alias_kind_changed", master_id="m", surface="s", alias_kind_before="k",
          alias_kind_after="k"), "equals alias_kind_after"),
    (dict(change="masters_merged", master_id="m", surface="s"), "merged_into is required"),
    (dict(change="masters_merged", master_id="m", surface="s", merged_into="m"),
     "names master_id itself"),
    (dict(change="alias_added", master_id="m", surface="s", alias_kind_after="k",
          merged_into="m2"), "merged_into must be unset"),
    (dict(change="alias_stoplisted", surface="s", alias_kind_before="a", alias_kind_after="b"),
     "does not change the alias kind"),
    (dict(change="alias_renamed", master_id="m", surface="s"), "literal_error"),
])
def test_diff_per_kind_required_fields(fields: dict, match: str) -> None:
    with pytest.raises(ValidationError, match=match):
        MasterAliasChange.seal(**fields)


# --- (h) the impact ----------------------------------------------------------------------------


def test_impact_matches_its_diff() -> None:
    assert check_impact_against_diff(fixture_master_diff_impact(), fixture_master_diff()) is None


def test_impact_refuses_a_foreign_diff_id() -> None:
    refusal = check_impact_against_diff(fixture_master_diff_impact(diff_id=H["e"]),
                                        fixture_master_diff())
    assert refusal is not None and H["e"] in refusal


def test_impact_refuses_an_unknown_change_id() -> None:
    refusal = check_impact_against_diff(fixture_master_diff_impact(change_ids=(H["f"],)),
                                        fixture_master_diff())
    assert refusal is not None and H["f"] in refusal


def test_impact_denominator_is_honest() -> None:
    impact = fixture_master_diff_impact()
    assert impact.documents_without_master_version_count == 1
    with pytest.raises(ValidationError, match="below the"):
        fixture_master_diff_impact(documents_scanned=1)
    with pytest.raises(ValidationError, match="both affected and without"):
        fixture_master_diff_impact(documents_without_master_version=("doc-0001",))


def test_impact_documents_are_sorted_unique_and_change_ids_non_empty() -> None:
    doc = fixture_master_diff_impact().documents[0]
    other = doc.model_copy(update={"doc_id": "doc-0000"})
    impact = fixture_master_diff_impact(documents=(doc, AffectedDocument.model_validate(
        other.model_dump())), documents_scanned=5)
    assert [d.doc_id for d in impact.documents] == ["doc-0000", "doc-0001"]
    with pytest.raises(ValidationError, match="repeats doc_id"):
        fixture_master_diff_impact(documents=(doc, doc))
    with pytest.raises(ValidationError):
        AffectedDocument(doc_id="d", extracted_with=H["a"], change_ids=(), action="re_resolve")
    with pytest.raises(ValidationError):
        AffectedDocument(doc_id="d", extracted_with="@current", change_ids=(H["a"],),
                         action="re_extract")
    with pytest.raises(ValidationError):
        AffectedDocument(doc_id="d", extracted_with=H["a"], change_ids=(H["a"],),
                         action="replay")


def test_impact_format_gate() -> None:
    with pytest.raises(UnknownFormatVersion):
        MasterDiffImpact.model_validate(
            {**fixture_master_diff_impact().model_dump(mode="json"), "format_version": 2})


# --- (i) the drift kit -------------------------------------------------------------------------


def test_drift_digest_is_stable_and_published() -> None:
    assert master_contract_digest() == MASTER_CONTRACT_DIGEST
    assert re.fullmatch(r"[0-9a-f]{64}", MASTER_CONTRACT_DIGEST)
    assert kgspin_interface.MASTER_CONTRACT_DIGEST == MASTER_CONTRACT_DIGEST
    assert_master_contract(MASTER_CONTRACT_DIGEST)


def test_drift_field_sets_list_every_master_model() -> None:
    names = set(master_contract_field_sets())
    assert {"MasterSnapshot", "MasterSourceRef", "MasterSourceProgram", "MasterSetRef",
            "PromotionReceipt", "PromotionFloorRow", "PromotionApproval",
            "MasterCurrentPointer", "MasterDiff", "MasterAliasChange", "MasterDiffImpact",
            "AffectedDocument", "ExtractionProvenance", "ExtractDocument", "RunHeader",
            "MasterBinding", "LinkDecision"} <= names
    sets = master_contract_field_sets()
    assert sets["ExtractDocument"] == {"fields": ["master_version"]}
    assert sets["LinkDecision"] == {"fields": ["resolved_with"]}
    assert sets["MasterSnapshot"]["id_excluded"] == ["sets", "snapshot_id"]
    assert "alias_unstoplisted" in sets["MasterAliasChange"]["literals"]["change"]


def test_drift_adding_a_field_changes_the_digest_and_is_named() -> None:
    current = master_contract_field_sets()
    pinned = _without_field(current, "MasterSnapshot", "edit_log_head")
    assert master_contract_digest(pinned) != MASTER_CONTRACT_DIGEST
    with pytest.raises(AssertionError, match="MasterSnapshot: added edit_log_head"):
        assert_master_contract(master_contract_digest(pinned))
    with pytest.raises(AssertionError, match="MasterSnapshot: added edit_log_head"):
        assert_master_contract(pinned)


def test_drift_a_removed_field_is_named_from_a_pinned_structure() -> None:
    pinned = json.loads(json.dumps(master_contract_field_sets()))
    pinned["MasterSnapshot"]["fields"].append("old_field")
    lines = describe_master_contract_drift(pinned)
    assert "MasterSnapshot: removed old_field" in lines


def test_drift_a_new_literal_member_is_named() -> None:
    pinned = json.loads(json.dumps(master_contract_field_sets()))
    pinned["MasterAliasChange"]["literals"]["change"].remove("alias_unstoplisted")
    message = describe_master_contract_drift(master_contract_digest(pinned))
    assert "MasterAliasChange.change: added member alias_unstoplisted" in message


def test_drift_unexplained_digest_lists_fields_not_a_bare_hash() -> None:
    with pytest.raises(AssertionError) as info:
        assert_master_contract("0" * 64)
    text = str(info.value)
    assert text.splitlines()[0].startswith("master contract drift: pinned digest")
    assert "MasterSnapshot: [" in text


def test_drift_restricted_to_the_models_a_consumer_reads() -> None:
    subset = ["MasterSnapshot", "PromotionReceipt"]
    digest = master_contract_digest(master_contract_field_sets(subset))
    assert_master_contract(digest, models=subset)
    with pytest.raises(ValueError, match="not master-contract models"):
        master_contract_field_sets(["NoSuchModel"])


# --- (j) the chain rule ------------------------------------------------------------------------


def test_chain_first_promotion_with_null_parent_passes() -> None:
    assert check_promotion_chain(fixture_promotion_receipt(), None) is None


def test_chain_parent_equal_to_the_pointer_passes() -> None:
    pointer = MasterCurrentPointer(domain="example-domain", snapshot_id=H["e"],
                                   receipt_id=H["d"])
    receipt = fixture_promotion_receipt(parent_snapshot=H["e"], current_before=H["e"])
    assert check_promotion_chain(receipt, pointer) is None


@pytest.mark.parametrize("case", PROMOTION_CHAIN_CASES, ids=lambda c: c.name)
def test_chain_each_break_is_refused(case) -> None:  # type: ignore[no-untyped-def]
    refusal = check_promotion_chain(case.receipt(), case.current())
    assert refusal is not None and refusal.startswith("promotion chain broken")


def test_pointer_shape_is_defined_once() -> None:
    receipt = fixture_promotion_receipt()
    pointer = MasterCurrentPointer(domain=receipt.domain, snapshot_id=receipt.snapshot_id,
                                   receipt_id=receipt.receipt_id)
    assert sorted(MasterCurrentPointer.model_fields) == ["domain", "receipt_id", "snapshot_id"]
    assert MasterCurrentPointer.model_validate_json(pointer.model_dump_json()) == pointer
    with pytest.raises(ValidationError):
        MasterCurrentPointer(domain="d", snapshot_id="@current", receipt_id=H["d"])


# --- (l) additive: 0.54 payloads round-trip; sets outside the id -------------------------------


def test_pre_055_payloads_round_trip_byte_equal() -> None:
    results = dict(round_trip_pre_055_payloads())
    assert results == {name: True for name in (
        "MasterSnapshot", "ExtractionProvenance", "ExtractDocument", "RunHeader",
        "MasterBinding", "LinkDecision")}


def _manifest_fields(**over: object) -> dict:
    data = fixture_master_snapshot().model_dump(mode="json")
    data.pop("snapshot_id")
    data.update(over)
    return data


def test_sets_do_not_move_the_id_d4() -> None:
    plain = fixture_master_snapshot()
    grouped = MasterSnapshot.seal(**_manifest_fields(sets=[
        {"name": "all", "sources": ["source-b", "source-a"]},
        {"name": "a-only", "sources": ["source-a"]}]))
    assert grouped.snapshot_id == plain.snapshot_id
    assert [s.name for s in grouped.sets or ()] == ["a-only", "all"]
    assert grouped.sets and grouped.sets[1].sources == ("source-a", "source-b")
    regrouped = MasterSnapshot.seal(**_manifest_fields(sets=[
        {"name": "other", "sources": ["source-b"]}]))
    assert regrouped.snapshot_id == plain.snapshot_id


def test_sets_absent_from_the_dump_while_none() -> None:
    plain = fixture_master_snapshot()
    for mode in ("json", "python"):
        dumped = plain.model_dump(mode=mode)
        assert "sets" not in dumped and "edit_log_head" not in dumped
    assert "sets" not in plain.model_dump_json()
    grouped = MasterSnapshot.seal(**_manifest_fields(sets=[{"name": "all",
                                                            "sources": ["source-a"]}]))
    assert grouped.model_dump(mode="json")["sets"] == [{"name": "all", "sources": ["source-a"]}]
    assert MasterSnapshot.model_validate_json(grouped.model_dump_json()) == grouped


@pytest.mark.parametrize("sets,match", [
    ([{"name": "all", "sources": ["source-z"]}], "does not declare"),
    ([{"name": "all", "sources": ["source-a"]}, {"name": "all", "sources": ["source-b"]}],
     "repeats set name"),
    ([{"name": "all", "sources": ["source-a", "source-a"]}], "repeats member"),
    ([{"name": "all", "sources": []}], "at least 1"),
    ([{"name": "unknown", "sources": ["source-a"]}], "banned silent constant"),
])
def test_sets_refusals(sets: list, match: str) -> None:
    with pytest.raises(ValidationError, match=match):
        MasterSnapshot.seal(**_manifest_fields(sets=sets))


def test_set_ref_is_a_wire_model() -> None:
    ref = MasterSetRef(name="all", sources=("b", "a"))
    assert ref.sources == ("a", "b")


# --- (m) domain-agnostic -----------------------------------------------------------------------

_INSTANCE_WORDS = re.compile(
    r"\b(edgar|ror|cik|ticker|unicorn|census|nasdaq|nyse|sec|gleif|lei)\b", re.IGNORECASE)
_NEW_SOURCES = ("master_promotion.py", "master_diff.py", "master_contract.py")


@pytest.mark.parametrize("name", _NEW_SOURCES)
def test_new_source_names_no_instance(name: str) -> None:
    text = (Path(kgspin_interface.__file__).parent / name).read_text(encoding="utf-8")
    assert _INSTANCE_WORDS.findall(text) == []


# --- (n) approval sentinel discipline ----------------------------------------------------------


@pytest.mark.parametrize("field", ["words", "session_id", "approver_role", "recorded_by",
                                   "scope"])
@pytest.mark.parametrize("bad", ["", "  ", "unknown", "N/A"])
def test_approval_refuses_blank_or_sentinel(field: str, bad: str) -> None:
    with pytest.raises(ValidationError):
        fixture_promotion_approval(**{field: bad})


def test_approval_refuses_a_naive_datetime_and_stores_utc() -> None:
    with pytest.raises(ValidationError, match="timezone-aware"):
        fixture_promotion_approval(recorded_at=datetime(2026, 11, 1))
    plus2 = timezone(timedelta(hours=2))
    approval = fixture_promotion_approval(recorded_at=datetime(2026, 11, 1, 2, tzinfo=plus2))
    assert approval.recorded_at == datetime(2026, 11, 1, tzinfo=UTC)
    assert approval.recorded_at.utcoffset() == timedelta(0)
    assert approval.model_dump(mode="json")["recorded_at"] == "2026-11-01T00:00:00Z"


def test_approval_fields_are_the_recorded_word_shape() -> None:
    assert sorted(PromotionApproval.model_fields) == [
        "approver_role", "recorded_at", "recorded_by", "ruling_ref", "scope", "session_id",
        "words"]


# --- (o)–(q) edit_log_head ----------------------------------------------------------------------


def test_edit_log_head_moves_the_id() -> None:
    a = MasterSnapshot.seal(**_manifest_fields(edit_log_position=4, edit_log_head=H["a"]))
    b = MasterSnapshot.seal(**_manifest_fields(edit_log_position=4, edit_log_head=H["b"]))
    assert a.snapshot_id != b.snapshot_id
    assert a.snapshot_id == master_snapshot_id(a)
    assert a.model_dump(mode="json")["edit_log_head"] == H["a"]


@pytest.mark.parametrize("over", [
    dict(edit_log_position=3),
    dict(edit_log_position=0, edit_log_head=H["a"]),
])
def test_edit_log_head_set_exactly_when_position_positive(over: dict) -> None:
    with pytest.raises(ValidationError, match="edit_log_head is set exactly when"):
        MasterSnapshot.seal(**_manifest_fields(**over))


def test_edit_log_head_must_be_a_full_digest() -> None:
    with pytest.raises(ValidationError, match="64 lowercase hex"):
        MasterSnapshot.seal(**_manifest_fields(edit_log_position=1, edit_log_head="abc"))


def test_edit_log_head_absent_keeps_the_0_54_id() -> None:
    # The frozen 0.54.0 manifest (round_trip_pre_055_payloads) keeps its stated id: the model
    # recomputes the id on validation and would refuse it otherwise.
    from kgspin_interface.testing import _PRE_055_PAYLOADS

    manifest = MasterSnapshot.model_validate_json(_PRE_055_PAYLOADS["MasterSnapshot"])
    assert manifest.edit_log_head is None and manifest.sets is None
    stated = json.loads(_PRE_055_PAYLOADS["MasterSnapshot"])["snapshot_id"]
    assert manifest.snapshot_id == stated


# --- (j′) / (k) 0.55.1: the generated known-answer vectors -------------------------------------

_REPO = Path(__file__).resolve().parents[1]
_VECTORS = _REPO / "src" / "kgspin_interface" / "schemas" / "master-contract-v1.json"


def test_vectors_file_equals_the_generator_output() -> None:
    assert _VECTORS.read_text(encoding="utf-8") == render_master_contract_json()
    result = subprocess.run([sys.executable, str(_REPO / "scripts" / "gen_master_contract.py"),
                             "--check"], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_vectors_digest_equals_the_release_digest() -> None:
    text = importlib.resources.files("kgspin_interface").joinpath(
        "schemas/master-contract-v1.json").read_text(encoding="utf-8")
    data = json.loads(text)
    assert data["digest"] == MASTER_CONTRACT_DIGEST
    assert data["field_sets"] == master_contract_field_sets()


def test_vectors_ids_are_the_sealing_code_ids() -> None:
    data = json.loads(_VECTORS.read_text(encoding="utf-8"))["vectors"]
    manifest = MasterSnapshot.model_validate(data["manifest"]["wire"])
    receipt = PromotionReceipt.model_validate(data["receipt"]["wire"])
    diff = MasterDiff.model_validate(data["diff"]["wire"])
    assert manifest.snapshot_id == data["manifest"]["snapshot_id"]
    assert receipt.receipt_id == data["receipt"]["receipt_id"]
    assert diff.diff_id == data["diff"]["diff_id"]
    assert [c.change_id for c in diff.changes] == [
        c["change_id"] for c in data["diff"]["changes"]]
    # the manifest exercises every exclusion: program + sets outside, edit_log_head inside
    assert manifest.sets and manifest.edit_log_head
    assert any(s.program for s in manifest.sources)


# Stdlib only: this text runs under `python -I` with no kgspin_interface on the path.
_STDLIB_CHECK = r'''
import hashlib, json, sys

data = json.load(open(sys.argv[1], encoding="utf-8"))
def canon(obj):
    text = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return text.encode("utf-8")
def sha(obj):
    return hashlib.sha256(canon(obj)).hexdigest()
def drop_nulls(obj):
    if isinstance(obj, dict):
        return {k: drop_nulls(v) for k, v in obj.items() if v is not None}
    if isinstance(obj, list):
        return [drop_nulls(v) for v in obj]
    return obj
def payload_from_wire(model, wire):
    sets = data["field_sets"]
    out = drop_nulls(wire)
    for key in sets[model].get("id_excluded", []):
        out.pop(key, None)
    if model == "MasterSnapshot":
        for source in out["sources"]:
            for key in sets["MasterSourceRef"].get("id_excluded", []):
                source.pop(key, None)
        out["sources"] = sorted(out["sources"], key=lambda s: s["name"])
    return out

assert sha(data["field_sets"]) == data["digest"], "digest"
checked = 0
v = data["vectors"]
for name, id_key in (("manifest", "snapshot_id"), ("receipt", "receipt_id"), ("diff", "diff_id")):
    vec = v[name]
    assert sha(vec["id_payload"]) == vec[id_key], name
    assert payload_from_wire(vec["model"], vec["wire"]) == vec["id_payload"], name + " payload"
    checked += 1
for change, wire in zip(v["diff"]["changes"], v["diff"]["wire"]["changes"]):
    assert sha(change["id_payload"]) == change["change_id"] == wire["change_id"]
    assert payload_from_wire("MasterAliasChange", wire) == change["id_payload"]
    checked += 1
assert "kgspin_interface" not in sys.modules and "pydantic" not in sys.modules
print("stdlib vectors OK", checked)
'''


def test_vectors_reproducible_with_the_stdlib_alone() -> None:
    result = subprocess.run([sys.executable, "-I", "-c", _STDLIB_CHECK, str(_VECTORS)],
                            capture_output=True, text=True, cwd="/")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "stdlib vectors OK 5"


def test_vectors_name_no_instance() -> None:
    assert _INSTANCE_WORDS.findall(_VECTORS.read_text(encoding="utf-8")) == []
