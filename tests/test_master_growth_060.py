"""0.60.0: the master-growth contract shapes, format 2 — settings and their resolution, the
type family, the candidate set, the decision record, the output block, canonical bytes,
vectors and the drift kit.

No behaviour is tested here beyond validation, ordering and id derivation: matching,
admission and holding are core's.
"""

from __future__ import annotations

import hashlib
import json
import random
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

import kgspin_interface
from kgspin_interface.exceptions import UnknownFormatVersion
from kgspin_interface.master_binding import (
    BINDING_RULES,
    EVIDENCE_SOURCES,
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
    DECISION_ID_EXCLUDED_CANDIDATE_FIELDS,
    GROWN_ALIAS_KIND,
    GROWN_AUTHORITY,
    GROWTH_CANDIDATE_CEILING,
    GROWTH_EDIT_OPS,
    GROWTH_LOG_OPS,
    GROWTH_MODES,
    GROWTH_OFF,
    GROWTH_REASONS,
    GROWTH_REFUSAL_REASONS,
    GROWTH_SETTINGS_FORMAT,
    GROWTH_STEPS,
    HOLD_MIN_RELATIONSHIPS,
    MATCH_MARGIN_PPM,
    PPM,
    SHORT_NAME_MAX_TOKENS,
    AdmissionSettings,
    AdmissionTest,
    CandidateScore,
    GrowthCandidate,
    GrowthCandidateSet,
    GrowthDecision,
    GrowthInput,
    GrowthLogEntryRef,
    GrowthOutput,
    GrowthRefused,
    GrowthWrite,
    HeldEvidence,
    HeldRow,
    MakerCount,
    MakerObservation,
    MasterGrowthSettings,
    MasterStateRef,
    MatchSettings,
    ScoreScale,
    candidate_order_key,
    decimal_text,
    decimal_to_ppm,
    exact_number,
    grown_master_id,
    growth_decision_id,
    growth_decision_input_conflict,
    growth_settings_types,
    master_growth_settings_hash,
    rank_candidates,
    resolve_master_growth,
    source_score_ppm,
    type_family_of,
)
from kgspin_interface.testing import (
    FIXTURE_BIND_MASTER_VERSION,
    FIXTURE_GENRE,
    FIXTURE_GROWTH_FAMILY,
    FIXTURE_GROWTH_TYPE,
    FIXTURE_MASTER_ID,
    FIXTURE_MASTER_ID_B,
    fixture_growth_candidate_set,
    fixture_growth_decision,
    fixture_growth_output,
    fixture_growth_settings,
    fixture_growth_settings_source,
    fixture_master_state,
)
from tests.synthetic_artifact import synthetic_artifact

REPO = Path(__file__).resolve().parents[1]
VECTORS = REPO / "src" / "kgspin_interface" / "schemas" / "master-contract-v1.json"
FIELD_SETS_0571 = REPO / "tests" / "fixtures" / "master-contract-field-sets-0.57.1.json"
FIELD_SETS_0591 = REPO / "tests" / "fixtures" / "master-contract-field-sets-0.59.1.json"
DIGEST_0571 = "0d931b51dafc10af1e9cc08821ccb6faa2b50280c08f28cf64e053afc2d03047"
DIGEST_0591 = "22a2df3d85f580cf17735a98b3539ed23d628022f48e7eb9be3062a35ef14293"

GROWTH_MODELS = (MasterGrowthSettings, MatchSettings, AdmissionSettings, MasterStateRef,
                 GrowthLogEntryRef, MakerCount, HeldEvidence, GrowthCandidate,
                 GrowthCandidateSet, GrowthInput, CandidateScore, AdmissionTest, GrowthDecision,
                 GrowthWrite, HeldRow, MakerObservation, GrowthOutput)
CASES = ("exact_alias", "fuzzy_alias", "admitted", "none", "ambiguous", "held")


def _canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def _drop_nulls(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _drop_nulls(v) for k, v in obj.items() if v is not None}
    if isinstance(obj, list):
        return [_drop_nulls(v) for v in obj]
    return obj


def _decision_fields(case: str = "fuzzy_alias", **changes: Any) -> dict[str, Any]:
    data = fixture_growth_decision(case).model_dump(mode="json")
    data.pop("decision_id")
    data.update(changes)
    return data


def _grown(name: str) -> str:
    return grown_master_id(GROWN_AUTHORITY, FIXTURE_GROWTH_FAMILY, name)


# --- vocabulary and fixed defaults -------------------------------------------------------------


def test_vocabulary_and_fixed_defaults() -> None:
    assert GROWTH_MODES == ("grow", "snap_only", "off")
    assert GROWTH_STEPS == ("exact_alias", "fuzzy_alias", "admitted", "none")
    assert GROWTH_EDIT_OPS == ("alias.grow", "master.create")
    assert GROWTH_LOG_OPS == ("alias.grow", "master.create", "held", "maker.observe")
    assert len(GROWTH_REASONS) == 10 and "admission_held" in GROWTH_REASONS
    assert GROWTH_REFUSAL_REASONS == ("growth_refused", "settings_refused", "genre_missing",
                                      "candidate_overflow", "source_lookup_only",
                                      "makers_not_supplied")
    assert (GROWN_AUTHORITY, MATCH_MARGIN_PPM, SHORT_NAME_MAX_TOKENS, HOLD_MIN_RELATIONSHIPS,
            GROWTH_CANDIDATE_CEILING) == ("grown", 100_000, 1, 1, 128)
    assert GROWN_ALIAS_KIND == "grown"
    assert "growth" in EVIDENCE_SOURCES
    for name in ("MasterGrowthSettings", "resolve_master_growth", "type_family_of",
                 "GrowthOutput", "CandidateStore", "CandidateLookup", "GrowthRefused"):
        assert name in kgspin_interface.__all__, name
    for gone in ("TypeGrowthDeclaration", "MasterGrowthCriteria", "AuthorityMode",
                 "GrowthShortNameRule", "GrowthAdmissionRule", "GrowthMatchRule",
                 "growth_decision_criteria_conflict", "master_growth_criteria_hash"):
        assert gone not in kgspin_interface.__all__, gone
        assert not hasattr(kgspin_interface.master_growth, gone), gone


