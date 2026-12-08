"""0.58.0: the master-growth contract shapes — vocabulary, criteria, candidate
list, master state, decision record, canonical bytes, vectors, drift kit.

No behaviour is tested here beyond
validation and id derivation: matching and admission are core's.
"""

from __future__ import annotations

import hashlib
import json
import random
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

import kgspin_interface
from kgspin_interface.exceptions import UnknownFormatVersion
from kgspin_interface.master_binding import (
    BINDING_RULES,
    binding_state_summary,
    is_binding_state_summary,
)
from kgspin_interface.master_contract import (
    CANONICAL_FORM,
    MASTER_CONTRACT_DIGEST,
    MASTER_LAYER_MODELS,
    describe_master_contract_drift,
    known_answer_vectors,
)
from kgspin_interface.master_diff import MasterAliasChange
from kgspin_interface.master_growth import (
    AUTHORITY_MODES,
    GROWN_ALIAS_KIND,
    GROWN_AUTHORITY_MODE,
    GROWTH_EDIT_OPS,
    GROWTH_STEPS,
    CandidateScore,
    GrowthAdmissionRule,
    GrowthCandidate,
    GrowthCandidateSet,
    GrowthDecision,
    GrowthLogEntryRef,
    GrowthMatchRule,
    GrowthShortNameRule,
    MasterGrowthCriteria,
    MasterStateRef,
    TypeGrowthDeclaration,
    grown_master_id,
    growth_decision_criteria_conflict,
    growth_decision_id,
    growth_decision_input_conflict,
)
from kgspin_interface.testing import (
    FIXTURE_BIND_MASTER_VERSION,
    FIXTURE_MASTER_ID,
    fixture_growth_candidate_set,
    fixture_growth_criteria,
    fixture_growth_decision,
    fixture_master_state,
)

REPO = Path(__file__).resolve().parents[1]
VECTORS = REPO / "src" / "kgspin_interface" / "schemas" / "master-contract-v1.json"
FIELD_SETS_0571 = REPO / "tests" / "fixtures" / "master-contract-field-sets-0.57.1.json"
DIGEST_0571 = "0d931b51dafc10af1e9cc08821ccb6faa2b50280c08f28cf64e053afc2d03047"

GROWTH_MODELS = (TypeGrowthDeclaration, MasterGrowthCriteria, GrowthMatchRule,
                 GrowthShortNameRule, GrowthAdmissionRule, MasterStateRef, GrowthLogEntryRef,
                 GrowthCandidate, GrowthCandidateSet, CandidateScore, GrowthDecision)


def _criteria_fields(**changes: Any) -> dict[str, Any]:
    data = fixture_growth_criteria().model_dump(mode="json")
    data.pop("criteria_hash")
    for key, value in changes.items():
        if "." in key:
            outer, inner = key.split(".")
            data[outer] = {**data[outer], inner: value}
        else:
            data[key] = value
    return data


def _decision_fields(step: str = "fuzzy_alias", **changes: Any) -> dict[str, Any]:
    data = fixture_growth_decision(step).model_dump(mode="json")
    data.pop("decision_id")
    data.update(changes)
    return data


# --- vocabulary and criteria -------------------------------------------------------------------


def test_authority_mode_members() -> None:
    assert AUTHORITY_MODES == ("curated", "grown")
    assert GROWN_AUTHORITY_MODE == "grown"
    assert GROWTH_STEPS == ("exact_alias", "fuzzy_alias", "admitted", "none")
    assert GROWTH_EDIT_OPS == ("alias.grow", "master.create")
    assert GROWN_ALIAS_KIND == "grown"
    assert TypeGrowthDeclaration(entity_type="T").mode == "curated"  # absent = curated
    for name in ("AuthorityMode", "GROWN_AUTHORITY_MODE", "GROWTH_EDIT_OPS", "GrowthDecision",
                 "MasterGrowthCriteria", "GrowthCandidateSet", "MasterStateRef"):
        assert name in kgspin_interface.__all__, name


def test_grown_requires_criteria_name() -> None:
    ok = TypeGrowthDeclaration(entity_type="T", mode="grown", criteria="c", type_family="F")
    assert ok.criteria == "c"
    with pytest.raises(ValidationError, match="criteria is set if and only if"):
        TypeGrowthDeclaration(entity_type="T", mode="grown", type_family="F")
    with pytest.raises(ValidationError, match="type_family is set if and only if"):
        TypeGrowthDeclaration(entity_type="T", mode="grown", criteria="c")
    with pytest.raises(ValidationError, match="criteria is set if and only if"):
        TypeGrowthDeclaration(entity_type="T", criteria="c")
    with pytest.raises(ValidationError):
        TypeGrowthDeclaration(entity_type="T", mode="frozen")  # closed vocabulary


