"""Credibility-typing schema tests.

The ``credibility_weights`` technique set is
extended 3 → 6 so discovery-deep's and discovery-rapid's detection
techniques can be keyed per implementation. interface lands FIRST in the
cross-repo sequence (kgspin-core reads the set, kgspin-blueprint declares
weights against it).

Covers:

- The technique set is ``{gliner, spacy, harvester, gst, semantic_anchor,
  keyword}`` — per-implementation keyed.
- Single source of truth: ``CREDIBILITY_TECHNIQUES`` is DERIVED from
  ``CredibilityWeights.model_fields`` — no hand-maintained parallel list.
- Uniform numeric constraints: all six technique cells enforce the exact
  same ``ge=0.0, le=1.0`` bound — no cell can drift.
- Closed-set fail-fast: an unknown / unregistered technique name fails
  the bundle load; the set is never an open string keyspace.
- Back-compat: a config declaring only the original three techniques
  still loads — the 3→6 extension is additive.
- Round-trip ``Bundle`` ↔ dict ↔ YAML for the full six-technique config.
- The exported ``bundle-schema.json`` surfaces the six-technique set —
  the mechanical artifact kgspin-core / kgspin-blueprint build against.
- The discovery-pipeline techniques carry the type-certainty
  taxonomy priors (spacy = correlated model-NER, harvester = pure
  detection, gst = type-certain).
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from kgspin_interface.bundle import (
    CREDIBILITY_TECHNIQUES,
    Bundle,
    CredibilityWeights,
    TechniqueCredibility,
)
from kgspin_interface.version import SCHEMA_V2

_REQUIRED: dict[str, Any] = {"bundle_schema_version": SCHEMA_V2, "domain": "test-domain", "version": "v0"}

# The six per-implementation techniques.
_EXPECTED_TECHNIQUES = (
    "gliner",
    "spacy",
    "harvester",
    "gst",
    "semantic_anchor",
    "keyword",
)

# The three original techniques — the back-compat set.
_ORIGINAL_TECHNIQUES = ("gliner", "semantic_anchor", "keyword")

# Uncalibrated calibration priors for the three ADDED techniques
# (type-certainty taxonomy).
_NEW_TECHNIQUE_PRIORS: dict[str, dict[str, float]] = {
    "spacy": {"weight": 0.70, "floor": 0.30},
    "harvester": {"weight": 0.10, "floor": 0.00},
    "gst": {"weight": 0.95, "floor": 0.15},
}


def _make(**overrides: Any) -> Bundle:
    return Bundle(**(_REQUIRED | overrides))


# ============================================================================
# The technique set is extended to the six per-implementation keys
# ============================================================================


def test_credibility_weights_has_all_six_technique_fields() -> None:
    """``CredibilityWeights`` carries one field per
    per-implementation technique."""
    assert set(CredibilityWeights.model_fields) == set(_EXPECTED_TECHNIQUES)


def test_new_techniques_present_on_a_default_bundle() -> None:
    """spacy / harvester / gst are reachable on a bundle that declares
    no ``credibility_weights`` — they fall back to their priors."""
    cw = _make().credibility_weights
    for technique in ("spacy", "harvester", "gst"):
        cell = getattr(cw, technique)
        assert isinstance(cell, TechniqueCredibility)


def test_original_three_techniques_unchanged() -> None:
    """The 3→6 extension does not disturb the original technique set."""
    assert set(_ORIGINAL_TECHNIQUES).issubset(set(CredibilityWeights.model_fields))


# ============================================================================
# Single source of truth
# ============================================================================


def test_credibility_techniques_tuple_is_derived_from_model_fields() -> None:
    """``CREDIBILITY_TECHNIQUES`` is DERIVED from
    ``CredibilityWeights.model_fields`` — not a hand-maintained parallel
    list that could drift (the kgspin-core anti-pattern this
    forbids). Adding a technique is therefore one field line."""
    assert tuple(CredibilityWeights.model_fields) == CREDIBILITY_TECHNIQUES


def test_credibility_techniques_tuple_matches_expected_set() -> None:
    assert set(CREDIBILITY_TECHNIQUES) == set(_EXPECTED_TECHNIQUES)


def test_credibility_techniques_preserves_declaration_order() -> None:
    """The tuple order is the contract order — kgspin-core iterates it."""
    assert CREDIBILITY_TECHNIQUES == _EXPECTED_TECHNIQUES


# ============================================================================
# Uniform numeric constraints across ALL six cells
# ============================================================================


def test_every_technique_field_is_the_same_type() -> None:
    """All six fields are ``TechniqueCredibility`` — so the
    ``CredibilityCell`` ``ge=0.0, le=1.0`` bound applies uniformly and a
    new technique is a one-line field of the same type."""
    annotations = {
        f.annotation for f in CredibilityWeights.model_fields.values()
    }
    assert annotations == {TechniqueCredibility}


@pytest.mark.parametrize("technique", _EXPECTED_TECHNIQUES)
@pytest.mark.parametrize("bad_weight", [1.1, -0.1, 2.0])
def test_uniform_weight_bound_on_every_technique_base(
    technique: str, bad_weight: float
) -> None:
    """An out-of-[0,1] weight fails fast on EVERY technique's base cell —
    no cell drifts to a wider bound (a cell allowing an
    unbounded weight silently corrupts downstream aggregate scores)."""
    with pytest.raises(ValidationError) as exc:
        _make(
            credibility_weights={
                technique: {"base": {"weight": bad_weight, "floor": 0.5}}
            }
        )
    assert "weight" in str(exc.value)


@pytest.mark.parametrize("technique", _EXPECTED_TECHNIQUES)
@pytest.mark.parametrize("bad_floor", [1.1, -0.1])
def test_uniform_floor_bound_on_every_technique_base(
    technique: str, bad_floor: float
) -> None:
    """An out-of-[0,1] floor fails fast on every technique's base cell."""
    with pytest.raises(ValidationError) as exc:
        _make(
            credibility_weights={
                technique: {"base": {"weight": 0.5, "floor": bad_floor}}
            }
        )
    assert "floor" in str(exc.value)


