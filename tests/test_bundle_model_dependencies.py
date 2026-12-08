"""Tests for the new ``Bundle.model_dependencies`` field and
``ModelDependency`` shape.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from kgspin_interface.bundle import Bundle, ModelDependency
from kgspin_interface.version import SCHEMA_V2


def _minimal_bundle_kwargs(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "bundle_schema_version": SCHEMA_V2,
        "domain": "financial",
        "version": "v0",
    }
    base.update(overrides)
    return base


def test_bundle_without_model_dependencies_validates() -> None:
    bundle = Bundle(**_minimal_bundle_kwargs())  # type: ignore[arg-type]
    assert bundle.model_dependencies == ()


def test_bundle_with_model_dependencies_round_trips() -> None:
    deps = (
        ModelDependency(task="entity-recognition", spec=">=v0.2"),
        ModelDependency(task="relation-extraction", spec="latest"),
    )
    bundle = Bundle(**_minimal_bundle_kwargs(model_dependencies=deps))  # type: ignore[arg-type]
    assert bundle.model_dependencies == deps
    rehydrated = Bundle(**bundle.model_dump())
    assert rehydrated.model_dependencies == deps


def test_model_dependency_default_spec_is_latest() -> None:
    dep = ModelDependency(task="entity-recognition")
    assert dep.spec == "latest"


def test_model_dependency_rejects_unknown_task() -> None:
    with pytest.raises(ValidationError):
        ModelDependency(task="not-a-task", spec="latest")  # type: ignore[arg-type]


def test_model_dependency_rejects_empty_spec() -> None:
    with pytest.raises(ValidationError):
        ModelDependency(task="entity-recognition", spec="")


def test_model_dependency_extra_fields_rejected() -> None:
    with pytest.raises(ValidationError):
        ModelDependency(
            task="entity-recognition",
            spec="latest",
            shadow="bad",  # type: ignore[call-arg]
        )


def test_package_root_export() -> None:
    from kgspin_interface import ModelDependency as PkgRoot
    assert PkgRoot is ModelDependency