@pytest.mark.parametrize("key, value", [
    ("match.threshold_ppm", 0.85),           # a float
    ("match.threshold_ppm", 1_000_001),      # above one whole
    ("match.margin_ppm", -1),
    ("match.margin_ppm", True),               # a bool is not an integer here
    ("short_name.threshold_ppm", "1000000"),  # a string
])
def test_criteria_scores_are_ppm_integers(key: str, value: Any) -> None:
    with pytest.raises(ValidationError):
        MasterGrowthCriteria.seal(**_criteria_fields(**{key: value}))
    # and the same through JSON (no float survives a JSON round trip either)
    with pytest.raises(ValidationError):
        MasterGrowthCriteria.seal(**json.loads(json.dumps(_criteria_fields(**{key: value}))))


def test_criteria_hash_is_derived() -> None:
    criteria = fixture_growth_criteria()
    assert len(criteria.criteria_hash) == 64
    stated = {**criteria.model_dump(mode="json"), "criteria_hash": "0" * 64}
    with pytest.raises(ValueError, match="derived, never stated"):
        MasterGrowthCriteria.model_validate(stated)
    with pytest.raises(TypeError):
        MasterGrowthCriteria.seal(**criteria.model_dump(mode="json"))
    assert MasterGrowthCriteria.model_validate(criteria.model_dump(mode="json")) == criteria
    other = fixture_growth_criteria(version="v2-placeholder")
    assert other.criteria_hash != criteria.criteria_hash
    assert criteria.of_record is False  # placeholder, not of record


def test_criteria_threshold_short_name_stricter() -> None:
    with pytest.raises(ValidationError, match="short name is never matched more loosely"):
        MasterGrowthCriteria.seal(**_criteria_fields(**{"short_name.threshold_ppm": 800_000}))
    with pytest.raises(ValidationError, match="short name is never matched more loosely"):
        MasterGrowthCriteria.seal(**_criteria_fields(**{"short_name.margin_ppm": 50_000}))
    # admission: the common-word list is pinned when single tokens need to be uncommon
    with pytest.raises(ValidationError, match="common_words_hash"):
        MasterGrowthCriteria.seal(**_criteria_fields(**{"admission.common_words_hash": None}))
    with pytest.raises(ValidationError):
        MasterGrowthCriteria.seal(**_criteria_fields(**{"admission.min_relationships": 0}))
    with pytest.raises(UnknownFormatVersion):
        MasterGrowthCriteria.seal(**_criteria_fields(format_version=2))


# --- the candidate list ------------------------------------------------------------------------


def test_candidates_sorted_canonically() -> None:
    base = fixture_growth_candidate_set()
    shuffled = list(base.candidates)
    random.Random(7).shuffle(shuffled)
    again = fixture_growth_candidate_set(candidates=tuple(reversed(shuffled)))
    assert [c.search_rank for c in base.candidates] == [1, 2]
    assert again.model_dump_json() == base.model_dump_json()
    # aliases are stored sorted and unique, names NFC as written (no casefold)
    cand = GrowthCandidate(master_id="m", canonical_name="Café", aliases=("b", "a"),
                           entity_type="T", type_family="F", search_rank=1)
    assert cand.aliases == ("a", "b") and cand.canonical_name == "Café"
    with pytest.raises(ValidationError, match="repeats"):
        GrowthCandidate(master_id="m", canonical_name="n", aliases=("a", "a"),
                        entity_type="T", type_family="F", search_rank=1)
    with pytest.raises(ValidationError, match="ranks"):
        fixture_growth_candidate_set(candidates=tuple(
            c.model_copy(update={"search_rank": 3}) if c.search_rank == 2 else c
            for c in base.candidates))


def test_candidate_duplicate_master_refused() -> None:
    base = fixture_growth_candidate_set()
    dup = base.candidates[0].model_copy(update={"search_rank": 3})
    with pytest.raises(ValidationError, match="repeats master"):
        fixture_growth_candidate_set(candidates=(*base.candidates, dup))


def test_candidate_outside_family_refused() -> None:
    base = fixture_growth_candidate_set()
    stray = base.candidates[1].model_copy(update={"type_family": "OTHER-FAMILY"})
    with pytest.raises(ValidationError, match="outside type family"):
        fixture_growth_candidate_set(candidates=(base.candidates[0], stray))
    # same family, another sub-type: allowed
    subtype = base.candidates[1].model_copy(update={"entity_type": "ORGANIZATION_SUBTYPE"})
    assert fixture_growth_candidate_set(candidates=(base.candidates[0], subtype))


