"""Tests for the new ``InstallationConfig.model_pins`` field and the
``ModelPin`` shape.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from kgspin_interface.installation import InstallationConfig, ModelPin


def test_installation_without_model_pins_validates() -> None:
    cfg = InstallationConfig()
    assert cfg.model_pins == ()


def test_installation_with_model_pins_round_trips() -> None:
    pins = (
        ModelPin(task="entity-recognition", domain="financial", version="v0.2.1"),
        ModelPin(task="relation-extraction", domain="clinical", version="v0.1.0"),
    )
    cfg = InstallationConfig(model_pins=pins)
    assert cfg.model_pins == pins
    rehydrated = InstallationConfig(**cfg.model_dump())
    assert rehydrated.model_pins == pins


def test_model_pin_rejects_unknown_task() -> None:
    with pytest.raises(ValidationError):
        ModelPin(task="not-a-task", domain="financial", version="v0.1.0")  # type: ignore[arg-type]


def test_model_pin_rejects_empty_domain() -> None:
    with pytest.raises(ValidationError):
        ModelPin(task="entity-recognition", domain="", version="v0.1.0")


def test_model_pin_rejects_empty_version() -> None:
    with pytest.raises(ValidationError):
        ModelPin(task="entity-recognition", domain="financial", version="")


def test_model_pin_extra_fields_rejected() -> None:
    with pytest.raises(ValidationError):
        ModelPin(
            task="entity-recognition",
            domain="financial",
            version="v0.1.0",
            shadow="bad",  # type: ignore[call-arg]
        )


def test_existing_installation_yamls_unchanged() -> None:
    """The default-construction wire shape MUST include ``model_pins``
    as an empty list — but every existing field default is preserved.
    Existing installation YAMLs without a ``model_pins`` block validate
    unchanged."""
    cfg = InstallationConfig()
    dumped = cfg.model_dump(mode="json")
    assert dumped["model_pins"] == []
    # All previous fields still default-present.
    assert dumped["nli_max_candidates_per_sentence"] == 64
    assert dumped["chunking_method"] == "macro_chunk"
    assert dumped["heuristic_distance_max_chars"] == 1500


def test_package_root_export() -> None:
    from kgspin_interface import ModelPin as PkgRoot
    assert PkgRoot is ModelPin
