"""InstallationConfig version-constant test.

Asserts ``INSTALLATION_CONFIG_SCHEMA_V1 == 1`` and that it is importable
from the package root, alongside the canonical alias
``INSTALLATION_CONFIG_SCHEMA``.
"""

from __future__ import annotations


def test_schema_v1_constant_value() -> None:
    from kgspin_interface.version import INSTALLATION_CONFIG_SCHEMA_V1

    assert INSTALLATION_CONFIG_SCHEMA_V1 == 1
    assert isinstance(INSTALLATION_CONFIG_SCHEMA_V1, int)


def test_canonical_alias_points_at_v1() -> None:
    from kgspin_interface.version import (
        INSTALLATION_CONFIG_SCHEMA,
        INSTALLATION_CONFIG_SCHEMA_V1,
    )

    assert INSTALLATION_CONFIG_SCHEMA == INSTALLATION_CONFIG_SCHEMA_V1


def test_schema_v1_importable_from_package_root() -> None:
    import kgspin_interface

    assert kgspin_interface.INSTALLATION_CONFIG_SCHEMA_V1 == 1
    assert kgspin_interface.INSTALLATION_CONFIG_SCHEMA == 1


def test_constants_in_dunder_all() -> None:
    import kgspin_interface

    assert "INSTALLATION_CONFIG_SCHEMA_V1" in kgspin_interface.__all__
    assert "INSTALLATION_CONFIG_SCHEMA" in kgspin_interface.__all__
