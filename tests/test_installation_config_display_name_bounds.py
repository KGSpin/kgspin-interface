"""InstallationConfigVersion.display_name boundary test.

Asserts:
- ``display_name=""`` is permitted (default).
- ``display_name="x" * 80`` is permitted (boundary).
- ``display_name="x" * 81`` raises ``ValidationError`` (above bound).

Mirrors the boundary-value pattern in
``test_installation_config_boundary_values.py``.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from kgspin_interface.installation import InstallationConfigVersion


def _make(display_name: str) -> InstallationConfigVersion:
    return InstallationConfigVersion(
        installation_version_hash="a" * 64,
        commit_id="a" * 12,
        comment="initial",
        display_name=display_name,
        authored_by="ops",
        authored_at=datetime(2026, 4, 26, tzinfo=UTC),
        schema_version=1,
    )


def test_default_empty_string_accepted() -> None:
    env = InstallationConfigVersion(
        installation_version_hash="a" * 64,
        commit_id="a" * 12,
        comment="initial",
        authored_by="ops",
        authored_at=datetime(2026, 4, 26, tzinfo=UTC),
        schema_version=1,
    )
    assert env.display_name == ""


def test_explicit_empty_string_accepted() -> None:
    env = _make("")
    assert env.display_name == ""


def test_eighty_char_value_accepted() -> None:
    env = _make("x" * 80)
    assert env.display_name == "x" * 80


def test_eighty_one_char_value_rejected() -> None:
    with pytest.raises(ValidationError) as exc_info:
        _make("x" * 81)
    assert "display_name" in str(exc_info.value)


def test_typical_value_accepted() -> None:
    label = "Production GPU cluster — 24GB profile — 2026-Q2"
    env = _make(label)
    assert env.display_name == label
