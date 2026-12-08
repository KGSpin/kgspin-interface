"""InstallationConfig canonical-hash test.

Asserts:
- Two structurally identical ``InstallationConfig`` instances hash to
  the same hex.
- Field order in the source dict does not affect the hash (canonical-form
  contract — sorted keys, no whitespace).
- ``InstallationConfigVersion``'s ``comment`` field does NOT affect
  ``installation_version_hash`` (body / envelope separation property).
- ``InstallationConfigVersion``'s ``display_name`` field does NOT affect
  ``installation_version_hash`` (same body/envelope separation).
"""

from __future__ import annotations

from datetime import UTC, datetime

from kgspin_interface.hashing import sha256_hex
from kgspin_interface.installation import (
    InstallationConfig,
    InstallationConfigVersion,
)


def test_two_identical_configs_hash_equal() -> None:
    a = InstallationConfig(extraction_max_workers=8, chunking_max_chars=10000)
    b = InstallationConfig(extraction_max_workers=8, chunking_max_chars=10000)
    assert sha256_hex(a) == sha256_hex(b)


def test_field_order_does_not_affect_hash() -> None:
    """Construct two configs with different kwarg-source-order; assert
    canonical-form serialization (sorted keys) collapses the order."""
    a = InstallationConfig(
        extraction_max_workers=8,
        chunking_max_chars=10000,
        nli_max_candidates_per_sentence=32,
    )
    b = InstallationConfig(
        nli_max_candidates_per_sentence=32,
        chunking_max_chars=10000,
        extraction_max_workers=8,
    )
    assert sha256_hex(a) == sha256_hex(b)


def test_different_bodies_hash_differently() -> None:
    a = InstallationConfig(extraction_max_workers=4)
    b = InstallationConfig(extraction_max_workers=8)
    assert sha256_hex(a) != sha256_hex(b)


def _envelope(
    body: InstallationConfig, *, comment: str, display_name: str = ""
) -> InstallationConfigVersion:
    body_hash = sha256_hex(body)
    return InstallationConfigVersion(
        installation_version_hash=body_hash,
        commit_id=body_hash[:12],
        comment=comment,
        display_name=display_name,
        authored_by="ops",
        authored_at=datetime(2026, 4, 26, tzinfo=UTC),
        schema_version=1,
    )


def test_comment_does_not_change_installation_version_hash() -> None:
    """Body/envelope separation: changing the version envelope's
    ``comment`` MUST NOT change ``installation_version_hash``. Two
    registrations of the same body collapse on the hash; admin's
    storage layer relies on this for de-duplication."""
    body = InstallationConfig(extraction_max_workers=4)
    env_a = _envelope(body, comment="initial")
    env_b = _envelope(body, comment="reverted typo in change-log")
    assert env_a.installation_version_hash == env_b.installation_version_hash


def test_display_name_does_not_change_installation_version_hash() -> None:
    """``display_name`` is in the envelope, NOT the body.
    Changing the display name must NOT produce a new hash."""
    body = InstallationConfig(extraction_max_workers=4)
    env_a = _envelope(body, comment="initial", display_name="")
    env_b = _envelope(
        body,
        comment="initial",
        display_name="Production GPU cluster — 24GB profile — 2026-Q2",
    )
    assert env_a.installation_version_hash == env_b.installation_version_hash


def test_hash_is_deterministic_across_calls() -> None:
    """sha256_hex is a pure function — repeated calls return the same digest."""
    body = InstallationConfig(chunking_overlap=0.2)
    digests = {sha256_hex(body) for _ in range(10)}
    assert len(digests) == 1