def test_refusal_carries_a_closed_reason() -> None:
    refused = GrowthRefused("genre_missing", "no genre")
    assert isinstance(refused, ValueError) and refused.reason == "genre_missing"
    with pytest.raises(ValueError, match="is not one of"):
        GrowthRefused("something_else", "x")


# --- settings ----------------------------------------------------------------------------------


@pytest.mark.parametrize("value, ppm", [(0.85, 850_000), (0.850000, 850_000), (1, 1_000_000),
                                         (0, 0), (0.000001, 1), (0.5, 500_000)])
def test_decimal_settings_become_ppm(value: Any, ppm: int) -> None:
    assert decimal_to_ppm(value, "x") == ppm


@pytest.mark.parametrize("value", [0.8500001, 1.5, -0.1, True, "0.85", None, float("nan"),
                                   float("inf"), 1e-7])
def test_decimal_settings_refused(value: Any) -> None:
    with pytest.raises(GrowthRefused) as info:
        decimal_to_ppm(value, "match.threshold")
    assert info.value.reason == "settings_refused"


def test_equal_decimals_hash_equal() -> None:
    a = fixture_growth_settings()
    b = fixture_growth_settings(match={"threshold": 0.850000, "maker_must_agree": False})
    assert a == b and master_growth_settings_hash(a) == master_growth_settings_hash(b)
    assert a.match is not None and a.match.threshold_ppm == 850_000
    c = fixture_growth_settings(match={"threshold": 0.86, "maker_must_agree": False})
    assert master_growth_settings_hash(c) != master_growth_settings_hash(a)
    # the hash is sha256 of the canonical ppm JSON, None fields dropped
    payload = {"mode": "grow", "match": {"threshold_ppm": 850_000, "ranking": "core",
                                         "maker_must_agree": False},
               "admission": {"min_documents": 1, "min_genres": 1,
                             "min_same_maker_documents": 0}}
    assert master_growth_settings_hash(a) == hashlib.sha256(_canonical(payload)).hexdigest()


@pytest.mark.parametrize("record, needle", [
    ({"mode": "grow", "match": {"threshold": 0.85, "maker_must_agree": True}}, "admission"),
    ({"mode": "snap_only", "match": {"threshold": 0.85, "maker_must_agree": True},
      "admission": {"min_documents": 1, "min_genres": 1, "min_same_maker_documents": 0}},
     "admission"),
    ({"mode": "snap_only"}, "match"),
    ({"mode": "off", "match": {"threshold": 0.85, "maker_must_agree": True}}, "match"),
    ({"mode": "frozen"}, "mode"),
    ({"mode": "snap_only", "match": {"threshold": 0.85}}, "maker_must_agree"),
    ({"mode": "snap_only", "match": {"threshold": 0.85, "maker_must_agree": True,
                                     "ranking": "blend"}}, "blend_weight"),
    ({"mode": "snap_only", "match": {"threshold": 0.85, "maker_must_agree": True,
                                     "blend_weight": 0.5}}, "blend_weight"),
    ({"mode": "snap_only", "match": {"threshold": 0.85, "maker_must_agree": True,
                                     "ranking": "vector"}}, "ranking"),
    ({"mode": "snap_only", "match": {"threshold": 0.85, "maker_must_agree": True,
                                     "margin": 0.1}}, "unknown key"),
    ({"mode": "grow", "match": {"threshold": 0.85, "maker_must_agree": True},
      "admission": {"min_documents": 0, "min_genres": 1, "min_same_maker_documents": 0}},
     "min_documents"),
    ({"mode": "grow", "match": {"threshold": 0.85, "maker_must_agree": True},
      "admission": {"min_documents": 1, "min_genres": 1, "min_same_maker_documents": 0,
                    "min_sources": 1}}, "unknown key"),
    ({"mode": "grow", "match": {"threshold": 0.85, "maker_must_agree": "yes"},
      "admission": {"min_documents": 1, "min_genres": 1, "min_same_maker_documents": 0}},
     "maker_must_agree"),
    ({"mode": "snap_only", "match": {"threshold": 0.85, "maker_must_agree": True},
      "authority": "other"}, "unknown key"),
    ({"mode": "snap_only", "match": {"threshold_ppm": 850_000, "maker_must_agree": True}},
     "unknown key"),
    ("grow", "mapping"),
])
def test_settings_record_refusals(record: Any, needle: str) -> None:
    with pytest.raises(GrowthRefused, match=needle) as info:
        MasterGrowthSettings.from_source(record)
    assert info.value.reason == "settings_refused"


def test_settings_ranking_and_blend() -> None:
    blend = MasterGrowthSettings.from_source({
        "mode": "snap_only", "match": {"threshold": 0.9, "maker_must_agree": True,
                                       "ranking": "blend", "blend_weight": 0.25}})
    assert blend.match is not None
    assert (blend.match.ranking, blend.match.blend_weight_ppm) == ("blend", 250_000)
    source = MasterGrowthSettings.from_source({
        "mode": "snap_only", "match": {"threshold": 0.9, "maker_must_agree": True,
                                       "ranking": "source"}})
    assert source.match is not None and source.match.blend_weight_ppm is None
    assert MasterGrowthSettings(mode="off") == GROWTH_OFF
    # the model round-trips its own ppm dump; settings are frozen
    assert MasterGrowthSettings.model_validate(blend.model_dump()) == blend
    with pytest.raises(ValidationError):
        blend.mode = "off"  # type: ignore[misc]


def _types(**by_genre: Any) -> dict[str, Any]:
    return {FIXTURE_GROWTH_TYPE: {
        "master_growth": {"mode": "snap_only",
                          "match": {"threshold": 0.85, "maker_must_agree": True}},
        "master_growth_by_genre": by_genre}}


