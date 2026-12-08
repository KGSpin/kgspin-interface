"""Tests for the new ``ExtractorConfigBase.features`` field and the
``PipelineFeatures`` shape.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from kgspin_interface.pipelines import (
    AgenticAnalystExtractorConfig,
    AgenticFlashExtractorConfig,
    DiscoveryDeepExtractorConfig,
    DiscoveryRapidExtractorConfig,
    FanOutBalancedExtractorConfig,
    PipelineFeatures,
)


def _fan_out_balanced_kwargs(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "extractor": "fan_out_balanced",
        "name": "fan_out_balanced_default",
        "version": "1.0",
        "description": "test",
    }
    base.update(overrides)
    return base


def test_pipeline_features_all_default_false() -> None:
    pf = PipelineFeatures()
    assert pf.use_entity_recognition_model is False
    assert pf.use_relation_extraction_model is False
    assert pf.use_type_classification_model is False
    assert pf.use_coreference_resolution_model is False
    assert pf.use_span_segmentation_model is False


def test_pipeline_features_round_trip() -> None:
    pf = PipelineFeatures(
        use_entity_recognition_model=True,
        use_relation_extraction_model=True,
    )
    rehydrated = PipelineFeatures(**pf.model_dump())
    assert rehydrated == pf


def test_extractor_config_default_features_block() -> None:
    cfg = FanOutBalancedExtractorConfig(**_fan_out_balanced_kwargs())  # type: ignore[arg-type]
    assert isinstance(cfg.features, PipelineFeatures)
    assert cfg.features.use_entity_recognition_model is False


def test_extractor_config_with_features_round_trips() -> None:
    cfg = FanOutBalancedExtractorConfig(  # type: ignore[arg-type]
        **_fan_out_balanced_kwargs(
            features=PipelineFeatures(use_entity_recognition_model=True),
        )
    )
    assert cfg.features.use_entity_recognition_model is True
    rehydrated = FanOutBalancedExtractorConfig(**cfg.model_dump())
    assert rehydrated.features == cfg.features


def test_features_inherited_by_every_extractor_config() -> None:
    """All extractor configs inherit ``features`` from
    ``ExtractorConfigBase``. Cardinality assertion."""
    discovery_rapid = DiscoveryRapidExtractorConfig(  # type: ignore[arg-type]
        extractor="discovery_rapid",
        name="x",
        version="1.0",
        description="x",
    )
    discovery_deep = DiscoveryDeepExtractorConfig(  # type: ignore[arg-type]
        extractor="discovery_deep",
        name="x",
        version="1.0",
        description="x",
    )
    flash = AgenticFlashExtractorConfig(  # type: ignore[arg-type]
        extractor="agentic_flash",
        name="x",
        version="1.0",
        description="x",
        prompt_template="t",
    )
    analyst = AgenticAnalystExtractorConfig(  # type: ignore[arg-type]
        extractor="agentic_analyst",
        name="x",
        version="1.0",
        description="x",
        h_module_prompt_template="h",
        l_module_prompt_template="l",
    )
    for cfg in (discovery_rapid, discovery_deep, flash, analyst):
        assert isinstance(cfg.features, PipelineFeatures)


def test_pipeline_features_extra_fields_rejected() -> None:
    with pytest.raises(ValidationError):
        PipelineFeatures(use_phantom_model=True)  # type: ignore[call-arg]


def test_package_root_export() -> None:
    from kgspin_interface import PipelineFeatures as PkgRoot
    assert PkgRoot is PipelineFeatures