@pytest.mark.parametrize("technique", _EXPECTED_TECHNIQUES)
def test_uniform_bound_inside_override_cells_on_every_technique(
    technique: str,
) -> None:
    """The bound is enforced inside ``overrides`` cells too — on every
    technique, not only the original three."""
    with pytest.raises(ValidationError) as exc:
        _make(
            credibility_weights={
                technique: {
                    "base": {"weight": 0.5, "floor": 0.5},
                    "overrides": {"DRUG": {"weight": 1.5, "floor": 0.5}},
                }
            }
        )
    assert "weight" in str(exc.value)


@pytest.mark.parametrize("technique", _EXPECTED_TECHNIQUES)
def test_boundary_values_zero_and_one_accepted_on_every_technique(
    technique: str,
) -> None:
    """The inclusive [0.0, 1.0] bounds load on every technique —
    harvester's floor 0.0 default is itself a boundary value."""
    bundle = _make(
        credibility_weights={
            technique: {"base": {"weight": 0.0, "floor": 0.0}},
        }
    )
    assert getattr(bundle.credibility_weights, technique).base.weight == 0.0
    bundle = _make(
        credibility_weights={
            technique: {"base": {"weight": 1.0, "floor": 1.0}},
        }
    )
    assert getattr(bundle.credibility_weights, technique).base.floor == 1.0


# ============================================================================
# Valid six-technique config loads
# ============================================================================


def test_full_six_technique_config_loads() -> None:
    """A bundle declaring all six techniques explicitly loads."""
    bundle = _make(
        credibility_weights={
            "gliner": {"base": {"weight": 0.6, "floor": 0.4}},
            "spacy": {"base": {"weight": 0.65, "floor": 0.35}},
            "harvester": {"base": {"weight": 0.1, "floor": 0.0}},
            "gst": {"base": {"weight": 0.97, "floor": 0.1}},
            "semantic_anchor": {"base": {"weight": 0.9, "floor": 0.1}},
            "keyword": {"base": {"weight": 1.0, "floor": 0.05}},
        }
    )
    cw = bundle.credibility_weights
    assert cw.spacy.base.weight == 0.65
    assert cw.harvester.base.floor == 0.0
    assert cw.gst.base.weight == 0.97


def test_new_technique_per_type_override_loads() -> None:
    """A discovery-pipeline technique carries sparse per-type overrides
    exactly like the original techniques."""
    bundle = _make(
        credibility_weights={
            "spacy": {
                "base": {"weight": 0.7, "floor": 0.3},
                "overrides": {"COMMERCIAL_OFFERING": {"weight": 0.5, "floor": 0.4}},
            }
        }
    )
    spacy = bundle.credibility_weights.spacy
    assert spacy.base.weight == 0.7
    assert spacy.overrides["COMMERCIAL_OFFERING"].weight == 0.5


# ============================================================================
# The discovery-pipeline technique priors
# ============================================================================


@pytest.mark.parametrize("technique", sorted(_NEW_TECHNIQUE_PRIORS))
def test_new_technique_default_priors(technique: str) -> None:
    """The three discovery-pipeline techniques carry the
    type-certainty taxonomy priors — explicit, NOT a flat 0.5/1.0."""
    cell = getattr(_make().credibility_weights, technique).base
    expected = _NEW_TECHNIQUE_PRIORS[technique]
    assert cell.weight == expected["weight"], (
        f"credibility default drift for {technique}.weight — re-derive "
        f"from kgspin-core's Calibration Curve and update in the same "
        f"commit."
    )
    assert cell.floor == expected["floor"], (
        f"credibility default drift for {technique}.floor."
    )