def test_resolve_genre_record_replaces_the_base() -> None:
    grow = fixture_growth_settings_source()
    types = {**_types(news_like=grow), "LOCATION": {}}
    base = resolve_master_growth(types, "other_genre")
    assert base[FIXTURE_GROWTH_TYPE].mode == "snap_only"
    assert base["LOCATION"] == GROWTH_OFF  # absent = off
    news = resolve_master_growth(types, "news_like")
    assert news[FIXTURE_GROWTH_TYPE] == fixture_growth_settings()  # replaced whole
    assert list(news) == sorted(types)
    # genres of record, when given, are checked; every record is read, used or not
    resolve_master_growth(types, "news_like", genres_of_record={"news_like", "other_genre"})
    with pytest.raises(GrowthRefused, match="not a genre id of record"):
        resolve_master_growth(types, "news_like", genres_of_record={"other_genre"})
    with pytest.raises(GrowthRefused, match="settings_refused"):
        resolve_master_growth(_types(unused={"mode": "grow"}), "other_genre")


@pytest.mark.parametrize("types, genre, reason", [
    (_types(), None, "genre_missing"),
    (_types(), "  ", "genre_missing"),
    (_types(news_like={**fixture_growth_settings_source(), "authority": "grown"}), "news_like",
     "settings_refused"),
    ({FIXTURE_GROWTH_TYPE: {"master_growth": None, "extra": 1}}, "g", "settings_refused"),
    ({FIXTURE_GROWTH_TYPE: "grow"}, "g", "settings_refused"),
    ({FIXTURE_GROWTH_TYPE: {"master_growth_by_genre": ["g"]}}, "g", "settings_refused"),
    ({FIXTURE_GROWTH_TYPE: {"master_growth_by_genre": {" ": {"mode": "off"}}}}, "g",
     "settings_refused"),
    ({" ": {}}, "g", "settings_refused"),
])
def test_resolve_refusals(types: Any, genre: Any, reason: str) -> None:
    with pytest.raises(GrowthRefused) as info:
        resolve_master_growth(types, genre)
    assert info.value.reason == reason
    if "authority" in json.dumps(types):
        assert "authority is fixed per type" in info.value.detail


def test_settings_file_format() -> None:
    data = {"format": GROWTH_SETTINGS_FORMAT, "types": _types()}
    assert growth_settings_types(data) == _types()
    for bad in ({"format": "other/1", "types": {}}, {"format": GROWTH_SETTINGS_FORMAT},
                {"format": GROWTH_SETTINGS_FORMAT, "types": {}, "extra": 1},
                {"format": GROWTH_SETTINGS_FORMAT, "types": []}, ["not", "a", "mapping"]):
        with pytest.raises(GrowthRefused) as info:
            growth_settings_types(bad)
        assert info.value.reason == "settings_refused"


# --- the type family ---------------------------------------------------------------------------


def test_type_family_of_known_answers() -> None:
    artifact = synthetic_artifact()
    assert type_family_of(artifact, "TYPE_ALPHA") == "PARENT_ONE"
    assert type_family_of(artifact, "TYPE_GAMMA") == "PARENT_TWO"
    assert type_family_of(artifact, "PARENT_THREE") == "PARENT_THREE"  # its own family
    for missing in ("PARENT_ONE", "NO_SUCH_TYPE"):
        with pytest.raises(GrowthRefused, match="no parent") as info:
            type_family_of(artifact, missing)
        assert info.value.reason == "growth_refused"
    two = {"ontology": {"children_by_parent": {"A": ["T"], "B": ["T"]}}}
    with pytest.raises(GrowthRefused, match="parents"):
        type_family_of(two, "T")
    for bad in ({}, {"ontology": {}}, {"ontology": []}):
        with pytest.raises(GrowthRefused, match="children_by_parent"):
            type_family_of(bad, "T")


# --- the candidate set -------------------------------------------------------------------------


def _cand(master_id: str, **fields: Any) -> GrowthCandidate:
    base: dict[str, Any] = dict(canonical_name="Name", entity_type="T", type_family="F",
                                search_rank=1)
    return GrowthCandidate(master_id=master_id, **{**base, **fields})


def test_candidate_fields() -> None:
    cand = _cand("m", canonical_name="Café", aliases=("b", "a"), makers=("m2", "m1"),
                 search_hits=0, source_score_ppm=PPM_HALF, source_score="5",
                 source_metrics={"z": 1, "a": True})
    assert cand.aliases == ("a", "b") and cand.makers == ("m1", "m2")
    assert list(cand.source_metrics or {}) == ["a", "z"]
    assert _cand("m").makers is None and _cand("m").search_hits is None  # not supplied
    assert _cand("m", makers=()).makers == ()                            # none known
    for bad in ({"aliases": ("a", "a")}, {"makers": ("x", "x")}, {"makers": (" ",)},
                {"search_hits": -1}, {"source_score_ppm": PPM_HALF * 3, "source_score": "1"},
                {"source_score_ppm": 0.5, "source_score": "1"}, {"source_score_ppm": 1},
                {"source_score": "1"}, {"source_score": "05", "source_score_ppm": 1},
                {"source_score": "1e3", "source_score_ppm": 1},
                {"source_score": " 1", "source_score_ppm": 1},
                {"source_score": 1, "source_score_ppm": 1},
                {"source_metrics": {"k" * 65: 1}}, {"source_metrics": {"k": "x" * 257}},
                {"source_metrics": {"k": 0.5}},
                {"source_metrics": {"k": {"nested": 1}}}, {"source_metrics": {" ": 1}},
                {"source_metrics": {f"k{i}": i for i in range(17)}},
                {"origin": "document"}, {"grown_aliases": ("x",), "aliases": ("x",)}):
        with pytest.raises(ValidationError):
            _cand("m", **bad)
    assert len(_cand("m", source_metrics={f"k{i}": i for i in range(16)}).source_metrics
               or {}) == 16
    assert _cand("m", source_metrics={"k" * 64: "x" * 256}).source_metrics


PPM_HALF = 500_000


