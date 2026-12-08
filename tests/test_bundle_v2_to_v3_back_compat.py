"""Additive back-compat test for the range-bounded Bundle.

Asserts that Bundle data shapes valid under SCHEMA_V2 (value `"2.0"`)
continue to validate under the extended Bundle (SCHEMA_V2 value
`"3.0"`). The extension is *additive* — every legitimate SCHEMA_V2 bundle
remains a legitimate Bundle under V3, modulo the documented nuance that
range constraints can newly reject values that previously parsed without
bounds.

The module exercises a hand-built dict that emulates a SCHEMA_V2 bundle's
authoring fields and runtime tunables in their honored-set slice form,
mirroring the kgspin-core validator hook's typical input shape.
"""

from __future__ import annotations

import pytest

from kgspin_interface.bundle import Bundle
from kgspin_interface.version import SCHEMA_V2


def _synthetic_v2_authoring_dict() -> dict:
    """A SCHEMA_V2-shaped bundle authoring dict. Matches the runtime
    surface a kgspin-core slice would feed into ``Bundle(**slice)``."""
    return {
        "domain": "synthetic",
        "version": "v2",
        "name": "synthetic-v2",
        "description": "synthetic bundle for back-compat tests",
        # Flat fields with within-bound tunings (typical production values)
        "nli_rescore_enabled": True,
        "nli_rescore_threshold": 0.5,
        "nli_entailment_min": 0.7,
        "glirel_head_enabled": True,
        "glirel_threshold": 0.4,
        "glirel_top_k": 5,
        "pairwise_head_enabled": True,
        "pairwise_threshold": 0.35,
        "pairwise_top_k": 3,
        "pairwise_jaccard_threshold": 0.6,
        "hybrid_search_enabled": True,
        "hybrid_search_mode": "hybrid",
        "semantic_threshold": 0.4,
        "discovery_head_enabled": True,
        "discovery_verb_threshold": 0.55,
        "discovery_entropy_min_confidence": 0.65,
        "fan_out_entity_mode": "greedy+gliner",
        "fan_out_top_k": 5,
        "fan_out_confidence_floor": 0.3,
        "confidence_threshold": 0.7,
        "q_head_threshold": 0.85,
        "linguistic_schema": "v7.1",
        "bundle_schema_version": SCHEMA_V2,
    }


def test_synthetic_v2_authoring_dict_validates_under_phase_a_bundle() -> None:
    """A representative SCHEMA_V2-shaped dict (with within-bound tunings)
    parses through the extended Bundle without raising."""
    Bundle(**_synthetic_v2_authoring_dict())


def test_minimal_v2_bundle_validates_unchanged() -> None:
    """The smallest legitimate SCHEMA_V2 bundle (just domain + version)
    parses unchanged. The extension is additive."""
    bundle = Bundle(bundle_schema_version=SCHEMA_V2, domain="empty", version="v0")
    assert bundle.domain == "empty"


def test_out_of_range_glirel_top_k_is_rejected() -> None:
    """The range constraints CAN newly reject values that
    previously parsed without bounds. ``glirel_top_k=25`` is the
    canonical example."""
    from pydantic import ValidationError
    payload = _synthetic_v2_authoring_dict() | {"glirel_top_k": 25}
    with pytest.raises(ValidationError):
        Bundle(**payload)
