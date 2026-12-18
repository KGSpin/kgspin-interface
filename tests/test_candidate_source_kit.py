"""0.60.0: the candidate source protocol and its conformance kit, run against scripted sources.

The scripted sources answer from canned rows (no search, no matching). The kit must pass on a
well-behaved one at both levels, and each check must refuse a source broken in its own way.
"""

from __future__ import annotations

import pickle
from collections.abc import Callable
from fractions import Fraction
from typing import Any

import pytest
from pydantic import ValidationError

from kgspin_interface.candidate_source import (
    CandidateLookup,
    CandidateSourceInfo,
    CandidateStore,
    ScoreScale,
    source_score_ppm,
)
from kgspin_interface.master_growth import (
    GROWTH_CANDIDATE_CEILING,
    PPM,
    GrowthRefused,
)
from kgspin_interface.testing import (
    KIT_ALIAS_NAME,
    KIT_HELD_NAME,
    KIT_NEW_NAME,
    KIT_QUERY,
    KIT_REFUSED_NAME,
    KIT_TIE_IDS,
    CandidateSourceSeed,
    ScriptedCandidateLookup,
    ScriptedCandidateStore,
    candidate_source_conformance,
    candidate_source_seeds,
    kit_grown_id,
)


def answers_for(seed: CandidateSourceSeed, *, scored: bool = False) -> dict[str, list[Any]]:
    """Canned answers for the kit's seeds: what a well-behaved search would hit."""
    src = (lambda v: v) if scored else (lambda v: None)
    if seed.name == "order":
        rows = [("m-a", 900_000, 3, src(9.0)), ("x-a", 900_000, 3, src(9.0)),
                *((t, 600_000, 1, src(6.0)) for t in KIT_TIE_IDS)]
        return {KIT_QUERY: rows}
    if seed.name == "exact":
        decoys = [(m.master_id, 1_000_000 - int(m.master_id[2:]) * 1_000, 1, src(8.0))
                  for m in seed.masters if m.master_id.startswith("d-")]
        exact = [(i, 0, 0, src(1.0)) for i in ("zz-exact", "zz-alias")]
        return {KIT_QUERY: decoys + exact}
    if seed.name == "overflow":
        return {KIT_QUERY: [m.master_id for m in seed.masters]}
    return {KIT_QUERY: ["s-a"], KIT_NEW_NAME: [kit_grown_id(KIT_NEW_NAME)],
            KIT_ALIAS_NAME: ["s-a"], KIT_HELD_NAME: [],
            KIT_REFUSED_NAME: [kit_grown_id(KIT_REFUSED_NAME)]}


def store_factory(cls: type = ScriptedCandidateStore, *, scored: bool = False,
                  **kwargs: Any) -> Callable[[CandidateSourceSeed], Any]:
    scale = ScoreScale(low=0, high=10) if scored else None

    def make(seed: CandidateSourceSeed) -> Any:
        return cls(seed.masters, answers=answers_for(seed, scored=scored),
                   snapshot_id=seed.snapshot_id, score_scale=scale, **kwargs)
    return make


def run_checks(make: Callable[[CandidateSourceSeed], Any]) -> dict[str, str | None]:
    """Check name -> None (passed) or the failure message."""
    out: dict[str, str | None] = {}
    for check in candidate_source_conformance(make):
        try:
            check()
            out[check.name] = None
        except AssertionError as exc:
            out[check.name] = str(exc) or "failed"
    return out


LEVEL1 = ["describe", "shapes_and_order", "ties_kept", "exact_fetch", "overflow",
          "score_scale", "deterministic"]
LEVEL2 = ["state", "apply_visible", "held_prior_only", "apply_all_or_nothing", "twice_run"]


# --- the kit passes a well-behaved source ----------------------------------------------------


@pytest.mark.parametrize("check", candidate_source_conformance(store_factory()), ids=repr)
def test_scripted_store_conforms(check: Any) -> None:
    check()


@pytest.mark.parametrize("check", candidate_source_conformance(store_factory(scored=True)),
                         ids=repr)
def test_scripted_store_with_a_score_scale_conforms(check: Any) -> None:
    check()


def test_scripted_lookup_conforms_at_level_1_only() -> None:
    results = run_checks(store_factory(ScriptedCandidateLookup))
    assert list(results) == LEVEL1
    assert all(v is None for v in results.values()), results
    assert list(run_checks(store_factory())) == LEVEL1 + LEVEL2


def test_protocols_are_structural() -> None:
    lookup = store_factory(ScriptedCandidateLookup)(candidate_source_seeds()["store"])
    store = store_factory()(candidate_source_seeds()["store"])
    assert isinstance(lookup, CandidateLookup) and not isinstance(lookup, CandidateStore)
    assert isinstance(store, CandidateLookup) and isinstance(store, CandidateStore)
    assert lookup.describe().capability == "lookup"
    assert store.describe().capability == "lookup_and_store"
    # a lookup-only source supplies no makers ("not supplied", not "none known")
    assert all(c.makers is None for c in lookup.lookup(KIT_QUERY, "EXAMPLE_TYPE",
                                                        "EXAMPLE_FAMILY", doc_id="d"))


