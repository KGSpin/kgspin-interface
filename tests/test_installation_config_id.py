"""installation_config_id helper test."""

from __future__ import annotations

from kgspin_interface.ids import installation_config_id


def test_returns_documented_format() -> None:
    rid = installation_config_id("abc123def456ghi")
    assert rid == "installation_config:abc123def456"


def test_takes_first_twelve_chars_only() -> None:
    full_hash = "0" * 64
    rid = installation_config_id(full_hash)
    assert rid == "installation_config:" + "0" * 12


def test_deterministic() -> None:
    h = "f" * 64
    assert installation_config_id(h) == installation_config_id(h)


def test_importable_from_package_root() -> None:
    import kgspin_interface

    assert kgspin_interface.installation_config_id is installation_config_id
