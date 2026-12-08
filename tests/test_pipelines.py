"""Tests for the discriminated-union PipelineConfig schema.

Schema version 2 replaces the earlier stages-based shape with
per-extractor discriminated subclasses. These tests lock in the
discriminator semantics, the per-extractor required fields, and the
focused errors ``load_pipeline_config`` surfaces.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from kgspin_interface.pipelines import (
    AgenticAnalystExtractorConfig,
    AgenticFlashExtractorConfig,
    DiscoveryBalancedExtractorConfig,
    DiscoveryDeepExtractorConfig,
    DiscoveryRapidExtractorConfig,
    FanOutBalancedExtractorConfig,
    PipelineConfigError,
    PreprocessorSpec,
    load_pipeline_config,
)
from kgspin_interface.version import PIPELINE_CONFIG_SCHEMA_VERSION


def test_schema_version_is_two():
    assert PIPELINE_CONFIG_SCHEMA_VERSION == 2


def test_fan_out_balanced_parses_and_returns_subclass():
    raw = {
        "extractor": "fan_out_balanced",
        "name": "fan-out-balanced",
        "version": "v1",
        "description": "Signal fan-out (balanced tier)",
    }
    cfg = load_pipeline_config(raw)
    assert isinstance(cfg, FanOutBalancedExtractorConfig)
    assert cfg.name == "fan-out-balanced"
    assert cfg.version == "v1"
    assert cfg.schema_version == 2


def test_discovery_rapid_parses():
    raw = {
        "extractor": "discovery_rapid",
        "name": "discovery-rapid",
        "version": "v1",
        "description": "spaCy-only producer + 5-rule L-Module tail",
    }
    assert isinstance(load_pipeline_config(raw), DiscoveryRapidExtractorConfig)


def test_discovery_balanced_parses():
    raw = {
        "extractor": "discovery_balanced",
        "name": "discovery-balanced",
        "version": "v1",
        "description": "spaCy + harvester + GST",
    }
    assert isinstance(load_pipeline_config(raw), DiscoveryBalancedExtractorConfig)


def test_discovery_deep_parses():
    raw = {
        "extractor": "discovery_deep",
        "name": "discovery-deep",
        "version": "v1",
        "description": "zero-token full deterministic pipeline",
    }
    assert isinstance(load_pipeline_config(raw), DiscoveryDeepExtractorConfig)


def test_agentic_flash_requires_prompt_template():
    raw = {
        "extractor": "agentic_flash",
        "name": "agentic-flash",
        "version": "v1",
        "description": "LLM Full Shot",
    }
    with pytest.raises(PipelineConfigError):
        load_pipeline_config(raw)


def test_agentic_flash_with_prompt_template_parses():
    raw = {
        "extractor": "agentic_flash",
        "name": "agentic-flash",
        "version": "v1",
        "description": "LLM Full Shot",
        "prompt_template": "Extract from {text}",
    }
    cfg = load_pipeline_config(raw)
    assert isinstance(cfg, AgenticFlashExtractorConfig)
    assert cfg.prompt_template == "Extract from {text}"
    # max_tokens defaults to None so Gemini's model default applies —
    # no hard cap in the config.
    assert cfg.max_tokens is None
    assert cfg.chunk_max_chars == 30000


# --- (0.19.0): agentic knob bounds ---
# Universal invariants only — these reject
# values that are meaningless/broken for ANY config, not tenant defaults.


def _flash_raw(**overrides):
    raw = {
        "extractor": "agentic_flash",
        "name": "agentic-flash",
        "version": "v1",
        "description": "LLM Full Shot",
        "prompt_template": "Extract from {text}",
    }
    raw.update(overrides)
    return raw


@pytest.mark.parametrize("field,bad_value", [
    ("chunk_overlap", -5.0),    # a verified repro
    ("chunk_overlap", 1.0),     # non-advancing window — loops forever
    ("chunk_overlap", 2.5),
    ("temperature", 99),        # a verified repro
    ("temperature", -0.1),
    ("chunk_max_chars", 0),
    ("chunk_max_chars", -100),
    ("max_tokens", 0),
    ("max_tokens", -1),
    ("retry_on_parse_error", -1),
])
def test_agentic_flash_rejects_out_of_bounds_knob(field, bad_value):
    with pytest.raises(PipelineConfigError):
        load_pipeline_config(_flash_raw(**{field: bad_value}))


@pytest.mark.parametrize("field,bad_value", [
    ("chunk_overlap", -5.0),
    ("temperature", 99),
])
def test_agentic_analyst_rejects_out_of_bounds_knob(field, bad_value):
    raw = {
        "extractor": "agentic_analyst",
        "name": "agentic-analyst",
        "version": "v1",
        "description": "Multi-stage",
        "h_module_prompt_template": "H prompt",
        "l_module_prompt_template": "L prompt",
        field: bad_value,
    }
    with pytest.raises(PipelineConfigError):
        load_pipeline_config(raw)


@pytest.mark.parametrize("field,ok_value", [
    # Universal bounds must NOT reject legitimate exotic configs.
    ("chunk_overlap", 0.0),
    ("chunk_overlap", 0.75),   # above installation's le=0.5 default — allowed here
    ("temperature", 2.0),      # loosest vendor max — allowed
    ("chunk_max_chars", 1),    # tiny but arithmetically valid
    ("max_tokens", 1),
    ("retry_on_parse_error", 0),
])
def test_agentic_flash_accepts_boundary_values(field, ok_value):
    cfg = load_pipeline_config(_flash_raw(**{field: ok_value}))
    assert getattr(cfg, field) == ok_value


def test_agentic_analyst_requires_both_prompts():
    raw = {
        "extractor": "agentic_analyst",
        "name": "agentic-analyst",
        "version": "v1",
        "description": "Multi-stage",
        "h_module_prompt_template": "H prompt",
    }
    with pytest.raises(PipelineConfigError):
        load_pipeline_config(raw)


def test_agentic_analyst_with_both_prompts_parses():
    raw = {
        "extractor": "agentic_analyst",
        "name": "agentic-analyst",
        "version": "v1",
        "description": "Multi-stage",
        "h_module_prompt_template": "H prompt",
        "l_module_prompt_template": "L prompt",
    }
    cfg = load_pipeline_config(raw)
    assert isinstance(cfg, AgenticAnalystExtractorConfig)
    assert cfg.h_module_prompt_template == "H prompt"
    assert cfg.l_module_prompt_template == "L prompt"


def test_missing_discriminator_gives_focused_error():
    raw = {"name": "x", "version": "v1", "description": "x"}
    with pytest.raises(PipelineConfigError) as exc:
        load_pipeline_config(raw)
    assert "extractor" in str(exc.value)
    assert "fan_out_balanced" in str(exc.value)


def test_unknown_discriminator_rejected():
    raw = {
        "extractor": "not_a_real_extractor",
        "name": "x",
        "version": "v1",
        "description": "x",
    }
    with pytest.raises(PipelineConfigError):
        load_pipeline_config(raw)


def test_trained_discriminators_rejected_after_retirement():
    """The
    ``fan_out_trained`` family and ``discovery_*_trained`` variants
    were retired in 0.13.0. Their discriminator literals must no
    longer parse — pipelines written against 0.12.x need to migrate
    to vanilla ``fan_out`` / ``discovery_*``."""
    for retired in (
        "fan_out_trained",
        "fan_out_trained_pure",
        "fan_out_trained_fallback",
        "fan_out_trained_coalesce",
        "discovery_rapid_trained",
        "discovery_deep_trained",
    ):
        raw = {
            "extractor": retired,
            "name": retired,
            "version": "v1",
            "description": "a retired extractor tag",
        }
        with pytest.raises(PipelineConfigError):
            load_pipeline_config(raw)


def test_preprocessor_spec_parses_inside_config():
    raw = {
        "extractor": "fan_out_balanced",
        "name": "fan-out-balanced",
        "version": "v1",
        "description": "x",
        "preprocessors": [
            {"name": "ixbrl_strip", "phase": "pre", "file_types": [".html"]},
            {"name": "html_entity_decode", "phase": "post"},
        ],
    }
    cfg = load_pipeline_config(raw)
    assert len(cfg.preprocessors) == 2
    assert cfg.preprocessors[0].name == "ixbrl_strip"
    assert cfg.preprocessors[0].phase == "pre"
    assert cfg.preprocessors[1].phase == "post"


def test_preprocessor_phase_rejects_unknown_value():
    with pytest.raises(ValidationError):
        PreprocessorSpec(name="x", phase="middle")  # type: ignore[arg-type]


def test_agentic_flash_top_level_extra_field_rejected():
    raw = {
        "extractor": "agentic_flash",
        "name": "agentic-flash",
        "version": "v1",
        "description": "x",
        "prompt_template": "x",
        "unknown_field": 42,
    }
    with pytest.raises(PipelineConfigError):
        load_pipeline_config(raw)


def test_zero_llm_extractors_reject_extras_after_adr042():
    """The previous ``extra="allow"`` on ``_ZeroLLMExtractorBase``
    masked typos and zombie fields in pipeline YAMLs. Flipped to
    ``extra="forbid"``: unknown keys now raise. New knobs require
    an explicit schema update + version bump.

    The previous test asserted the permissive contract; the new
    contract is the opposite — passing unknown fields like
    ``glirel_head`` and ``nli_rescore`` must now raise."""
    raw = {
        "extractor": "fan_out_balanced",
        "name": "fan-out-balanced",
        "version": "v1",
        "description": "x",
        "glirel_head": {"enabled": True, "threshold": 0.3},
        "nli_rescore": {"enabled": False},
    }
    with pytest.raises(PipelineConfigError) as exc_info:
        load_pipeline_config(raw)
    msg = str(exc_info.value)
    assert "glirel_head" in msg or "nli_rescore" in msg


def test_raw_non_mapping_input_rejected():
    with pytest.raises(PipelineConfigError):
        load_pipeline_config(["not", "a", "dict"])  # type: ignore[arg-type]


def test_config_is_frozen():
    cfg = load_pipeline_config({
        "extractor": "fan_out_balanced",
        "name": "fan-out-balanced",
        "version": "v1",
        "description": "x",
    })
    with pytest.raises(ValidationError):
        cfg.name = "mutated"  # type: ignore[misc]