def test_candidate_order_and_ranking() -> None:
    rows = [_cand("c", search_score_ppm=5, search_hits=1),
            _cand("a", search_score_ppm=5, search_hits=2),
            _cand("b", search_score_ppm=5, search_hits=2),
            _cand("d", search_score_ppm=9),
            _cand("e"),                                  # no score, no hits: last
            _cand("f", search_score_ppm=0, search_hits=0)]
    ranked = rank_candidates(rows)
    assert [c.master_id for c in ranked] == ["d", "a", "b", "c", "f", "e"]
    assert [c.search_rank for c in ranked] == [1, 2, 3, 4, 5, 6]
    assert sorted(rows, key=candidate_order_key)[0].master_id == "d"
    many = [_cand(f"m{i:03d}") for i in range(GROWTH_CANDIDATE_CEILING + 1)]
    assert len(rank_candidates(many[:-1])) == GROWTH_CANDIDATE_CEILING
    with pytest.raises(GrowthRefused) as info:
        rank_candidates(many)
    assert info.value.reason == "candidate_overflow"


def test_candidate_set_order_and_refusals() -> None:
    base = fixture_growth_candidate_set()
    assert [c.master_id for c in base.candidates] == [FIXTURE_MASTER_ID, FIXTURE_MASTER_ID_B]
    shuffled = list(base.candidates)
    random.Random(7).shuffle(shuffled)
    again = fixture_growth_candidate_set(candidates=tuple(reversed(shuffled)))
    assert again.model_dump_json() == base.model_dump_json()
    assert base.would_be_id == _grown(base.name)
    swapped = tuple(c.model_copy(update={"search_rank": 3 - c.search_rank})
                    for c in base.candidates)
    dup = base.candidates[0].model_copy(update={"search_rank": 3})
    stray = base.candidates[1].model_copy(update={"type_family": "OTHER"})
    held = base.held.model_copy(update={"would_be_id": _grown("Another Name")})  # type: ignore
    for bad, needle in (({"candidates": swapped}, "ranks"),
                        ({"candidates": (*base.candidates, dup)}, "repeats master"),
                        ({"candidates": (base.candidates[0], stray)}, "outside type family"),
                        ({"held": held}, "not the grown id"),
                        ({"doc_id": " "}, "non-blank")):
        with pytest.raises(ValidationError, match=needle):
            fixture_growth_candidate_set(**bad)
    # same family, another sub-type: allowed; no candidates and no evidence: allowed
    subtype = base.candidates[1].model_copy(update={"entity_type": "ORGANIZATION_SUBTYPE"})
    assert fixture_growth_candidate_set(candidates=(base.candidates[0], subtype))
    assert fixture_growth_candidate_set(candidates=(), held=None).candidates == ()


def test_candidate_set_ceiling_and_format() -> None:
    rows = rank_candidates([_cand(f"m{i:03d}", type_family=FIXTURE_GROWTH_FAMILY)
                            for i in range(GROWTH_CANDIDATE_CEILING)])
    assert len(fixture_growth_candidate_set(candidates=rows).candidates) == 128
    over = (*rows, _cand("zzz", type_family=FIXTURE_GROWTH_FAMILY,
                         search_rank=GROWTH_CANDIDATE_CEILING + 1))
    with pytest.raises(ValidationError, match="ceiling"):
        fixture_growth_candidate_set(candidates=over)
    data = fixture_growth_candidate_set().model_dump(mode="json")
    with pytest.raises(UnknownFormatVersion):
        GrowthCandidateSet.model_validate({**data, "format_version": 9})
    with pytest.raises(ValidationError):  # format 1 is refused, never translated
        GrowthCandidateSet.model_validate({**data, "format_version": 1})


def test_held_evidence_counts() -> None:
    ok = HeldEvidence(would_be_id="w", documents=3, genres=("b", "a"),
                      maker_documents=(MakerCount(maker_id="y", documents=1),
                                       MakerCount(maker_id="x", documents=3)))
    assert ok.genres == ("a", "b") and [m.maker_id for m in ok.maker_documents] == ["x", "y"]
    assert HeldEvidence(would_be_id="w", documents=0).genres == ()
    for bad in ({"documents": 1, "genres": ("a", "b")}, {"documents": -1},
                {"documents": 1, "maker_documents": (MakerCount(maker_id="x", documents=2),)},
                {"documents": 2, "genres": ("a", "a")},
                {"documents": 2, "maker_documents": (MakerCount(maker_id="x", documents=1),
                                                     MakerCount(maker_id="x", documents=1))}):
        with pytest.raises(ValidationError):
            HeldEvidence(would_be_id="w", **bad)
    with pytest.raises(ValidationError):
        MakerCount(maker_id="x", documents=0)


def test_growth_input_agrees() -> None:
    cset = fixture_growth_candidate_set()
    ok = GrowthInput(doc_id="doc-0001", genre=FIXTURE_GENRE, entities={"obj-0001": cset})
    assert ok.format == "kgspin-core-growth-input/1"
    other = fixture_growth_candidate_set(entity_id="obj-0002",
                                         master_before=fixture_master_state(1, "6" * 64))
    for bad, needle in (({"entities": {"obj-0009": cset}}, "holds the set of entity"),
                        ({"doc_id": "doc-0002"}, "names document"),
                        ({"entities": {"obj-0001": cset, "obj-0002": other}},
                         "more than one master_before"),
                        ({"genre": None}, "genre"), ({"format": "other/1"}, "format")):
        fields: dict[str, Any] = {"doc_id": "doc-0001", "genre": FIXTURE_GENRE,
                                  "entities": {"obj-0001": cset}, **bad}
        with pytest.raises(ValidationError, match=needle):
            GrowthInput(**fields)


# --- the decision record -----------------------------------------------------------------------


