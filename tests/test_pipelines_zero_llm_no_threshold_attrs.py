"""Bucket-2 seam duplicate retirement.

Asserts that ``_ZeroLLMExtractorBase`` no longer carries
``confidence_threshold`` or ``q_head_threshold`` attributes. The canonical
home for both is ``Bundle.confidence_threshold`` /
``Bundle.q_head_threshold`` (Bucket 2 — DOMAIN, tuner-mutable per
domain).
"""

from __future__ import annotations

from kgspin_interface.pipelines import (
    DiscoveryBalancedExtractorConfig,
    DiscoveryDeepExtractorConfig,
    DiscoveryRapidExtractorConfig,
    FanOutBalancedExtractorConfig,
    FanOutDeepExtractorConfig,
    FanOutRapidExtractorConfig,
    _ZeroLLMExtractorBase,
)


def test_zero_llm_base_has_no_confidence_threshold_attr() -> None:
    assert "confidence_threshold" not in _ZeroLLMExtractorBase.model_fields


def test_zero_llm_base_has_no_q_head_threshold_attr() -> None:
    assert "q_head_threshold" not in _ZeroLLMExtractorBase.model_fields


def test_zero_llm_subclasses_have_no_seam_thresholds() -> None:
    """All six concrete zero-LLM extractor configs inherit from the
    base; verify the retirement propagates."""
    for cls in (
        DiscoveryRapidExtractorConfig,
        DiscoveryBalancedExtractorConfig,
        DiscoveryDeepExtractorConfig,
        FanOutRapidExtractorConfig,
        FanOutBalancedExtractorConfig,
        FanOutDeepExtractorConfig,
    ):
        assert "confidence_threshold" not in cls.model_fields, cls
        assert "q_head_threshold" not in cls.model_fields, cls


def test_zero_llm_base_still_has_linguistic_schema() -> None:
    """``linguistic_schema`` stays on the seam — that's the canonical home
    per the matrix correction. The Bundle copy is the deprecated mirror,
    not the other way around."""
    assert "linguistic_schema" in _ZeroLLMExtractorBase.model_fields
