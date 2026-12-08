"""INSTALLATION_CONFIG ResourceKind + dispatch test.

Asserts:
- ``ResourceKind.INSTALLATION_CONFIG.value == "installation_config"``.
- ``_KIND_TO_METADATA[ResourceKind.INSTALLATION_CONFIG] is InstallationConfigMetadata``.
- ``typed_metadata(<installation_config Resource>)`` returns an
  ``InstallationConfigMetadata`` instance.
"""

from __future__ import annotations

from datetime import UTC, datetime

from kgspin_interface.resources import (
    _KIND_TO_METADATA,
    FilePointer,
    InstallationConfigMetadata,
    Provenance,
    Resource,
    ResourceKind,
    ResourceStatus,
    typed_metadata,
)


def test_enum_value_matches_documented_string() -> None:
    assert ResourceKind.INSTALLATION_CONFIG.value == "installation_config"


def test_dispatch_table_maps_to_metadata_class() -> None:
    assert (
        _KIND_TO_METADATA[ResourceKind.INSTALLATION_CONFIG]
        is InstallationConfigMetadata
    )


def _make_resource() -> Resource:
    body_hash = "a" * 64
    metadata = {
        "installation_version_hash": body_hash,
        "commit_id": body_hash[:12],
        "comment": "initial",
        "display_name": "",
        "parent_version_hash": None,
        "authored_by": "ops",
        "authored_at": datetime(2026, 4, 26, tzinfo=UTC).isoformat(),
        "schema_version": 1,
    }
    return Resource(
        id=f"installation_config:{body_hash[:12]}",
        kind=ResourceKind.INSTALLATION_CONFIG,
        pointer=FilePointer(value="/var/kgspin/installation/v1.json"),
        metadata=metadata,
        provenance=Provenance(
            registered_at=datetime(2026, 4, 26, tzinfo=UTC),
            registered_by="ops",
        ),
        status=ResourceStatus.ACTIVE,
    )


def test_typed_metadata_returns_instance() -> None:
    resource = _make_resource()
    typed = typed_metadata(resource)
    assert isinstance(typed, InstallationConfigMetadata)
    assert typed.commit_id == "a" * 12
    assert typed.schema_version == 1


def test_typed_metadata_rejects_invalid_payload() -> None:
    """Comment is required-non-empty; an empty comment must fail validation."""
    from kgspin_interface.resources import ResourceMetadataValidationError

    resource = _make_resource()
    bad_metadata = dict(resource.metadata)
    bad_metadata["comment"] = ""
    bad_resource = Resource(
        id=resource.id,
        kind=resource.kind,
        pointer=resource.pointer,
        metadata=bad_metadata,
        provenance=resource.provenance,
        status=resource.status,
    )
    try:
        typed_metadata(bad_resource)
    except ResourceMetadataValidationError:
        return
    raise AssertionError("expected ResourceMetadataValidationError")


def test_safe_for_export_fields_enumerates_envelope() -> None:
    safe = InstallationConfigMetadata.safe_for_export_fields()
    expected = {
        "installation_version_hash",
        "commit_id",
        "comment",
        "display_name",
        "parent_version_hash",
        "authored_by",
        "authored_at",
        "schema_version",
    }
    assert set(safe) == expected