@pytest.mark.parametrize("case", CASES)
def test_decision_invariants(case: str) -> None:
    good = fixture_growth_decision(case)
    assert GrowthDecision.model_validate(good.model_dump(mode="json")) == good
    bad: list[dict[str, Any]] = [
        {"state": "unmastered:no_match"} if good.state == "bound" else {"state": "bound"},
        {"mode": "off"},
        {"op": None if good.op else "alias.grow"},
        {"ranking_used": "source"},  # no candidate carries a source score
    ]
    if good.state == "bound":
        bad += [{"resulting_id": fixture_growth_decision("none").resulting_id},
                {"reason": "admission_refused"}]
    else:
        bad.append({"resulting_id": FIXTURE_MASTER_ID})
    if case == "fuzzy_alias":
        tie = [c.model_dump() for c in good.candidates]
        tie[1]["used_ppm"] = tie[1]["score_ppm"] = tie[0]["score_ppm"]
        bad += [{"candidates": tie}, {"resulting_id": FIXTURE_MASTER_ID_B}]
    if case == "exact_alias":
        bad.append({"resulting_id": "master-0009"})
    if case == "admitted":
        bad += [{"resulting_id": FIXTURE_MASTER_ID}, {"resulting_id": _grown("Other Name")},
                {"mode": "snap_only", "op": None}, {"tests": []},
                {"tests": [{"test": "min_documents", "required": 2, "observed": 1,
                            "passed": False}]}]
    if case == "held":
        bad += [{"tests": []}, {"mode": "snap_only", "reason": "admission_refused"}]
    if case == "ambiguous":
        bad += [{"candidates": []}, {"reason": "admission_refused"}]
    if case == "none":
        bad += [{"reason": "same_document_veto"}, {"reason": "snap_only"},
                {"tests": []}, {"reason": "none"}]
    for change in bad:
        with pytest.raises(ValidationError):
            GrowthDecision.seal(**_decision_fields(case, **change))


def test_decision_modes_and_ops() -> None:
    snap = GrowthDecision.seal(**_decision_fields("fuzzy_alias", mode="snap_only", op=None))
    assert snap.op is None and snap.rule == "fuzzy_alias"
    held = GrowthDecision.seal(**_decision_fields("held", mode="snap_only"))
    assert held.reason == "admission_held" and held.op is None
    none = fixture_growth_decision("none")
    data = _decision_fields("none", mode="snap_only", reason="snap_only", tests=[])
    assert GrowthDecision.seal(**data).reason == "snap_only"
    assert none.rule is None and fixture_growth_decision("admitted").rule == "grown_entity"
    for case, op in (("fuzzy_alias", "alias.grow"), ("admitted", "master.create"),
                     ("exact_alias", None), ("held", None)):
        assert fixture_growth_decision(case).op == op


def test_decision_ranking_used() -> None:
    def scored(used: str, src: tuple[int | None, int | None], used_ppm: tuple[int, int],
               ranking: str) -> GrowthDecision:
        rows = [c.model_dump() for c in fixture_growth_decision("fuzzy_alias").candidates]
        for row, s, u in zip(rows, src, used_ppm, strict=True):
            row.update(source_score_ppm=s, used_ppm=u)
        return GrowthDecision.seal(**_decision_fields("fuzzy_alias", candidates=rows,
                                                      ranking_used=ranking))

    # top 920000 and 400000 by core's score
    assert scored("s", (990_000, 100_000), (990_000, 100_000), "source")
    assert scored("b", (990_000, 100_000), (955_000, 250_000), "blend")
    assert scored("f", (990_000, None), (920_000, 400_000), "core_fallback")
    for src, used, ranking in (((990_000, None), (990_000, 400_000), "source"),
                               ((990_000, 100_000), (920_000, 400_000), "source"),
                               ((990_000, 100_000), (999_000, 250_000), "blend"),
                               ((990_000, 100_000), (990_000, 100_000), "core")):
        with pytest.raises(ValidationError, match="used_ppm"):
            scored("x", src, used, ranking)


def test_candidate_score_and_admission_test() -> None:
    doc = CandidateScore(master_id=_grown("X Y"), origin="document", matched_name="X Y",
                         token_overlap_ppm=1, edit_similarity_ppm=1, score_ppm=1, used_ppm=1)
    assert doc.search_rank is None
    with pytest.raises(ValidationError, match="search_rank"):
        CandidateScore(**{**doc.model_dump(), "origin": "snapshot"})
    with pytest.raises(ValidationError, match="search_rank"):
        CandidateScore(**{**doc.model_dump(), "search_rank": 1})
    assert AdmissionTest(test="min_genres", required=2, observed=3, passed=True)
    for bad in ({"passed": False}, {"test": "min_sources"}, {"observed": -1}):
        with pytest.raises(ValidationError):
            AdmissionTest(**{"test": "min_genres", "required": 2, "observed": 3,
                             "passed": True, **bad})


def test_decision_id_and_input_conflict() -> None:
    decision = fixture_growth_decision()
    assert decision.decision_id == growth_decision_id(decision)
    with pytest.raises(ValueError, match="derived, never stated"):
        GrowthDecision.model_validate({**decision.model_dump(mode="json"),
                                       "decision_id": "0" * 64})
    with pytest.raises(TypeError):
        GrowthDecision.seal(**decision.model_dump(mode="json"))
    cset = fixture_growth_candidate_set()
    assert growth_decision_input_conflict(decision, cset) is None
    assert growth_decision_input_conflict(
        decision, fixture_growth_candidate_set(entity_id="obj-0002")) is not None
    assert growth_decision_input_conflict(
        decision, fixture_growth_candidate_set(type_family="OTHER", candidates=(),
                                                held=None)) is not None
    assert "did not offer" in (growth_decision_input_conflict(
        decision, fixture_growth_candidate_set(candidates=cset.candidates[:1])) or "")
    # a master admitted earlier in the same document is not the set's to offer
    admitted_here = CandidateScore(master_id=_grown("Example Organisation Group"),
                                   origin="document", matched_name="Example Organisation Group",
                                   token_overlap_ppm=1, edit_similarity_ppm=1, score_ppm=1,
                                   used_ppm=1)
    widened = GrowthDecision.seal(**_decision_fields(
        "none", candidates=[*[c.model_dump() for c in decision.candidates],
                            admitted_here.model_dump()]))
    assert growth_decision_input_conflict(widened, cset) is None


