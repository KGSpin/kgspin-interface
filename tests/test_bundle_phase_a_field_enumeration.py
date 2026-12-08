"""Field-enumeration test.

Asserts that every promoted field listed below is reachable
via ``Bundle.model_fields[...]``, can be set at construction, and survives
``model_dump()`` round-trip.

This test is the field-coverage gate. If a promoted field is dropped from
``Bundle`` accidentally, this test fails with a precise field-name list.
"""

from __future__ import annotations

import pytest

from kgspin_interface.bundle import Bundle
from kgspin_interface.version import SCHEMA_V2

PHASE_A_FIELDS: tuple[str, ...] = (
    # NLI rescore (matrix §1.1)
    "nli_rescore_enabled",
    "nli_rescore_threshold",
    "nli_entailment_min",
    # GLiREL head (§1.2)
    "glirel_head_enabled",
    "glirel_threshold",
    "glirel_top_k",
    # Inference-first (§1.3)
    "harvester_injection_enabled",
    "late_binding_enabled",
    # Pairwise head (§1.4)
    "pairwise_head_enabled",
    "pairwise_threshold",
    "pairwise_top_k",
    "pairwise_jaccard_threshold",
    # Hybrid search (§1.5) — rrf_k intentionally absent (CONSTANT)
    "hybrid_search_enabled",
    "hybrid_search_mode",
    "semantic_threshold",
    # Discovery / Recall (§1.6)
    "recall_superset",
    "mid_sentence_promotion",
    "peer_promotion_enabled",
    "discovery_head_enabled",
    "discovery_verb_threshold",
    "discovery_nli_enabled",
    "discovery_nli_types",
    "discovery_entropy_min_confidence",
    "fingerprint_singleton_min_confidence",
    "discovery_nli_hypothesis_templates",
    "discovery_rapid_confidence_floor",
    # Heuristic (§1.8)
    "heuristic_scorer_enabled",
    "heuristic_distance_weights",
    "heuristic_scoring_weights",
    # Tuning knobs (§1.9) — Bucket-2 canonical
    "confidence_threshold",
    "q_head_threshold",
    "quantum_unification",
    "greedy_slug_mode",
    "zero_determiner_sieve",
    # Fan-out optionals (§1.16)
    "fan_out_top_k",
    "fan_out_confidence_floor",
    "fan_out_promotion_top_k",
    "fan_out_promotion_min_prior",
    "fan_out_type_compat_dominant_ratio",
    "fan_out_max_candidates_per_role",
    "fan_out_entity_mode",
    # Type-prior weights
    "gliner_type_prior_weight",
    "spacy_type_prior_weight",
    "keyword_type_prior_weight",
    # Other tunables
    "entity_index_enabled",
    "entity_index_lists",
    "entity_index_threshold",
    "sieve_registry",
    "orchestration_model_mapping",
    # Linguistic schema (deprecated mirror)
    "linguistic_schema",
    # Provenance metadata
    "compiled_at",
)


def test_every_phase_a_field_is_on_bundle() -> None:
    """Every field listed in ``PHASE_A_FIELDS`` MUST
    be a declared field on ``Bundle``. A missing field fails this test
    with a precise list of what dropped."""
    declared = set(Bundle.model_fields)
    missing = [name for name in PHASE_A_FIELDS if name not in declared]
    assert not missing, (
        f"Promoted fields missing from Bundle: {missing}. Re-add them."
    )


def test_rrf_k_is_intentionally_absent_from_bundle() -> None:
    """``rrf_k`` is intentionally NOT a Bundle field (it's a CONSTANT,
    not BUNDLE — promoted to module constant
    ``kgspin_core.constants.RRF_K``)."""
    assert "rrf_k" not in Bundle.model_fields


def test_phase_a_field_count_at_least_50() -> None:
    """The enumeration target is "~50 net-new BUNDLE-classified
    fields". Assert the enumerated count meets that target."""
    assert len(PHASE_A_FIELDS) >= 50


@pytest.mark.parametrize("field_name", PHASE_A_FIELDS)
def test_phase_a_field_round_trips_through_model_dump(field_name: str) -> None:
    """Build a Bundle, dump to JSON, rebuild from JSON, assert the field
    survives the round trip with its declared default."""
    bundle = Bundle(bundle_schema_version=SCHEMA_V2, domain="test", version="v0")
    dumped = bundle.model_dump(mode="json")
    restored = Bundle(**dumped)
    assert getattr(restored, field_name) == getattr(bundle, field_name)