def test_kit_seeds_are_what_the_checks_say() -> None:
    seeds = candidate_source_seeds()
    assert len(seeds["overflow"].masters) == GROWTH_CANDIDATE_CEILING + 1
    names = {m.master_id: m for m in seeds["exact"].masters}
    assert kit_grown_id(KIT_QUERY) not in names
    assert len(seeds["exact"].masters) == GROWTH_CANDIDATE_CEILING
    assert names["zz-alias"].aliases == ("SAMPLE  widget",)
    reordered = seeds["order"].reordered()
    assert [m.master_id for m in reordered.masters] == [
        m.master_id for m in reversed(seeds["order"].masters)]
    assert reordered.queries == seeds["order"].queries
    assert "SeedMaster" in repr(seeds["order"].masters[0]) and "order" in repr(seeds["order"])


# --- each check refuses a source broken its own way ------------------------------------------


class MisdeclaredStore(ScriptedCandidateStore):
    capability = "lookup"


class ForeignFamily(ScriptedCandidateStore):
    def lookup(self, name: str, entity_type: str, type_family: str, *,
               doc_id: str) -> tuple[Any, ...]:
        found = super().lookup(name, entity_type, type_family, doc_id=doc_id)
        return tuple(c.model_copy(update={"type_family": "OTHER_FAMILY"}) for c in found)


class Reversed(ScriptedCandidateStore):
    def lookup(self, *args: Any, **kwargs: Any) -> tuple[Any, ...]:
        return tuple(reversed(super().lookup(*args, **kwargs)))


class SplitsTies(ScriptedCandidateStore):
    def lookup(self, *args: Any, **kwargs: Any) -> tuple[Any, ...]:
        found = super().lookup(*args, **kwargs)
        return tuple(c for c in found if c.master_id not in KIT_TIE_IDS[3:])


class CutsAtTen(ScriptedCandidateStore):
    def lookup(self, *args: Any, **kwargs: Any) -> tuple[Any, ...]:
        try:
            return super().lookup(*args, **kwargs)[:10]
        except GrowthRefused:
            return ()


class Truncates(ScriptedCandidateStore):
    def lookup(self, name: str, entity_type: str, type_family: str, *,
               doc_id: str) -> tuple[Any, ...]:
        saved = self.answers
        self.answers = {k: v[:GROWTH_CANDIDATE_CEILING] for k, v in saved.items()}
        try:
            return super().lookup(name, entity_type, type_family, doc_id=doc_id)
        finally:
            self.answers = saved


class ScoresWithoutScale(ScriptedCandidateStore):
    def lookup(self, *args: Any, **kwargs: Any) -> tuple[Any, ...]:
        return tuple(c.model_copy(update={"source_score_ppm": 1, "source_score": "1"})
                     for c in super().lookup(*args, **kwargs))