def test_decision_format_gate() -> None:
    data = fixture_growth_decision().model_dump(mode="json")
    assert data["format_version"] == 2
    with pytest.raises(UnknownFormatVersion):
        GrowthDecision.model_validate({**data, "format_version": 3})
    for removed in ("master_after", "growth_log_entry", "criteria_name", "criteria_hash"):
        with pytest.raises(ValidationError):  # format-1 fields are refused (extra="forbid")
            GrowthDecision.model_validate({**data, removed: None})
    with pytest.raises(ValidationError):
        GrowthDecision.model_validate({**data, "format_version": 1})


# --- the output block --------------------------------------------------------------------------


def test_output_block_order_and_refusals() -> None:
    out = fixture_growth_output()
    assert [w.seq for w in out.writes] == [1, 2]
    assert [op for op, _ in out.log_ops()] == ["alias.grow", "maker.observe", "master.create",
                                              "held"]
    w1, w2 = out.writes
    for bad, needle in (
        ({"writes": (w1, w1.model_copy(update={"master_id": "m"}))}, "repeats seq"),
        ({"held": (out.held[0].model_copy(update={"seq": 1}),)}, "both a write and a held"),
        ({"observations": (out.observations[0].model_copy(update={"seq": 2}),)},
         "master.create and an observation"),
        ({"held": (out.held[0], out.held[0].model_copy(update={"seq": 4, "doc_id": "d2"}))},
         "more than one document"),
        ({"settings_source": "file:abc"}, "SHA-256"),
        ({"settings_source": "bundle"}, "settings_source"),
        ({"format": "kgspin-core-growth-output/2"}, "format"),
        ({"source": " "}, "non-blank"),
    ):
        with pytest.raises(ValidationError, match=needle):
            fixture_growth_output(**bad)
    assert fixture_growth_output(settings_source="file:" + "a" * 64)
    for bad_write in ({"master_id": _grown("Wrong")}, {"authority": "other"}):
        with pytest.raises(ValidationError, match="master.create"):
            GrowthWrite(**{**w2.model_dump(), **bad_write})
    assert GrowthWrite(**{**w1.model_dump(), "master_id": "anything"})  # alias.grow: any master
    with pytest.raises(ValidationError, match="not the grown id"):
        HeldRow(**{**out.held[0].model_dump(), "name": "Another Name"})
    with pytest.raises(ValidationError):
        MakerObservation(master_id="m", makers=(), decision_id="1" * 64, seq=1)


# --- canonical bytes and vectors ---------------------------------------------------------------


def test_vectors_recompute_with_stdlib() -> None:
    shipped = json.loads(VECTORS.read_text("utf-8"))
    assert shipped == json.loads(json.dumps(known_answer_vectors()))
    vectors = shipped["vectors"]
    assert "criteria" not in vectors
    for name, id_field, excluded in (("settings", "sha256", ()),
                                     ("decision_alias", "decision_id", ("decision_id",)),
                                     ("decision_created", "decision_id", ("decision_id",)),
                                     ("candidate_set", "sha256", ()),
                                     ("output", "sha256", ())):
        vector = vectors[name]
        payload = {k: v for k, v in _drop_nulls(vector["wire"]).items() if k not in excluded}
        assert payload == vector["id_payload"], name
        digest = hashlib.sha256(_canonical(payload)).hexdigest()
        assert digest == vector[id_field], name
        if id_field != "sha256":
            assert vector["wire"][id_field] == digest, name
    assert vectors["settings"]["sha256"] == master_growth_settings_hash(fixture_growth_settings())
    assert "0.60.0" in CANONICAL_FORM["growth_rule"]


def test_dump_bytes_independent_of_input_order() -> None:
    decision = fixture_growth_decision()
    flipped = GrowthDecision.seal(**_decision_fields(
        candidates=[c.model_dump() for c in reversed(decision.candidates)]))
    assert flipped.model_dump_json() == decision.model_dump_json()
    out = fixture_growth_output()
    again = fixture_growth_output(writes=tuple(reversed(out.writes)))
    assert again.model_dump_json() == out.model_dump_json()
    nfd = fixture_growth_candidate_set(name="Exemple Organisatión")
    nfc = fixture_growth_candidate_set(name="Exemple Organisatión")
    assert nfd.model_dump_json() == nfc.model_dump_json()
    # ...and nothing else: case and spacing are kept as written
    assert (fixture_growth_candidate_set(name="example organisation").model_dump_json()
            != fixture_growth_candidate_set().model_dump_json())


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
    schema = model.model_json_schema(mode="serialization")  # type: ignore[attr-defined]
    assert "number" not in _schema_types(schema)
    assert model in MASTER_LAYER_MODELS


# --- vocabulary members on existing models -----------------------------------------------------


def test_binding_rule_members_summarise() -> None:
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


# --- the drift kit -----------------------------------------------------------------------------


def test_drift_from_0591_names_the_format_2_change() -> None:
    lines = describe_master_contract_drift(json.loads(FIELD_SETS_0591.read_text("utf-8")))
    assert lines and lines[0].startswith("master contract drift:")
    body = lines[1:]
    for expected in (
        "MasterGrowthCriteria: removed model",
        "TypeGrowthDeclaration: removed model",
        "GrowthShortNameRule: removed model",
        "GrowthDecision: removed master_after",
        "GrowthDecision: removed growth_log_entry",
        "GrowthDecision: removed criteria_hash",
        "GrowthDecision: added settings_hash",
        "GrowthDecision: added ranking_used",
        "GrowthCandidate: added search_hits",
        "GrowthCandidate: added source_score_ppm",
        "GrowthCandidate: added source_score",
        "GrowthCandidateSet: added score_scale",
        "GrowthCandidateSet: added held",
        "CandidateScore: added used_ppm",
        "CandidateScore.origin: added member document",
        "GrowthLogEntryRef.op: added member held",
    ):
        assert expected in body, expected
    for model in ("MasterGrowthSettings", "HeldEvidence", "ScoreScale", "GrowthOutput",
                  "GrowthInput", "GrowthWrite", "HeldRow", "MakerObservation", "AdmissionTest"):
        assert any(line.startswith(f"{model}: added model") for line in body), model
    assert describe_master_contract_drift(DIGEST_0591)[0].startswith("master contract drift")
    assert MASTER_CONTRACT_DIGEST not in (DIGEST_0571, DIGEST_0591)
    assert kgspin_interface.__version__ == "0.60.0"