def test_harvester_is_a_floor_level_type_prior_only() -> None:
    """The Greedy Harvester is PURE-detection — it contributes spans,
    not type evidence. Its weight is a floor-level prior (well below the
    model-NER techniques) and its floor is 0.0 so a detected span is
    never gated out (Low-Recall Erasure)."""
    cw = _make().credibility_weights
    assert cw.harvester.base.weight < cw.gliner.base.weight
    assert cw.harvester.base.weight < cw.spacy.base.weight
    assert cw.harvester.base.floor == 0.0


def test_gst_is_the_highest_weight_type_certain_technique() -> None:
    """GST dep-parse definitions are TYPE-CERTAIN — type correct by
    construction → the highest credibility weight of all six."""
    cw = _make().credibility_weights
    weights = {t: getattr(cw, t).base.weight for t in CREDIBILITY_TECHNIQUES}
    assert weights["gst"] == max(weights.values())


def test_spacy_mirrors_gliner_as_a_correlated_model_ner() -> None:
    """spaCy NER and GLiNER are the same signal class and a correlated
    source — same uncalibrated prior."""
    cw = _make().credibility_weights
    assert cw.spacy.base.weight == cw.gliner.base.weight
    assert cw.spacy.base.floor == cw.gliner.base.floor


# ============================================================================
# Back-compat: the original 3-technique config loads
# ============================================================================


def test_back_compat_three_technique_config_still_loads() -> None:
    """A config declaring ONLY the original three techniques still loads
    — the 3→6 extension is additive (the earlier kgspin-blueprint
    shape)."""
    bundle = _make(
        credibility_weights={
            "gliner": {"base": {"weight": 0.7, "floor": 0.3}},
            "semantic_anchor": {"base": {"weight": 0.85, "floor": 0.15}},
            "keyword": {"base": {"weight": 0.9, "floor": 0.15}},
        }
    )
    assert bundle.credibility_weights.gliner.base.weight == 0.7


def test_back_compat_blueprint_financial_v0_2_1_shape_loads() -> None:
    """The exact ``credibility_weights`` shape on record in
    kgspin-blueprint ``financial-v0.2.1.yaml`` — three techniques, one
    GLiNER per-type override — loads unchanged against the 6-technique
    schema. The three new techniques fall back to their priors."""
    bundle = _make(
        credibility_weights={
            "gliner": {
                "base": {"weight": 0.70, "floor": 0.30},
                "overrides": {
                    "COMMERCIAL_OFFERING": {"weight": 0.55, "floor": 0.30}
                },
            },
            "semantic_anchor": {"base": {"weight": 0.85, "floor": 0.15}},
            "keyword": {"base": {"weight": 0.90, "floor": 0.15}},
        }
    )
    cw = bundle.credibility_weights
    # The declared three survive the trip.
    assert cw.gliner.overrides["COMMERCIAL_OFFERING"].weight == 0.55
    # The undeclared three fall back to their priors.
    assert cw.spacy.base.weight == 0.70
    assert cw.harvester.base.weight == 0.10
    assert cw.gst.base.weight == 0.95


def test_omitted_credibility_weights_yields_all_six_defaults() -> None:
    """A bundle omitting ``credibility_weights`` entirely gets a fully
    modeled six-technique matrix — the explicit calibration-prior
    fallback, never ``None``."""
    cw = _make().credibility_weights
    assert isinstance(cw, CredibilityWeights)
    for technique in CREDIBILITY_TECHNIQUES:
        assert isinstance(getattr(cw, technique), TechniqueCredibility)


# ============================================================================
# Closed-set fail-fast
# ============================================================================


def test_unregistered_technique_fails_fast() -> None:
    """An unregistered technique name fails the bundle load — the set is
    closed (extra='forbid'), never an open string keyspace. A
    custom-trained model is valid only once registered as a field in
    this contract."""
    with pytest.raises(ValidationError) as exc:
        _make(
            credibility_weights={
                "custom_drug_ner_v1": {"base": {"weight": 0.8, "floor": 0.2}}
            }
        )
    assert "custom_drug_ner_v1" in str(exc.value)


def test_casing_typo_of_a_valid_technique_fails_fast() -> None:
    """A casing typo of a real technique fails fast — closed-set
    validation is what prevents the cardinality pollution an open
    keyspace invites."""
    with pytest.raises(ValidationError):
        _make(credibility_weights={"GLiNER": {"base": {"weight": 0.7, "floor": 0.3}}})
    with pytest.raises(ValidationError):
        _make(credibility_weights={"SpaCy": {"base": {"weight": 0.7, "floor": 0.3}}})