class ScaledStore(ScriptedCandidateStore):
    """A store that declares 0..10 and scores 0..10 (well behaved)."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **{**kwargs, "score_scale": ScoreScale(low=0, high=10)})


class PpmNotNormalised(ScaledStore):
    """Sends the raw score where the ppm belongs (85 instead of 850000)."""

    def lookup(self, *args: Any, **kwargs: Any) -> tuple[Any, ...]:
        return tuple(c.model_copy(update={"source_score_ppm": int(Fraction(c.source_score))})
                     if c.source_score is not None else c
                     for c in super().lookup(*args, **kwargs))


class ReportsOnAnotherScale(ScaledStore):
    """Declares 0..10 but reports raw scores on 0..100."""

    def lookup(self, *args: Any, **kwargs: Any) -> tuple[Any, ...]:
        return tuple(c.model_copy(update={"source_score": str(int(Fraction(c.source_score)) * 10)})
                     if c.source_score is not None else c
                     for c in super().lookup(*args, **kwargs))


class Drifts(ScriptedCandidateStore):
    calls = 0

    def lookup(self, *args: Any, **kwargs: Any) -> tuple[Any, ...]:
        Drifts.calls += 1
        return tuple(c.model_copy(update={"source_metrics": {"call": Drifts.calls}})
                     for c in super().lookup(*args, **kwargs))


class WrongSnapshot(ScriptedCandidateStore):
    def state(self) -> Any:
        return super().state().model_copy(update={"snapshot_id": "e" * 64})


class DropsAliases(ScriptedCandidateStore):
    def apply(self, output: Any) -> None:
        super().apply(output.model_copy(update={
            "writes": tuple(w for w in output.writes if w.op != "alias.grow")}))


class CountsItself(ScriptedCandidateStore):
    def held(self, would_be_id: str, *, doc_id: str) -> Any:
        return super().held(would_be_id, doc_id="no-such-document")


class Partial(ScriptedCandidateStore):
    def apply(self, output: Any) -> None:
        for op, item in output.log_ops():
            key = {"held": "held", "maker.observe": "observations"}.get(op, "writes")
            super().apply(output.model_copy(update={
                "writes": (), "held": (), "observations": (), key: (item,)}))


class Unstable(ScriptedCandidateStore):
    runs = 0

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        Unstable.runs += 1
        self.salt = Unstable.runs

    def apply(self, output: Any) -> None:
        super().apply(output)
        self.log[-1]["line_sha256"] = f"{self.salt:064x}"


BROKEN: dict[str, type] = {
    "describe": MisdeclaredStore,
    "shapes_and_order": ForeignFamily,
    "ties_kept": SplitsTies,
    "exact_fetch": CutsAtTen,
    "overflow": Truncates,
    "score_scale": ScoresWithoutScale,
    "deterministic": Drifts,
    "state": WrongSnapshot,
    "apply_visible": DropsAliases,
    "held_prior_only": CountsItself,
    "apply_all_or_nothing": Partial,
    "twice_run": Unstable,
}


@pytest.mark.parametrize("name", sorted(BROKEN))
def test_each_check_refuses_its_broken_source(name: str) -> None:
    results = run_checks(store_factory(BROKEN[name]))
    if name == "describe":  # a store that says it only looks up gets no level-2 checks
        assert list(results) == LEVEL1
    assert results[name] is not None, f"{name} passed a source broken for it"


def test_reversed_order_is_refused() -> None:
    assert run_checks(store_factory(Reversed))["shapes_and_order"] is not None


@pytest.mark.parametrize("broken", [PpmNotNormalised, ReportsOnAnotherScale])
def test_a_source_on_the_wrong_scale_is_refused(broken: type) -> None:
    good = run_checks(store_factory(ScaledStore, scored=True))
    assert all(v is None for v in good.values()), good
    bad = run_checks(store_factory(broken, scored=True))
    assert bad["score_scale"] is not None


def _cut_at(k: int) -> type:
    class CutsBelowTheCeiling(ScriptedCandidateStore):
        def lookup(self, *args: Any, **kwargs: Any) -> tuple[Any, ...]:
            try:
                return super().lookup(*args, **kwargs)[:k]
            except GrowthRefused:
                return ()
    return CutsBelowTheCeiling


@pytest.mark.parametrize("k", [10, 43, 64, 100, GROWTH_CANDIDATE_CEILING - 1])
def test_any_cut_below_the_ceiling_is_caught(k: int) -> None:
    results = run_checks(store_factory(_cut_at(k)))
    assert results["exact_fetch"] is not None, f"a cut at {k} passed exact_fetch"
    assert results["ties_kept"] is not None, f"a cut at {k} passed ties_kept"


# --- the protocol shapes ---------------------------------------------------------------------


def test_source_info_and_scale() -> None:
    info = CandidateSourceInfo(name="example", capability="lookup")
    assert info.version is None and info.score_scale is None
    for bad in ({"name": " "}, {"capability": "store"}, {"version": ""}, {"extra": 1}):
        with pytest.raises(ValidationError):
            CandidateSourceInfo.model_validate({"name": "example", "capability": "lookup",
                                                **bad})
    for low, high in ((1, 1), (2, 1), (0, float("inf")), (float("nan"), 1)):
        with pytest.raises(ValidationError):
            ScoreScale(low=low, high=high)


def test_source_score_normalisation() -> None:
    scale = ScoreScale(low=-1.0, high=3.0)
    assert source_score_ppm(-1, scale) == 0
    assert source_score_ppm(3, scale) == PPM
    assert source_score_ppm(1.0, scale) == 500_000
    # exact arithmetic: one third of the way is 333333 (floor), never a float artefact
    assert source_score_ppm(1 / 3, ScoreScale(low=0, high=1)) == 333_333
    assert source_score_ppm(0.1, ScoreScale(low=0, high=1)) == 100_000
    assert source_score_ppm("1", scale) == 500_000  # raw decimal text is read too
    for value in (3.0001, -1.5, float("nan"), float("inf"), True, "1e0", " 1", None):
        with pytest.raises(GrowthRefused) as info:
            source_score_ppm(value, scale)
        assert info.value.reason == "growth_refused"
    with pytest.raises(GrowthRefused, match="declares no score scale"):
        source_score_ppm(1.0, None)


def test_scripted_store_refusals_change_nothing() -> None:
    source = store_factory()(candidate_source_seeds()["store"])
    before = source.state()
    with pytest.raises(GrowthRefused, match="does not hold"):
        from kgspin_interface.master_growth import GrowthOutput, MakerObservation

        source.apply(GrowthOutput(settings_source="artifact", observations=(MakerObservation(
            master_id="no-such-master", makers=("maker-1",), decision_id="1" * 64, seq=1),)))
    assert source.state() == before
    refused = GrowthRefused("candidate_overflow", "too many")
    again = pickle.loads(pickle.dumps(refused))
    assert (again.reason, again.detail, str(again)) == (
        "candidate_overflow", "too many", "candidate_overflow: too many")