def test_drift_from_0571_still_names_the_carriers() -> None:
    body = describe_master_contract_drift(json.loads(FIELD_SETS_0571.read_text("utf-8")))[1:]
    for expected in ("IngestRequest: added master_growth", "IngestResult: added growth_by_step",
                     "IngestResult: added master_after",
                     "MasterBinding.rule: added member grown_entity"):
        assert expected in body, expected


# --- the grown master id ----------------------------------------------------------------------

#: Known answer: sha256 of the canonical JSON
#: {"authority":"grown","name":"quillmere example trust","type_family":"ORG"},
#: computed with hashlib + json alone.
GROWN_ID_KNOWN = "grown:81df87b766108f681be303d139285346ceb7706ece2b1fe749beb2f6343127bd"


def test_grown_master_id_known_answer() -> None:
    assert grown_master_id("grown", "ORG", "Quillmere Example Trust") == GROWN_ID_KNOWN
    payload = {"authority": "grown", "name": "quillmere example trust", "type_family": "ORG"}
    assert "grown:" + hashlib.sha256(_canonical(payload)).hexdigest() == GROWN_ID_KNOWN
    assert grown_master_id("grown", "ORG", "  QUILLMERE   example Trust ") == GROWN_ID_KNOWN
    vector = json.loads(VECTORS.read_text("utf-8"))["vectors"]["grown_master_id"]
    assert vector["master_id"] == GROWN_ID_KNOWN
    assert vector["master_id"] == vector["inputs"]["authority"] + ":" + hashlib.sha256(
        _canonical(vector["id_payload"])).hexdigest()
    assert fixture_growth_decision("admitted").resulting_id == GROWN_ID_KNOWN


def test_grown_master_id_has_no_base_snapshot() -> None:
    import inspect

    assert list(inspect.signature(grown_master_id).parameters) == [
        "authority", "type_family", "name"]
    assert grown_master_id("grown", "ORG", "X Y") != grown_master_id("grown", "OTHER", "X Y")
    assert grown_master_id("grown", "ORG", "X Y") != grown_master_id("auth2", "ORG", "X Y")
    for bad in ("", "a:b", "prov"):
        with pytest.raises(ValueError):
            grown_master_id(bad, "ORG", "X Y")


def test_master_state_ref_head_iff_position() -> None:
    assert MasterStateRef(snapshot_id=FIXTURE_BIND_MASTER_VERSION, growth_log_position=0)
    with pytest.raises(ValidationError, match="set exactly when"):
        MasterStateRef(snapshot_id=FIXTURE_BIND_MASTER_VERSION, growth_log_position=1)
    with pytest.raises(ValidationError):
        MasterStateRef(snapshot_id="@current", growth_log_position=0)  # never a pointer
    assert GrowthLogEntryRef(op="maker.observe", position=1, line_sha256="1" * 64)


# --- 0.60.0 review: one number conversion, raw source scores, stricter records ------------------


@pytest.mark.parametrize("text", ["0.3", "0.7", "0.29", "0.85", "0.1", "0.000001", "1", "0"])
def test_settings_and_source_scores_share_one_conversion(text: str) -> None:
    unit = ScoreScale(low=0, high=1)
    value = float(text)
    assert decimal_to_ppm(value, "x") == source_score_ppm(value, unit) == source_score_ppm(
        text, unit) == round(Decimal(text) * PPM)
    assert exact_number(value, "x", "growth_refused") == Fraction(Decimal(text))


def test_a_score_exactly_at_the_threshold_meets_it() -> None:
    settings = fixture_growth_settings(match={"threshold": 0.3, "maker_must_agree": False})
    assert settings.match is not None
    assert source_score_ppm(0.3, ScoreScale(low=0, high=1)) == settings.match.threshold_ppm
    assert source_score_ppm("30", ScoreScale(low=0, high=100)) == 300_000
    assert source_score_ppm(7, ScoreScale(low=0, high=10)) == 700_000


class _ArrayScalar(float):
    """A float subclass that prints like an array library's scalar."""

    def __repr__(self) -> str:
        return f"scalar({float(self)!r})"


def test_a_float_that_is_not_a_plain_number_is_refused() -> None:
    odd = _ArrayScalar(0.3)
    with pytest.raises(GrowthRefused) as info:
        decimal_to_ppm(odd, "match.threshold")
    assert info.value.reason == "settings_refused"
    with pytest.raises(GrowthRefused) as info:
        source_score_ppm(odd, ScoreScale(low=0, high=1))
    assert info.value.reason == "growth_refused"
    with pytest.raises(GrowthRefused, match="settings_refused"):
        MasterGrowthSettings.from_source({"mode": "snap_only",
                                          "match": {"threshold": odd, "maker_must_agree": True}})
    with pytest.raises(ValidationError):
        ScoreScale(low=odd, high=1)


def test_decimal_text() -> None:
    assert [decimal_text(v) for v in (10.0, 0.30, 0, -0.0, "12.50", Decimal("1E+2"), 7)] == [
        "10", "0.3", "0", "0", "12.5", "100", "7"]
    with pytest.raises(GrowthRefused):
        decimal_text(float("nan"))


def test_score_scale_dumps_decimal_text() -> None:
    scale = ScoreScale(low=0, high=0.1)
    assert scale.model_dump() == {"low": "0", "high": "0.1"}
    assert ScoreScale.model_validate(scale.model_dump()) == scale
    assert ScoreScale(low="-1", high="2.5") == ScoreScale(low=-1, high=2.5)


def _scored_set(raw: str | None, ppm: int | None, scale: Any) -> GrowthCandidateSet:
    base = fixture_growth_candidate_set()
    first = base.candidates[0].model_dump()
    first.update(source_score=raw, source_score_ppm=ppm)
    return fixture_growth_candidate_set(
        candidates=(GrowthCandidate(**first), *base.candidates[1:]), score_scale=scale)


