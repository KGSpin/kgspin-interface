"""Cross-repo schema evolution guard.

Assert that every Pydantic ``BaseModel``
in ``kgspin_interface`` cross-repo schema modules uses
``extra="forbid"``. The previous ``extra="allow"`` / ``extra="ignore"``
postures masked typos and let zombie fields persist across the fleet.

This CI assertion is imported and run from consumer repos to catch
regressions in the cross-repo schema contract.
"""

from __future__ import annotations

import importlib
import inspect
from collections.abc import Iterable

import pytest
from pydantic import BaseModel

_CROSS_REPO_SCHEMA_MODULES = (
    "kgspin_interface.pipelines",
    "kgspin_interface.bundle",
    "kgspin_interface.installation",
    "kgspin_interface.models",
)


def _iter_pydantic_models(module_name: str) -> Iterable[type[BaseModel]]:
    """Walk a module and yield every ``BaseModel`` subclass it defines."""
    try:
        mod = importlib.import_module(module_name)
    except ImportError:
        return
    for _name, obj in inspect.getmembers(mod):
        if (
            isinstance(obj, type)
            and issubclass(obj, BaseModel)
            and obj is not BaseModel
            and obj.__module__ == module_name
        ):
            yield obj


def assert_every_cross_repo_schema_forbids_extras() -> None:
    """Public entry-point usable by consumer repos via:
    ``from kgspin_interface.tests.test_adr042_cross_repo_extra_forbid \\
        import assert_every_cross_repo_schema_forbids_extras``
    """
    violators: list[tuple[str, str, str]] = []
    for module_name in _CROSS_REPO_SCHEMA_MODULES:
        for cls in _iter_pydantic_models(module_name):
            extra = cls.model_config.get("extra", "ignore") if isinstance(
                cls.model_config, dict
            ) else getattr(cls.model_config, "extra", "ignore")
            if extra != "forbid":
                violators.append((module_name, cls.__name__, str(extra)))
    if violators:
        rows = "\n".join(
            f"  - {mod}.{cls}: extra={posture!r}"
            for mod, cls, posture in violators
        )
        raise AssertionError(
            "extra='forbid' violation: every Pydantic BaseModel in "
            "kgspin_interface cross-repo schema modules MUST use "
            "extra='forbid'. Violators:\n" + rows
        )


def test_every_cross_repo_schema_forbids_extras() -> None:
    """Run as a normal pytest from kgspin-interface."""
    try:
        assert_every_cross_repo_schema_forbids_extras()
    except AssertionError as exc:
        pytest.fail(str(exc))