def test_empty_candidate_set_valid() -> None:
    empty = fixture_growth_candidate_set(candidates=())
    assert empty.candidates == ()
    with pytest.raises(UnknownFormatVersion):
        GrowthCandidateSet.model_validate({**empty.model_dump(mode="json"), "format_version": 9})


# --- the decision record and the master state --------------------------------------------------


@pytest.mark.parametrize("step", ["exact_alias", "fuzzy_alias", "admitted", "none", "ambiguous"])
def test_decision_step_invariants(step: str) -> None:
    good = fixture_growth_decision(step)
    assert GrowthDecision.model_validate(good.model_dump(mode="json")) == good
    entry = GrowthLogEntryRef(op="alias.grow", position=1, line_sha256="6" * 64)
    moved = fixture_master_state(1, "6" * 64)
    bad: list[dict[str, Any]] = [
        {"state": "unmastered:no_match"} if good.state == "bound" else {"state": "bound"},
        {"master_after": fixture_master_state(snapshot_id="e" * 64)},
    ]
    if good.growth_log_entry is None:
        bad += [{"growth_log_entry": entry.model_dump()},
                {"master_after": moved.model_dump()}]
    else:
        other_op = "master.create" if good.growth_log_entry.op == "alias.grow" else "alias.grow"
        bad += [{"growth_log_entry": None},
                {"growth_log_entry": {**good.growth_log_entry.model_dump(), "op": other_op}},
                {"master_after": good.master_before.model_dump()},
                {"growth_log_entry": {**good.growth_log_entry.model_dump(),
                                      "line_sha256": "1" * 64}}]
    if step == "fuzzy_alias":
        tie = [c.model_dump() for c in good.candidates]
        tie[1]["score_ppm"] = tie[0]["score_ppm"]
        bad += [{"candidates": tie},                                  # a tie is ambiguous
                {"resulting_id": "master-0002"}]                      # not the top candidate
    if step == "admitted":
        bad.append({"resulting_id": FIXTURE_MASTER_ID})              # a candidate, not new
    if step == "ambiguous":
        bad.append({"candidates": []})
    if good.state == "bound":
        bad.append({"resulting_id": fixture_growth_decision("none").resulting_id})
    else:
        bad.append({"resulting_id": FIXTURE_MASTER_ID})
    for change in bad:
        with pytest.raises(ValidationError):
            GrowthDecision.seal(**_decision_fields(step, **change))


def test_decision_id_is_derived() -> None:
    decision = fixture_growth_decision()
    assert decision.decision_id == growth_decision_id(decision)
    with pytest.raises(ValueError, match="derived, never stated"):
        GrowthDecision.model_validate({**decision.model_dump(mode="json"),
                                       "decision_id": "0" * 64})
    with pytest.raises(TypeError):
        GrowthDecision.seal(**decision.model_dump(mode="json"))
    assert decision.rule == "fuzzy_alias"
    assert fixture_growth_decision("admitted").rule == "grown_entity"
    assert fixture_growth_decision("none").rule is None
    assert growth_decision_criteria_conflict(decision, fixture_growth_criteria()) is None
    assert growth_decision_criteria_conflict(
        decision, fixture_growth_criteria(version="v9")) is not None
    assert growth_decision_input_conflict(decision, fixture_growth_candidate_set()) is None
    assert growth_decision_input_conflict(
        decision, fixture_growth_candidate_set(entity_id="obj-0002")) is not None


def test_decision_resulting_id_provisional_when_unbound() -> None:
    from kgspin_interface.master_binding import parse_provisional_id

    for step in ("none", "ambiguous"):
        decision = fixture_growth_decision(step)
        parsed = parse_provisional_id(decision.resulting_id)
        assert parsed is not None and parsed[0] == decision.entity_type
    wrong_type = fixture_growth_decision("none").resulting_id.replace("ORGANIZATION", "OTHER", 1)
    with pytest.raises(ValidationError, match="provisional id of type"):
        GrowthDecision.seal(**_decision_fields("none", resulting_id=wrong_type))


def test_master_state_ref_head_iff_position() -> None:
    assert MasterStateRef(snapshot_id=FIXTURE_BIND_MASTER_VERSION, growth_log_position=0)
    with pytest.raises(ValidationError, match="set exactly when"):
        MasterStateRef(snapshot_id=FIXTURE_BIND_MASTER_VERSION, growth_log_position=1)
    with pytest.raises(ValidationError, match="set exactly when"):
        MasterStateRef(snapshot_id=FIXTURE_BIND_MASTER_VERSION, growth_log_position=0,
                       growth_log_head="1" * 64)
    with pytest.raises(ValidationError):
        MasterStateRef(snapshot_id="@current", growth_log_position=0)  # never a pointer


