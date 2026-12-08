"""Bundle defaults track ExtractionBundle defaults.

For every promoted flat field added to ``Bundle``, this module asserts the
default value matches the corresponding default on the runtime
``kgspin_core.execution._bundle_types.ExtractionBundle`` dataclass.

The mapping is hardcoded here (rather than introspected from the sibling
repo) because:

1. kgspin-interface deliberately has zero dependency on kgspin-core (per
   ``pyproject.toml``: "Zero deps beyond pydantic"). Importing the
   dataclass would invert the dependency.
2. Hardcoding the expected defaults makes silent drift visible in code
   review — a Bundle default change shows up as a single-line edit
   here.

If kgspin-core's dataclass default changes, update the corresponding
row here and bump the cross-repo memo.

Contract: field defaults match the dataclass defaults verbatim.
"""

from __future__ import annotations

from typing import Any

import pytest

from kgspin_interface.bundle import Bundle
from kgspin_interface.version import SCHEMA_V2

# Defaults snapshot from
# `kgspin-core/src/kgspin_core/execution/_bundle_types.py`
# (kgspin-core@main as of 2026-04-26).
EXPECTED_DEFAULTS: dict[str, Any] = {
    # NLI rescore
    "nli_rescore_enabled": False,
    "nli_rescore_threshold": 0.45,
    "nli_entailment_min": 0.50,
    # GLiREL
    "glirel_head_enabled": False,
    "glirel_threshold": 0.3,
    "glirel_top_k": 1,
    # Inference-first
    "harvester_injection_enabled": False,
    "late_binding_enabled": False,
    # Pairwise
    "pairwise_head_enabled": False,
    "pairwise_threshold": 0.3,
    "pairwise_top_k": 1,
    "pairwise_jaccard_threshold": 0.5,
    # Hybrid search
    "hybrid_search_enabled": False,
    "hybrid_search_mode": "hybrid",
    "semantic_threshold": 0.3,
    # Discovery / Recall
    "recall_superset": False,
    "mid_sentence_promotion": True,
    "peer_promotion_enabled": True,
    "discovery_head_enabled": False,
    "discovery_verb_threshold": 0.55,
    "discovery_nli_enabled": False,
    "discovery_nli_types": (),
    "discovery_entropy_min_confidence": 0.65,
    "fingerprint_singleton_min_confidence": 0.50,
    "discovery_rapid_confidence_floor": 1.0,
    # Heuristic
    "heuristic_scorer_enabled": True,
    "heuristic_distance_weights": (1.0, 0.7, 0.4),
    # Tuning knobs — Bucket-2 canonical (matches ExtractionBundle, NOT seam)
    "confidence_threshold": 0.70,
    "q_head_threshold": 0.85,
    "greedy_slug_mode": False,
    "zero_determiner_sieve": True,
    # Fan-out optionals — None defaults preserve "missing knob → strategy default"
    "fan_out_top_k": None,
    "fan_out_confidence_floor": None,
    "fan_out_promotion_top_k": None,
    "fan_out_promotion_min_prior": None,
    "fan_out_type_compat_dominant_ratio": None,
    "fan_out_max_candidates_per_role": None,
    "fan_out_entity_mode": "greedy",
    # Type-prior weights
    "gliner_type_prior_weight": 0.7,
    "spacy_type_prior_weight": 0.6,
    "keyword_type_prior_weight": 0.4,
    # Other tunables
    "entity_index_enabled": False,
    "entity_index_lists": None,
    "entity_index_threshold": 0.85,
    # Linguistic schema mirror
    "linguistic_schema": "",
    # Provenance metadata
    "compiled_at": None,
}


@pytest.mark.parametrize("field_name", sorted(EXPECTED_DEFAULTS))
def test_bundle_default_matches_expected(field_name: str) -> None:
    bundle = Bundle(bundle_schema_version=SCHEMA_V2, domain="test", version="v0")
    assert getattr(bundle, field_name) == EXPECTED_DEFAULTS[field_name], (
        f"Bundle.{field_name} default drift detected. "
        "If kgspin-core's dataclass default changed, update EXPECTED_DEFAULTS "
        "here and bump the cross-repo memo."
    )


def test_collection_defaults_are_independent_per_instance() -> None:
    """Default collection factories MUST produce independent instances per
    Bundle (Pydantic v2 default_factory semantic). A single shared instance
    across bundles would cause silent cross-bundle leakage on mutation."""
    a = Bundle(bundle_schema_version=SCHEMA_V2, domain="a", version="v0")
    b = Bundle(bundle_schema_version=SCHEMA_V2, domain="b", version="v0")
    assert a.heuristic_scoring_weights is not b.heuristic_scoring_weights
    assert a.discovery_nli_hypothesis_templates is not b.discovery_nli_hypothesis_templates
    assert a.quantum_unification is not b.quantum_unification
    assert a.orchestration_model_mapping is not b.orchestration_model_mapping
