"""Superposition restoration — schema tests.

Covers:

- ``credibility_weights`` is a sparse-override matrix on ``Bundle``;
  valid configs (full, sparse-by-technique, with per-type overrides)
  load.
- The 3 superposition threshold fields are first-class + typed.
- Malformed credibility config fails the bundle load FAST (unknown
  technique, non-numeric weight, weight/floor ∉ [0, 1], stray keys).
  No silent default-fill.
- Negative tests: explicit out-of-bounds numerics (weight 1.1, −0.1)
  trigger the fail-fast path.
- Round-trip ``Bundle`` ↔ dict ↔ YAML for every new field.
- A bundle omitting ``credibility_weights`` loads via the explicit
  back-compat default fallback (modeled, not None, calibration-prior
  values).
- ``superposition_entropy_threshold`` is an entropy, NOT a confidence:
  values > 1.0 are accepted (it is deliberately not bounded le=1.0).
- The JSON Schema export surfaces the credibility sub-models — the
  concrete mechanical artifact the kgspin-core / kgspin-blueprint teams
  build against.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from kgspin_interface.bundle import (
    Bundle,
    CredibilityCell,
    CredibilityWeights,
    TechniqueCredibility,
)
from kgspin_interface.version import SCHEMA_V2

_REQUIRED: dict[str, Any] = {"bundle_schema_version": SCHEMA_V2, "domain": "test-domain", "version": "v0"}


def _make(**overrides: Any) -> Bundle:
    return Bundle(**(_REQUIRED | overrides))


# ============================================================================
# Back-compat default fallback
# ============================================================================
#
# The default fallback is modeled EXPLICITLY in the Pydantic schema and
# its values are uncalibrated priors derived from qualitative
# calibration evidence — NOT an arbitrary 0.5 / 1.0. These values are the cross-repo contract
# default until kgspin-core's Credibility Calibration Curve lands; if
# the curve revises them, update this snapshot in the same commit.
_EXPECTED_DEFAULT_CELLS: dict[str, dict[str, float]] = {
    "gliner": {"weight": 0.70, "floor": 0.30},
    "semantic_anchor": {"weight": 0.85, "floor": 0.15},
    "keyword": {"weight": 0.90, "floor": 0.15},
}


def test_omitted_credibility_weights_applies_explicit_default() -> None:
    """A bundle that omits ``credibility_weights`` loads — and the
    default is a fully-modeled ``CredibilityWeights``, not ``None``."""
    bundle = _make()
    assert isinstance(bundle.credibility_weights, CredibilityWeights)


@pytest.mark.parametrize("technique", sorted(_EXPECTED_DEFAULT_CELLS))
def test_default_fallback_values_are_calibration_priors(technique: str) -> None:
    """The default fallback values are the documented calibration priors
    — explicitly NOT a flat 0.5 / 1.0."""
    bundle = _make()
    cell = getattr(bundle.credibility_weights, technique).base
    expected = _EXPECTED_DEFAULT_CELLS[technique]
    assert cell.weight == expected["weight"], (
        f"credibility default drift for {technique}.weight — if "
        f"kgspin-core's Calibration Curve revised it, update the "
        f"snapshot and the bundle.py constant in the same commit."
    )
    assert cell.floor == expected["floor"], (
        f"credibility default drift for {technique}.floor."
    )


def test_default_fallback_overrides_maps_are_empty() -> None:
    """Each default technique declares only its base cell — no per-type
    overrides (the sparse-override invariant)."""
    cw = _make().credibility_weights
    assert cw.gliner.overrides == {}
    assert cw.semantic_anchor.overrides == {}
    assert cw.keyword.overrides == {}


def test_gliner_default_discounts_raw_confidence() -> None:
    """The whole point of the credibility contract: GLiNER's default
    weight is < 1.0 — raw confidence is NOT trusted 1:1."""
    assert _make().credibility_weights.gliner.base.weight < 1.0


def test_credibility_default_instances_are_independent_per_bundle() -> None:
    """``default_factory`` must yield independent instances per Bundle —
    a shared instance would leak mutations across bundles."""
    a = Bundle(bundle_schema_version=SCHEMA_V2, domain="a", version="v0")
    b = Bundle(bundle_schema_version=SCHEMA_V2, domain="b", version="v0")
    assert a.credibility_weights is not b.credibility_weights
    assert a.credibility_weights.gliner.overrides is not (
        b.credibility_weights.gliner.overrides
    )


# ============================================================================
# Valid configs load — full, sparse-by-technique, with overrides
# ============================================================================


def test_full_explicit_credibility_config_loads() -> None:
    bundle = _make(
        credibility_weights={
            "gliner": {"base": {"weight": 0.6, "floor": 0.4}},
            "semantic_anchor": {"base": {"weight": 0.9, "floor": 0.1}},
            "keyword": {"base": {"weight": 1.0, "floor": 0.05}},
        }
    )
    assert bundle.credibility_weights.gliner.base.weight == 0.6
    assert bundle.credibility_weights.keyword.base.weight == 1.0


def test_sparse_config_declares_one_technique_rest_default() -> None:
    """Sparse-by-technique: declaring only ``gliner`` leaves the other
    two techniques at their calibration-prior defaults."""
    bundle = _make(
        credibility_weights={"gliner": {"base": {"weight": 0.5, "floor": 0.5}}}
    )
    assert bundle.credibility_weights.gliner.base.weight == 0.5
    # Untouched techniques fall back to the prior.
    assert bundle.credibility_weights.semantic_anchor.base.weight == 0.85
    assert bundle.credibility_weights.keyword.base.weight == 0.90


def test_sparse_per_type_override_loads() -> None:
    """A bundle author declares ONLY the type cells that deviate — the
    sparse-override matrix."""
    bundle = _make(
        credibility_weights={
            "gliner": {
                "base": {"weight": 0.7, "floor": 0.3},
                "overrides": {
                    "DRUG": {"weight": 0.4, "floor": 0.5},
                    "COMPANY": {"weight": 0.8, "floor": 0.2},
                },
            }
        }
    )
    gliner = bundle.credibility_weights.gliner
    assert gliner.base.weight == 0.7
    assert gliner.overrides["DRUG"].weight == 0.4
    assert gliner.overrides["COMPANY"].floor == 0.2
    # A type with no override entry is NOT enumerated — it uses base.
    assert "PERSON" not in gliner.overrides


def test_boundary_values_zero_and_one_accepted() -> None:
    """weight/floor are unit-interval; the inclusive bounds load."""
    bundle = _make(
        credibility_weights={
            "gliner": {"base": {"weight": 0.0, "floor": 0.0}},
            "keyword": {"base": {"weight": 1.0, "floor": 1.0}},
        }
    )
    assert bundle.credibility_weights.gliner.base.weight == 0.0
    assert bundle.credibility_weights.keyword.base.floor == 1.0


# ============================================================================
# Fail-fast — malformed credibility config
# ============================================================================


def test_unknown_technique_fails_fast() -> None:
    """An unknown technique name (typo or stray key) fails the load —
    extra='forbid' on the closed technique set.

    NB: ``spacy`` became a recognized technique when the set was
    extended from 3 to 6; ``custom_ner`` stands in here as a genuinely
    unregistered name — a custom-trained model is only valid once
    registered in this contract."""
    with pytest.raises(ValidationError) as exc:
        _make(
            credibility_weights={
                "gliner": {"base": {"weight": 0.5, "floor": 0.5}},
                "custom_ner": {"base": {"weight": 0.5, "floor": 0.5}},
            }
        )
    assert "custom_ner" in str(exc.value)


def test_typo_technique_name_fails_fast() -> None:
    with pytest.raises(ValidationError) as exc:
        _make(
            credibility_weights={
                "gliner_v2": {"base": {"weight": 0.5, "floor": 0.5}}
            }
        )
    assert "gliner_v2" in str(exc.value)


@pytest.mark.parametrize("bad_weight", [1.1, -0.1, 2.0, -1.0])
def test_out_of_bounds_weight_fails_fast(bad_weight: float) -> None:
    """Negative test: an out-of-[0,1] weight
    triggers the fail-fast path — bounds enforced by the schema layer,
    not downstream."""
    with pytest.raises(ValidationError) as exc:
        _make(
            credibility_weights={
                "gliner": {"base": {"weight": bad_weight, "floor": 0.5}}
            }
        )
    assert "weight" in str(exc.value)


@pytest.mark.parametrize("bad_floor", [1.1, -0.1])
def test_out_of_bounds_floor_fails_fast(bad_floor: float) -> None:
    with pytest.raises(ValidationError) as exc:
        _make(
            credibility_weights={
                "gliner": {"base": {"weight": 0.5, "floor": bad_floor}}
            }
        )
    assert "floor" in str(exc.value)


def test_non_numeric_weight_fails_fast() -> None:
    with pytest.raises(ValidationError) as exc:
        _make(
            credibility_weights={
                "gliner": {"base": {"weight": "high", "floor": 0.5}}
            }
        )
    assert "weight" in str(exc.value)


def test_out_of_bounds_override_cell_fails_fast() -> None:
    """The bound is enforced inside ``overrides`` cells too, not only on
    the base cell."""
    with pytest.raises(ValidationError) as exc:
        _make(
            credibility_weights={
                "gliner": {
                    "base": {"weight": 0.7, "floor": 0.3},
                    "overrides": {"DRUG": {"weight": 1.5, "floor": 0.5}},
                }
            }
        )
    assert "weight" in str(exc.value)


def test_stray_key_inside_cell_fails_fast() -> None:
    """extra='forbid' on ``CredibilityCell`` — a stray/typo'd key fails
    rather than being silently dropped."""
    with pytest.raises(ValidationError) as exc:
        _make(
            credibility_weights={
                "gliner": {
                    "base": {"weight": 0.5, "floor": 0.5, "flooor": 0.1}
                }
            }
        )
    assert "flooor" in str(exc.value)


def test_missing_base_cell_fails_fast() -> None:
    """``base`` is required on ``TechniqueCredibility`` — declaring a
    technique with only ``overrides`` and no base fails the load."""
    with pytest.raises(ValidationError) as exc:
        _make(
            credibility_weights={
                "gliner": {"overrides": {"DRUG": {"weight": 0.4, "floor": 0.5}}}
            }
        )
    assert "base" in str(exc.value)


def test_stray_key_at_technique_level_fails_fast() -> None:
    with pytest.raises(ValidationError) as exc:
        _make(
            credibility_weights={
                "gliner": {
                    "base": {"weight": 0.5, "floor": 0.5},
                    "bogus": True,
                }
            }
        )
    assert "bogus" in str(exc.value)


# ============================================================================
# Superposition threshold fields — first-class + typed
# ============================================================================


def test_superposition_fields_are_declared_on_bundle() -> None:
    """T2-δ flagged these declared-but-ghost — assert they are now real
    schema (in ``Bundle.model_fields``)."""
    for name in (
        "superposition_entropy_threshold",
        "superposition_pool_cap",
        "superposition_min_confidence",
    ):
        assert name in Bundle.model_fields, f"{name} missing from Bundle"


def test_superposition_defaults_mirror_core_hardcoded_values() -> None:
    """Defaults mirror kgspin-core's CURRENT hardcoded values so the
    initial cross-repo deployment is zero-regression."""
    bundle = _make()
    assert bundle.superposition_entropy_threshold == 1.5  # superposition_collapse.py
    assert bundle.superposition_pool_cap == 10  # DEFAULT_POOL_CAP
    assert bundle.superposition_min_confidence == 0.3  # superposition_collapse.py


def test_superposition_field_types() -> None:
    assert Bundle.model_fields["superposition_entropy_threshold"].annotation is float
    assert Bundle.model_fields["superposition_pool_cap"].annotation is int
    assert Bundle.model_fields["superposition_min_confidence"].annotation is float


@pytest.mark.parametrize("entropy", [1.5, 2.0, 3.32, 6.64])
def test_entropy_threshold_accepts_values_above_one(entropy: float) -> None:
    """``superposition_entropy_threshold`` is a Shannon entropy in bits,
    NOT a probability — it is deliberately not bounded le=1.0. Values
    above 1.0 (the default 1.5 itself, and up to log2(pool_cap)) load."""
    bundle = _make(superposition_entropy_threshold=entropy)
    assert bundle.superposition_entropy_threshold == entropy


def test_entropy_threshold_rejects_negative() -> None:
    with pytest.raises(ValidationError) as exc:
        _make(superposition_entropy_threshold=-0.1)
    assert "superposition_entropy_threshold" in str(exc.value)


@pytest.mark.parametrize("bad_cap", [0, -1, 101])
def test_pool_cap_out_of_bounds_rejected(bad_cap: int) -> None:
    with pytest.raises(ValidationError) as exc:
        _make(superposition_pool_cap=bad_cap)
    assert "superposition_pool_cap" in str(exc.value)


@pytest.mark.parametrize("bad_conf", [1.1, -0.1])
def test_min_confidence_out_of_bounds_rejected(bad_conf: float) -> None:
    with pytest.raises(ValidationError) as exc:
        _make(superposition_min_confidence=bad_conf)
    assert "superposition_min_confidence" in str(exc.value)


# ============================================================================
# Round-trip — Bundle ↔ dict ↔ YAML
# ============================================================================


def _rich_bundle() -> Bundle:
    """A bundle exercising every new field with non-default values."""
    return _make(
        credibility_weights={
            "gliner": {
                "base": {"weight": 0.65, "floor": 0.35},
                "overrides": {"DRUG": {"weight": 0.4, "floor": 0.5}},
            },
            "semantic_anchor": {"base": {"weight": 0.88, "floor": 0.12}},
            "keyword": {"base": {"weight": 0.95, "floor": 0.1}},
        },
        superposition_entropy_threshold=2.25,
        superposition_pool_cap=16,
        superposition_min_confidence=0.42,
    )


def test_round_trip_through_dict() -> None:
    """Bundle → dict → Bundle preserves every new field exactly."""
    original = _rich_bundle()
    restored = Bundle(**original.model_dump())
    assert restored.credibility_weights == original.credibility_weights
    assert (
        restored.superposition_entropy_threshold
        == original.superposition_entropy_threshold
    )
    assert restored.superposition_pool_cap == original.superposition_pool_cap
    assert (
        restored.superposition_min_confidence
        == original.superposition_min_confidence
    )
    assert restored == original


def test_round_trip_through_json_mode_dict() -> None:
    original = _rich_bundle()
    restored = Bundle(**original.model_dump(mode="json"))
    assert restored == original


def test_round_trip_through_yaml() -> None:
    """Bundle → YAML → Bundle preserves every new field — bundles are
    authored as YAML, so the YAML round trip is the load-bearing one."""
    yaml = pytest.importorskip("yaml")
    original = _rich_bundle()
    serialized = yaml.safe_dump(original.model_dump(mode="json"))
    reloaded = Bundle(**yaml.safe_load(serialized))
    assert reloaded == original
    # Spot-check the nested sparse override survived the YAML trip.
    assert reloaded.credibility_weights.gliner.overrides["DRUG"].weight == 0.4


def test_default_bundle_round_trips_through_yaml() -> None:
    """A bundle that omits the new config still round-trips — the
    explicit default fallback serializes and re-parses cleanly."""
    yaml = pytest.importorskip("yaml")
    original = _make()
    reloaded = Bundle(**yaml.safe_load(yaml.safe_dump(original.model_dump(mode="json"))))
    assert reloaded.credibility_weights == original.credibility_weights


# ============================================================================
# Sub-model construction + strictness
# ============================================================================


def test_credibility_cell_constructs_directly() -> None:
    cell = CredibilityCell(weight=0.7, floor=0.3)
    assert cell.weight == 0.7 and cell.floor == 0.3


def test_credibility_cell_is_frozen() -> None:
    """Sub-models are frozen — shadow mutation would silently change a
    canonical bundle hash."""
    cell = CredibilityCell(weight=0.7, floor=0.3)
    with pytest.raises(ValidationError):
        cell.weight = 0.9  # type: ignore[misc]


def test_technique_credibility_rejects_unknown_field() -> None:
    with pytest.raises(ValidationError):
        TechniqueCredibility(
            base=CredibilityCell(weight=0.5, floor=0.5), bogus=1
        )


def test_credibility_weights_rejects_unknown_technique_directly() -> None:
    # ``custom_ner`` is unregistered — ``spacy`` is now a valid technique
    # (the technique set was extended from 3 to 6).
    with pytest.raises(ValidationError):
        CredibilityWeights(custom_ner={"base": {"weight": 0.5, "floor": 0.5}})


# ============================================================================
# JSON Schema export artifact
# ============================================================================


def test_json_schema_export_surfaces_credibility_models() -> None:
    """The JSON Schema export is the concrete mechanical artifact the
    kgspin-core / kgspin-blueprint teams build against. Assert the
    credibility sub-models are reachable in it."""
    schema = Bundle.model_json_schema()
    defs = schema.get("$defs", {})
    assert "CredibilityWeights" in defs
    assert "TechniqueCredibility" in defs
    assert "CredibilityCell" in defs
    # The closed technique set is visible in the exported schema —
    # extended from 3 to 6 techniques.
    technique_props = defs["CredibilityWeights"]["properties"]
    assert set(technique_props) == {
        "gliner",
        "spacy",
        "harvester",
        "gst",
        "semantic_anchor",
        "keyword",
    }


def test_json_schema_export_records_credibility_bounds() -> None:
    """The [0, 1] bounds on weight/floor appear in the exported schema —
    downstream teams build against the mechanical bounds, not prose."""
    cell = Bundle.model_json_schema()["$defs"]["CredibilityCell"]["properties"]
    assert cell["weight"]["minimum"] == 0.0
    assert cell["weight"]["maximum"] == 1.0
    assert cell["floor"]["minimum"] == 0.0
    assert cell["floor"]["maximum"] == 1.0


def test_json_schema_entropy_threshold_has_no_upper_bound() -> None:
    """``superposition_entropy_threshold`` exports ge=0.0 with NO
    maximum — confirms it is contractually an entropy, not a
    probability."""
    props = Bundle.model_json_schema()["properties"]
    entropy = props["superposition_entropy_threshold"]
    assert entropy["minimum"] == 0.0
    assert "maximum" not in entropy


# ============================================================================
# export_bundle_schema tool — the artifact-generation helper
# ============================================================================


def test_export_tool_renders_valid_json_schema() -> None:
    """``render_bundle_schema`` emits parseable JSON carrying the
    credibility contract — the mechanical artifact for cross-repo
    builds."""
    import json

    from kgspin_interface.tools.export_bundle_schema import render_bundle_schema

    parsed = json.loads(render_bundle_schema())
    assert "CredibilityWeights" in parsed["$defs"]
    assert "superposition_pool_cap" in parsed["properties"]


def test_export_tool_writes_file(tmp_path: Any) -> None:
    """The tool's ``main`` writes the schema to the requested path."""
    import json

    from kgspin_interface.tools.export_bundle_schema import main

    out = tmp_path / "bundle-schema.json"
    assert main([str(out)]) == 0
    assert json.loads(out.read_text())["$defs"]["CredibilityCell"]


def test_export_tool_is_deterministic() -> None:
    """Re-export is byte-stable (sorted keys) so the committed artifact
    diffs cleanly when the schema changes."""
    from kgspin_interface.tools.export_bundle_schema import render_bundle_schema

    assert render_bundle_schema() == render_bundle_schema()