def test_decision_format_gate() -> None:
    data = fixture_growth_decision().model_dump(mode="json")
    with pytest.raises(UnknownFormatVersion):
        GrowthDecision.model_validate({**data, "format_version": 2})
    with pytest.raises(ValidationError):
        GrowthDecision.model_validate({**data, "unexpected": 1})  # extra="forbid"


# --- canonical bytes and vectors ---------------------------------------------------------------


def _canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def _drop_nulls(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _drop_nulls(v) for k, v in obj.items() if v is not None}
    if isinstance(obj, list):
        return [_drop_nulls(v) for v in obj]
    return obj


def test_vectors_recompute_with_stdlib() -> None:
    shipped = json.loads(VECTORS.read_text("utf-8"))
    assert shipped == json.loads(json.dumps(known_answer_vectors()))
    vectors = shipped["vectors"]
    for name, id_field, excluded in (("criteria", "criteria_hash", ("criteria_hash",)),
                                     ("decision_alias", "decision_id", ("decision_id",)),
                                     ("decision_created", "decision_id", ("decision_id",)),
                                     ("candidate_set", "sha256", ())):
        vector = vectors[name]
        payload = {k: v for k, v in _drop_nulls(vector["wire"]).items() if k not in excluded}
        assert payload == vector["id_payload"], name
        digest = hashlib.sha256(_canonical(payload)).hexdigest()
        assert digest == vector[id_field], name
        if id_field != "sha256":
            assert vector["wire"][id_field] == digest, name
    assert "growth_rule" in CANONICAL_FORM


def test_dump_bytes_independent_of_input_order() -> None:
    decision = fixture_growth_decision()
    flipped = GrowthDecision.seal(**_decision_fields(
        candidates=[c.model_dump() for c in reversed(decision.candidates)]))
    assert flipped.model_dump_json() == decision.model_dump_json()
    assert flipped.decision_id == decision.decision_id
    cset = fixture_growth_candidate_set()
    flipped_set = fixture_growth_candidate_set(candidates=tuple(reversed(cset.candidates)))
    assert flipped_set.model_dump_json() == cset.model_dump_json()
    # names as written: NFC only, so an NFD spelling gives the same bytes
    nfd = fixture_growth_candidate_set(name="Exemple Organisatión")
    nfc = fixture_growth_candidate_set(name="Exemple Organisatión")
    assert nfd.model_dump_json() == nfc.model_dump_json()
    # ...and nothing else: case and spacing are kept (cleansing never makes two names equal)
    assert (fixture_growth_candidate_set(name="example organisation").model_dump_json()
            != cset.model_dump_json())


