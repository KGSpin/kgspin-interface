"""InstallationConfig ``extra="forbid"`` test.

An installation YAML carrying an unknown key raises ``ValidationError``
(mirrors Bundle's ``extra="forbid"`` stance — keeps shadow-schema
leakage out of canonical hashes).
"""

from __future__ import annotations

from datetime import UTC

import pytest
from pydantic import ValidationError

from kgspin_interface.installation import (
    InstallationConfig,
    InstallationConfigVersion,
)


def test_installation_config_rejects_unknown_key() -> None:
    with pytest.raises(ValidationError) as exc_info:
        InstallationConfig(this_field_does_not_exist=42)
    assert "this_field_does_not_exist" in str(exc_info.value)


def test_installation_config_rejects_typo_key() -> None:
    """A misspelled-but-near-real field name still raises (no silent fallthrough)."""
    with pytest.raises(ValidationError):
        InstallationConfig(extration_max_workers=4)  # typo: missing 'c'


def test_installation_config_version_rejects_unknown_key() -> None:
    """The version envelope also enforces extra=forbid — admin's metadata
    dict round-trips through it strictly."""
    from datetime import datetime

    with pytest.raises(ValidationError):
        InstallationConfigVersion(
            installation_version_hash="a" * 64,
            commit_id="a" * 12,
            comment="initial",
            authored_by="ops",
            authored_at=datetime(2026, 4, 26, tzinfo=UTC),
            schema_version=1,
            unknown_envelope_key="x",
        )
