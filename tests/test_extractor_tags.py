"""Extractor-tag vocabulary
ownership.

Pins the three deliverables: (a) the enumerated, versioned vocabulary is
1:1 with the PipelineConfig union's discriminators; (b) the back-compat
alias map resolves retired tags (deprecation path included); (c) the
loader applies the map so legacy YAML keeps loading for the window.
"""

from __future__ import annotations

import typing

import pytest

from kgspin_interface.extractor_tags import (
    EXTRACTOR_TAG_ALIASES,
    EXTRACTOR_TAG_VOCABULARY_VERSION,
    ExtractorTag,
    resolve_extractor_tag,
)
from kgspin_interface.pipelines import (
    FanOutBalancedExtractorConfig,
    PipelineConfig,
    load_pipeline_config,
)


def _union_discriminator_literals() -> set[str]:
    """Extract every ``extractor`` Literal value from the
    PipelineConfig discriminated union."""
    union = typing.get_args(PipelineConfig)[0]
    values: set[str] = set()
    for cfg_cls in typing.get_args(union):
        annotation = cfg_cls.model_fields["extractor"].annotation
        values.update(typing.get_args(annotation))
    return values


# --- (a) enumerated, versioned, single source of truth ---------------------


def test_vocabulary_is_one_to_one_with_union_discriminators() -> None:
    """THE ownership tripwire: ExtractorTag and the union's Literal
    discriminators may never drift apart. Adding an extractor config
    without adding the tag (or vice versa) fails here."""
    assert {t.value for t in ExtractorTag} == _union_discriminator_literals()


def test_vocabulary_version_declared() -> None:
    assert isinstance(EXTRACTOR_TAG_VOCABULARY_VERSION, int)
    assert EXTRACTOR_TAG_VOCABULARY_VERSION >= 1


def test_tags_serialize_as_wire_strings() -> None:
    assert ExtractorTag.FAN_OUT_BALANCED == "fan_out_balanced"
    assert str(ExtractorTag.AGENTIC_FLASH) == "agentic_flash"


# --- (b) alias map + deprecation path ---------------------------------------


def test_alias_map_resolves_fan_out() -> None:
    """The breakage case: the retired ``fan_out`` tag
    resolves — to the cell with the SAME behavior (spaCy NER + greedy
    harvester == fan_out_balanced, per the naming-cleanup record in
    pipelines.py; the plan draft's ``fan_out_rapid`` is a different
    behavior and is recorded as a corrected deviation)."""
    with pytest.warns(DeprecationWarning, match="fan_out_balanced"):
        assert resolve_extractor_tag("fan_out") is ExtractorTag.FAN_OUT_BALANCED


@pytest.mark.parametrize("retired,canonical", [
    ("rapid_fan_out", ExtractorTag.FAN_OUT_RAPID),
    ("deep_fan_out", ExtractorTag.FAN_OUT_DEEP),
    ("rapid_discovery", ExtractorTag.DISCOVERY_RAPID),
])
def test_alias_map_resolves_phase_e_names(retired: str, canonical: ExtractorTag) -> None:
    with pytest.warns(DeprecationWarning):
        assert resolve_extractor_tag(retired) is canonical


def test_canonical_tags_resolve_silently() -> None:
    """Canonical tags resolve without any warning — the deprecation
    noise is only for retired names."""
    import warnings as _warnings

    with _warnings.catch_warnings():
        _warnings.simplefilter("error")
        for tag in ExtractorTag:
            assert resolve_extractor_tag(tag.value) is tag


def test_unknown_tag_fails_loud_listing_vocabulary() -> None:
    with pytest.raises(ValueError) as exc_info:
        resolve_extractor_tag("fan_out_trained")
    message = str(exc_info.value)
    assert "fan_out_trained" in message
    assert "fan_out_balanced" in message  # the vocabulary is listed
    assert "fan_out" in message  # the alias window is listed


def test_no_alias_shadows_a_canonical_tag() -> None:
    """A retired name may never collide with a canonical tag — the
    documented `discovery_rapid` reuse hazard can't be re-introduced."""
    assert not set(EXTRACTOR_TAG_ALIASES) & {t.value for t in ExtractorTag}
    # And every alias target is canonical.
    assert all(isinstance(v, ExtractorTag) for v in EXTRACTOR_TAG_ALIASES.values())


def test_alias_map_is_read_only() -> None:
    with pytest.raises(TypeError):
        EXTRACTOR_TAG_ALIASES["new_tag"] = ExtractorTag.AGENTIC_FLASH  # type: ignore[index]


# --- (c) loader applies the map ----------------------------------------------


def test_load_pipeline_config_accepts_retired_fan_out() -> None:
    """Legacy pipeline YAML authored with `extractor: fan_out` loads
    for the deprecation window — as the same-behavior balanced cell,
    with a DeprecationWarning."""
    raw = {
        "extractor": "fan_out",
        "name": "legacy-fan-out",
        "version": "v1",
        "description": "pre-rename YAML",
    }
    with pytest.warns(DeprecationWarning):
        cfg = load_pipeline_config(raw)
    assert isinstance(cfg, FanOutBalancedExtractorConfig)
    assert cfg.extractor == "fan_out_balanced"
    # The caller's mapping is not mutated.
    assert raw["extractor"] == "fan_out"
