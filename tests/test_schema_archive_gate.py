"""The WS-D contract: a schema version must be DECLARED, and must NAME something.

Two independent conditions, and the whole point of this module is that they are
two. `assert_schema_compatible` answers "is this version one I was built
against?" — a string comparison. It cannot notice that the string denotes
nothing. That gap is not hypothetical: every bundle in the fleet's financial
and clinical lineages was stamped `bundle_schema_version: '3.1'` for four
months while no document anywhere said what "3.1" was, and the version gate was
green the entire time.

0.35.0: schema versions are immutable archived artifacts.
"""

from __future__ import annotations

import json
import pickle
from pathlib import Path

import pytest

from kgspin_interface.bundle import Bundle
from kgspin_interface.exceptions import (
    ProtocolMismatchError,
    UnknownSchemaVersionError,
)
from kgspin_interface.schema import (
    archived_schema_versions,
    assert_schema_version_archived,
    validate_pipeline_bundle,
)
from kgspin_interface.version import SCHEMA_V2

# --- condition 1: DECLARED ------------------------------------------------


def test_bundle_schema_version_is_required_explicit() -> None:
    """No default. A bundle that omits the field does not validate."""
    with pytest.raises(Exception) as exc_info:
        Bundle(domain="synthetic", version="v0")
    message = str(exc_info.value)
    assert "bundle_schema_version" in message
    assert "required" in message.lower()


def test_bundle_schema_version_has_no_model_default() -> None:
    """Pinned at the MODEL level, not just via a construction that happens to
    fail: a future edit that re-adds `default=...` would make the test above
    pass again while silently restoring the exact defect WS-D removed."""
    field = Bundle.model_fields["bundle_schema_version"]
    assert field.is_required(), (
        "Bundle.bundle_schema_version must have NO default. A defaulted "
        "contract version is a version nobody chose — that default is why "
        "'3.1' was stamped fleet-wide and defined nowhere."
    )


def test_declaring_the_version_explicitly_validates() -> None:
    bundle = Bundle(
        bundle_schema_version=SCHEMA_V2, domain="synthetic", version="v0"
    )
    assert bundle.bundle_schema_version == SCHEMA_V2


# --- condition 2: NAMES AN ARCHIVED ARTIFACT ------------------------------


@pytest.fixture()
def archive(tmp_path: Path) -> Path:
    d = tmp_path / "schemas"
    d.mkdir()
    (d / "v3.1.yaml").write_text("schema_version: '3.1'\n", encoding="utf-8")
    (d / f"v{SCHEMA_V2}.yaml").write_text(
        f"schema_version: '{SCHEMA_V2}'\n", encoding="utf-8"
    )
    return d


def test_archived_schema_versions_lists_what_exists(archive: Path) -> None:
    assert archived_schema_versions(archive) == tuple(sorted(("3.1", SCHEMA_V2)))


def test_archived_schema_versions_of_missing_dir_is_empty(tmp_path: Path) -> None:
    assert archived_schema_versions(tmp_path / "nope") == ()


def test_archived_version_passes(archive: Path) -> None:
    assert_schema_version_archived("3.1", archive)
    assert_schema_version_archived(SCHEMA_V2, archive)


def test_unarchived_version_is_refused(archive: Path) -> None:
    with pytest.raises(UnknownSchemaVersionError) as exc_info:
        assert_schema_version_archived("9.9", archive, artifact_path="/tmp/b.json")
    message = str(exc_info.value)
    assert "'9.9'" in message
    # The message must say what DOES exist. "9.9 is not a schema version" is
    # not actionable without "these are".
    assert "'3.1'" in message
    assert f"'{SCHEMA_V2}'" in message
    assert "/tmp/b.json" in message


def test_missing_version_is_refused(archive: Path) -> None:
    with pytest.raises(UnknownSchemaVersionError) as exc_info:
        assert_schema_version_archived(None, archive)
    assert "<missing>" in str(exc_info.value)


def test_archive_error_is_not_a_protocol_mismatch(archive: Path) -> None:
    """The two failures are different diagnoses and must not be catchable as
    one another: "you are the wrong consumer" and "this version never existed"
    lead an operator to opposite actions."""
    assert not issubclass(UnknownSchemaVersionError, ProtocolMismatchError)
    assert not issubclass(ProtocolMismatchError, UnknownSchemaVersionError)


def test_unknown_schema_version_error_survives_pickle(archive: Path) -> None:
    """Raised inside a ProcessPoolExecutor worker, a multi-arg exception
    without __reduce__ loses every structured field and kills the pool."""
    original = UnknownSchemaVersionError(
        declared="9.9",
        archive_dir=str(archive),
        available=("3.1", SCHEMA_V2),
        artifact_path="/tmp/b.json",
    )
    restored = pickle.loads(pickle.dumps(original))
    assert type(restored) is UnknownSchemaVersionError
    assert restored.declared == "9.9"
    assert restored.available == ("3.1", SCHEMA_V2)
    assert str(restored) == str(original)


# --- the two conditions composed at the load boundary ---------------------


def _write(path: Path, payload: dict) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_validate_pipeline_bundle_accepts_archived_version(
    tmp_path: Path, archive: Path
) -> None:
    b = _write(tmp_path / "bundle.json", {"bundle_schema_version": SCHEMA_V2})
    validate_pipeline_bundle(b, schema_archive_dir=archive)


def test_validate_pipeline_bundle_refuses_unarchived_version(
    tmp_path: Path, archive: Path
) -> None:
    """"3.1" passes the compatibility gate (transition window) AND the archive
    gate; "3.0" passes the compatibility gate and FAILS the archive gate. That
    asymmetry is the reason both checks exist."""
    b = _write(tmp_path / "bundle.json", {"bundle_schema_version": "3.0"})
    validate_pipeline_bundle(b)  # compatibility gate alone: accepted
    with pytest.raises(UnknownSchemaVersionError):
        validate_pipeline_bundle(b, schema_archive_dir=archive)


def test_validate_pipeline_bundle_without_archive_dir_is_unchanged(
    tmp_path: Path,
) -> None:
    """Consumers with no archive on hand keep the pre-WS-D behaviour rather
    than failing on a directory they do not have."""
    b = _write(tmp_path / "bundle.json", {"bundle_schema_version": "3.1"})
    validate_pipeline_bundle(b)
