"""InstallationConfigError test."""

from __future__ import annotations

from kgspin_interface.exceptions import (
    InstallationConfigError,
    KGSpinInterfaceError,
)


def test_subclass_of_kgspin_interface_error() -> None:
    assert issubclass(InstallationConfigError, KGSpinInterfaceError)


def test_subclass_of_exception() -> None:
    assert issubclass(InstallationConfigError, Exception)


def test_can_be_raised_and_caught_via_root() -> None:
    try:
        raise InstallationConfigError("test message")
    except KGSpinInterfaceError as exc:
        assert str(exc) == "test message"
    else:
        raise AssertionError("expected KGSpinInterfaceError catch")


def test_importable_from_package_root() -> None:
    import kgspin_interface

    assert kgspin_interface.InstallationConfigError is InstallationConfigError