def test_credibility_weights_rejects_unregistered_technique_directly() -> None:
    with pytest.raises(ValidationError):
        CredibilityWeights(harvester_v2={"base": {"weight": 0.5, "floor": 0.5}})


# ============================================================================
# Per-bundle independence — the new techniques too
# ============================================================================


def test_new_technique_defaults_are_independent_per_bundle() -> None:
    """``default_factory`` yields independent instances per Bundle for
    the new techniques — a shared instance would leak mutations."""
    a = Bundle(bundle_schema_version=SCHEMA_V2, domain="a", version="v0")
    b = Bundle(bundle_schema_version=SCHEMA_V2, domain="b", version="v0")
    for technique in ("spacy", "harvester", "gst"):
        assert getattr(a.credibility_weights, technique) is not getattr(
            b.credibility_weights, technique
        )
        assert getattr(a.credibility_weights, technique).overrides is not getattr(
            b.credibility_weights, technique
        ).overrides


# ============================================================================
# Round-trip — Bundle ↔ dict ↔ YAML for the six-technique config
# ============================================================================


def _rich_six_technique_bundle() -> Bundle:
    return _make(
        credibility_weights={
            "gliner": {
                "base": {"weight": 0.66, "floor": 0.34},
                "overrides": {"DRUG": {"weight": 0.4, "floor": 0.5}},
            },
            "spacy": {"base": {"weight": 0.71, "floor": 0.29}},
            "harvester": {
                "base": {"weight": 0.12, "floor": 0.0},
                "overrides": {"PERSON": {"weight": 0.05, "floor": 0.0}},
            },
            "gst": {"base": {"weight": 0.96, "floor": 0.14}},
            "semantic_anchor": {"base": {"weight": 0.88, "floor": 0.12}},
            "keyword": {"base": {"weight": 0.95, "floor": 0.1}},
        }
    )


def test_round_trip_six_technique_config_through_dict() -> None:
    original = _rich_six_technique_bundle()
    restored = Bundle(**original.model_dump())
    assert restored.credibility_weights == original.credibility_weights
    assert restored == original


def test_round_trip_six_technique_config_through_json_mode() -> None:
    original = _rich_six_technique_bundle()
    restored = Bundle(**original.model_dump(mode="json"))
    assert restored == original


def test_round_trip_six_technique_config_through_yaml() -> None:
    """Bundles are authored as YAML — the YAML round trip is the
    load-bearing one for the cross-repo contract."""
    yaml = pytest.importorskip("yaml")
    original = _rich_six_technique_bundle()
    reloaded = Bundle(**yaml.safe_load(yaml.safe_dump(original.model_dump(mode="json"))))
    assert reloaded == original
    # Spot-check a new technique's nested override survived the trip.
    assert reloaded.credibility_weights.harvester.overrides["PERSON"].weight == 0.05


# ============================================================================
# bundle-schema.json artifact — the cross-repo mechanical contract
# ============================================================================


def test_json_schema_surfaces_all_six_techniques() -> None:
    """The exported JSON Schema is what kgspin-core / kgspin-blueprint
    build against — assert the six-technique closed set is visible."""
    schema = Bundle.model_json_schema()
    props = schema["$defs"]["CredibilityWeights"]["properties"]
    assert set(props) == set(_EXPECTED_TECHNIQUES)


def test_json_schema_every_technique_refs_technique_credibility() -> None:
    """Every technique property resolves to ``TechniqueCredibility`` —
    the uniform-type guarantee is visible in the mechanical artifact.
    (Matched on the rendered property to stay robust across Pydantic's
    ``$ref`` / ``allOf`` emission styles.)"""
    import json

    props = Bundle.model_json_schema()["$defs"]["CredibilityWeights"]["properties"]
    for technique in _EXPECTED_TECHNIQUES:
        assert "TechniqueCredibility" in json.dumps(props[technique]), technique


def test_json_schema_credibility_weights_forbids_extra() -> None:
    """The closed set is enforced in the exported schema —
    ``additionalProperties: false``."""
    cw = Bundle.model_json_schema()["$defs"]["CredibilityWeights"]
    assert cw["additionalProperties"] is False


def test_export_tool_emits_six_technique_schema() -> None:
    """The ``export_bundle_schema`` helper renders the six-technique
    contract."""
    import json

    from kgspin_interface.tools.export_bundle_schema import render_bundle_schema

    parsed = json.loads(render_bundle_schema())
    props = parsed["$defs"]["CredibilityWeights"]["properties"]
    assert set(props) == set(_EXPECTED_TECHNIQUES)