def test_candidate_set_checks_raw_scores_on_its_scale() -> None:
    scale = ScoreScale(low=0, high=100)
    assert _scored_set("85", 850_000, scale).score_scale == scale
    assert _scored_set(None, None, None)  # a source that gives no scores is fully valid
    assert _scored_set(None, None, scale)
    for raw, ppm, sc, needle in (("85", 85, scale, "normalised|on the declared scale is"),
                                 ("850", 1_000_000, scale, "outside the scale"),
                                 ("85", 850_000, None, "declares no score_scale")):
        with pytest.raises(ValidationError, match=needle):
            _scored_set(raw, ppm, sc)
    dumped = _scored_set("85", 850_000, scale).model_dump(mode="json")
    assert dumped["score_scale"] == {"low": "0", "high": "100"}


def test_source_metrics_stay_out_of_the_decision_id() -> None:
    plain = fixture_growth_decision("fuzzy_alias")
    rows = [c.model_dump() for c in plain.candidates]
    rows[0]["source_metrics"] = {"reranked": True, "pass": 2}
    with_metrics = GrowthDecision.seal(**_decision_fields("fuzzy_alias", candidates=rows))
    assert with_metrics.decision_id == plain.decision_id
    assert with_metrics.candidates[0].source_metrics == {"pass": 2, "reranked": True}
    assert with_metrics.model_dump() != plain.model_dump()
    assert DECISION_ID_EXCLUDED_CANDIDATE_FIELDS == ("source_metrics",)


def test_decision_review_invariants() -> None:
    fuzzy = fixture_growth_decision("fuzzy_alias")
    rows = [c.model_dump() for c in fuzzy.candidates]
    close = [dict(r) for r in rows]
    for r in close:
        if r["master_id"] != fuzzy.resulting_id:
            r.update(token_overlap_ppm=850_000, edit_similarity_ppm=850_000, score_ppm=850_000,
                     used_ppm=850_000)
    bad: list[tuple[str, dict[str, Any], str]] = [
        ("fuzzy_alias", {"candidates": close}, "leads the second"),
        ("exact_alias", {"candidates": [{**c.model_dump(), "matched_name": "Example Org"}
                                        for c in fixture_growth_decision("exact_alias")
                                        .candidates]}, "matched_name"),
        ("none", {"reason": "below_margin", "state": "ambiguous", "candidates": rows, "tests": []},
         "below_margin"),
        ("held", {"reason": "admission_refused", "tests": []}, "admission_refused"),
    ]
    for case, change, needle in bad:
        with pytest.raises(ValidationError, match=needle):
            GrowthDecision.seal(**_decision_fields(case, **change))
    # core_fallback needs a candidate without a source score
    scored = [{**r, "source_score_ppm": r["score_ppm"]} for r in rows]
    with pytest.raises(ValidationError, match="core_fallback"):
        GrowthDecision.seal(**_decision_fields("fuzzy_alias", candidates=scored,
                                               ranking_used="core_fallback"))
    assert GrowthDecision.seal(**_decision_fields("fuzzy_alias", ranking_used="core_fallback"))
    # below_margin with two close candidates is legal
    assert GrowthDecision.seal(**_decision_fields("none", reason="below_margin", tests=[],
                                                  state="ambiguous", candidates=close))
    for gone in ("no_candidates", "below_threshold"):
        assert gone not in GROWTH_REASONS
        with pytest.raises(ValidationError):
            GrowthDecision.seal(**_decision_fields("none", reason=gone))
    refused = GrowthDecision.seal(**_decision_fields("held", reason="admission_refused",
                                                     tests=[t.model_dump() for t in
                                                            fixture_growth_decision("held").tests
                                                            if t.test != "min_relationships"]))
    assert refused.tests
    with pytest.raises(ValidationError, match="token_overlap_ppm"):
        CandidateScore(**{**rows[0], "score_ppm": rows[0]["score_ppm"] - 1})


def test_alias_grow_carries_its_target_authority() -> None:
    write = fixture_growth_output().writes[0]
    assert write.op == "alias.grow" and write.authority != GROWN_AUTHORITY
    grown_target = _grown("Some Grown Name")
    assert GrowthWrite(**{**write.model_dump(), "master_id": grown_target,
                          "authority": GROWN_AUTHORITY})
    for change in ({"master_id": grown_target}, {"authority": GROWN_AUTHORITY}):
        with pytest.raises(ValidationError, match="target master's authority"):
            GrowthWrite(**{**write.model_dump(), **change})


def test_type_family_needs_lists_of_children() -> None:
    for kids in ("TYPE_ALPHA", None, ["TYPE_ALPHA", 3]):
        with pytest.raises(GrowthRefused, match="not a list of type names"):
            type_family_of({"ontology": {"children_by_parent": {"PARENT_ONE": kids}}},
                           "TYPE_ALPHA")
    assert type_family_of({"ontology": {"children_by_parent": {"P": ("T",)}}}, "T") == "P"


def test_growth_input_sorts_its_entities() -> None:
    one = fixture_growth_candidate_set()
    two = fixture_growth_candidate_set(entity_id="obj-0000", held=None)
    built = GrowthInput(doc_id="doc-0001", genre=FIXTURE_GENRE,
                        entities={"obj-0001": one, "obj-0000": two})
    assert list(built.entities) == ["obj-0000", "obj-0001"]
    with pytest.raises(ValidationError, match="genre"):
        GrowthInput(doc_id="doc-0001", genre=None, entities={})  # type: ignore[arg-type]


def test_change_kind_master_created_rules() -> None:
    change = MasterAliasChange.seal(change="master_created", master_id="m", surface="Name")
    assert change.change == "master_created"
    for bad in ({"master_id": None}, {"alias_kind_after": "grown"},
                {"alias_kind_before": "grown"}, {"merged_into": "n"}):
        with pytest.raises(ValidationError):
            MasterAliasChange.seal(**{"change": "master_created", "master_id": "m",
                                      "surface": "Name", **bad})