def _schema_types(node: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(node, dict):
        if isinstance(node.get("type"), str):
            found.add(node["type"])
        for value in node.values():
            found |= _schema_types(value)
    elif isinstance(node, list):
        for value in node:
            found |= _schema_types(value)
    return found


@pytest.mark.parametrize("model", GROWTH_MODELS, ids=lambda m: m.__name__)
def test_no_float_in_hashed_shapes(model: type) -> None:
    assert "number" not in _schema_types(model.model_json_schema())  # type: ignore[attr-defined]
    assert model in MASTER_LAYER_MODELS


# --- vocabulary members on existing models -----------------------------------------------------


def test_binding_rule_new_members_summarise() -> None:
    assert BINDING_RULES[-2:] == ("fuzzy_alias", "grown_entity")
    for rule in ("fuzzy_alias", "grown_entity"):
        summary = binding_state_summary("bound", rule)
        assert summary == f"bound:{rule}"
        assert is_binding_state_summary(summary)
    assert not is_binding_state_summary("bound:alias_grown")


def test_change_kind_alias_grown_rules() -> None:
    change = MasterAliasChange.seal(change="alias_grown", master_id="m", surface="s",
                                    alias_kind_after=GROWN_ALIAS_KIND)
    assert change.change == "alias_grown"
    for bad in ({"alias_kind_after": None}, {"master_id": None},
                {"alias_kind_after": "identity-kind"},
                {"alias_kind_before": "x"}):
        fields = {"change": "alias_grown", "master_id": "m", "surface": "s",
                  "alias_kind_after": GROWN_ALIAS_KIND, **bad}
        with pytest.raises(ValidationError):
            MasterAliasChange.seal(**fields)


def test_change_kind_master_created_rules() -> None:
    change = MasterAliasChange.seal(change="master_created", master_id="m", surface="Name")
    assert change.change == "master_created"
    for bad in ({"master_id": None}, {"alias_kind_after": "grown"},
                {"alias_kind_before": "grown"}, {"merged_into": "n"}):
        with pytest.raises(ValidationError):
            MasterAliasChange.seal(**{"change": "master_created", "master_id": "m",
                                      "surface": "Name", **bad})


# --- the drift kit -----------------------------------------------------------------------------


def test_drift_from_0571_names_additions() -> None:
    pinned = json.loads(FIELD_SETS_0571.read_text("utf-8"))
    lines = describe_master_contract_drift(pinned)
    assert lines and lines[0].startswith("master contract drift:")
    body = lines[1:]
    assert not [line for line in body if "removed" in line or "no longer" in line]
    for expected in (
        "MasterAliasChange.change: added member alias_grown",
        "MasterAliasChange.change: added member master_created",
        "MasterBinding.rule: added member fuzzy_alias",
        "MasterBinding.rule: added member grown_entity",
        "IngestRequest: added master_growth",
        "IngestResult: added growth_by_step",
        "IngestResult: added master_after",
    ):
        assert expected in body, expected
    for model in ("GrowthDecision", "MasterGrowthCriteria", "GrowthCandidateSet",
                  "MasterStateRef", "TypeGrowthDeclaration", "BindingRecord"):
        assert any(line.startswith(f"{model}: added model") for line in body), model
    assert describe_master_contract_drift(DIGEST_0571)[0].startswith("master contract drift")
    assert MASTER_CONTRACT_DIGEST != DIGEST_0571
    assert kgspin_interface.__version__ == "0.59.0"


# --- the grown master id ----------------------------------------------------------------------

#: Known answer: sha256 of the canonical JSON
#: {"authority":"grown","name":"northwind example trust","type_family":"ORG"},
#: computed with hashlib + json alone.
GROWN_ID_KNOWN = "grown:6638f6fcf750eacce5aa5b069431fec170e91a851cc7883237929ed3389a9dc0"


def test_grown_master_id_known_answer() -> None:
    assert grown_master_id("grown", "ORG", "Northwind Example Trust") == GROWN_ID_KNOWN
    payload = {"authority": "grown", "name": "northwind example trust", "type_family": "ORG"}
    assert "grown:" + hashlib.sha256(_canonical(payload)).hexdigest() == GROWN_ID_KNOWN
    # engine-normalised name: case, spacing and NFC do not change the id
    assert grown_master_id("grown", "ORG", "  NORTHWIND   example Trust ") == GROWN_ID_KNOWN
    # the vectors file carries the same rule
    vector = json.loads(VECTORS.read_text("utf-8"))["vectors"]["grown_master_id"]
    assert vector["master_id"] == GROWN_ID_KNOWN
    assert vector["master_id"] == vector["inputs"]["authority"] + ":" + hashlib.sha256(
        _canonical(vector["id_payload"])).hexdigest()


def test_grown_master_id_has_no_base_snapshot() -> None:
    import inspect

    assert list(inspect.signature(grown_master_id).parameters) == [
        "authority", "type_family", "name"]
    assert grown_master_id("grown", "ORG", "X Y") != grown_master_id("grown", "OTHER", "X Y")
    assert grown_master_id("grown", "ORG", "X Y") != grown_master_id("auth2", "ORG", "X Y")
    for bad in ("", "a:b", "prov"):
        with pytest.raises(ValueError):
            grown_master_id(bad, "ORG", "X Y")


def test_fake_mints_grown_ids_with_the_rule() -> None:
    from kgspin_interface.testing import (
        FIXTURE_GROWN_AUTHORITY,
        FIXTURE_GROWTH_FAMILY,
        GROWTH_CASES,
        FixtureChunker,
        InMemoryIngest,
    )

    case = GROWTH_CASES[1]  # entity created
    store = InMemoryIngest("fake/fake", chunker=FixtureChunker(), binder=case.binder())
    store.ingest_master(case.master_set(), "fake/fake")
    case.run(store, "fake/fake")
    record = store.bindings_of_record["doc-0001"]["obj-0001"]
    want = grown_master_id(FIXTURE_GROWN_AUTHORITY, FIXTURE_GROWTH_FAMILY,
                           "Northwind Example Trust")
    assert record.binding.master_id == record.growth_decision.resulting_id == want == \
        GROWN_ID_KNOWN
    assert fixture_growth_decision("admitted").resulting_id == GROWN_ID_KNOWN
