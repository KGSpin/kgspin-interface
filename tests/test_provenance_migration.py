"""Tests for kgspin_interface.provenance — the rename + shim.

Asserts:
- Old field names accepted on input.
- New field names canonical.
- DeprecationWarning fires on old-name access.
- Round-trip preserves both old and new names for the migration window.
- Conflict (both old and new in payload) is rejected.
- ``resolved_models`` round-trips with ``ResolvedModelRef`` records.
"""

from __future__ import annotations

import warnings

import pytest

from kgspin_interface.models import ResolvedModelRef
from kgspin_interface.provenance import ExtractionProvenance


def _new_only_kwargs() -> dict[str, str]:
    return {
        "core_code_hash": "core_c1",
        "interface_code_hash": "iface_i1",
        "bundle_yaml_hash": "bundle_b1",
        "pipeline_yaml_hash": "pipe_p1",
        "installation_yaml_hash": "inst_i1",
    }


def _old_only_kwargs() -> dict[str, str]:
    return {
        "pipeline_version_hash": "core_c1",
        "interface_code_hash": "iface_i1",
        "bundle_version_hash": "bundle_b1",
        "pipeline_yaml_hash": "pipe_p1",
        "installation_version_hash": "inst_i1",
    }


def test_new_field_names_construct_and_round_trip() -> None:
    p = ExtractionProvenance(**_new_only_kwargs())
    assert p.core_code_hash == "core_c1"
    assert p.interface_code_hash == "iface_i1"
    assert p.bundle_yaml_hash == "bundle_b1"
    assert p.pipeline_yaml_hash == "pipe_p1"
    assert p.installation_yaml_hash == "inst_i1"
    rehydrated = ExtractionProvenance.model_validate(p.model_dump())
    assert rehydrated == p


def test_old_field_names_accepted_on_input() -> None:
    p = ExtractionProvenance(**_old_only_kwargs())
    assert p.core_code_hash == "core_c1"
    assert p.bundle_yaml_hash == "bundle_b1"
    assert p.installation_yaml_hash == "inst_i1"


def test_serialization_emits_both_old_and_new() -> None:
    p = ExtractionProvenance(**_new_only_kwargs())
    dumped = p.model_dump()
    # New names present (canonical).
    assert dumped["core_code_hash"] == "core_c1"
    assert dumped["bundle_yaml_hash"] == "bundle_b1"
    assert dumped["installation_yaml_hash"] == "inst_i1"
    # Legacy names present too (migration window).
    assert dumped["pipeline_version_hash"] == "core_c1"
    assert dumped["bundle_version_hash"] == "bundle_b1"
    assert dumped["installation_version_hash"] == "inst_i1"


def test_old_name_attribute_access_emits_deprecation_warning() -> None:
    p = ExtractionProvenance(**_new_only_kwargs())
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        legacy_value = p.pipeline_version_hash
    assert legacy_value == "core_c1"
    assert any(issubclass(w.category, DeprecationWarning) for w in caught), (
        "expected a DeprecationWarning on legacy attribute access"
    )


def test_each_legacy_name_warns_and_forwards() -> None:
    p = ExtractionProvenance(**_new_only_kwargs())
    legacy_to_new = {
        "pipeline_version_hash": "core_code_hash",
        "bundle_version_hash": "bundle_yaml_hash",
        "installation_version_hash": "installation_yaml_hash",
    }
    for old, new in legacy_to_new.items():
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            assert getattr(p, old) == getattr(p, new)
        assert any(issubclass(w.category, DeprecationWarning) for w in caught), (
            f"expected DeprecationWarning when reading {old!r}"
        )


def test_new_name_access_does_not_warn() -> None:
    p = ExtractionProvenance(**_new_only_kwargs())
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        _ = p.core_code_hash
        _ = p.bundle_yaml_hash
        _ = p.installation_yaml_hash
    assert not any(issubclass(w.category, DeprecationWarning) for w in caught), (
        "canonical-name access should not emit DeprecationWarning"
    )


def test_disagreeing_old_and_new_in_same_payload_rejected() -> None:
    """Both names with *disagreeing* values is rejected — that's the
    bug the shim should not silently paper over."""
    payload = _new_only_kwargs()
    payload["pipeline_version_hash"] = "different_value"
    with pytest.raises(ValueError, match="disagreeing"):
        ExtractionProvenance(**payload)


def test_agreeing_old_and_new_in_same_payload_accepted() -> None:
    """Both names with *agreeing* values is accepted — required for
    ``model_validate(model_dump())`` round-trip during the migration
    window."""
    payload = _new_only_kwargs()
    payload["pipeline_version_hash"] = payload["core_code_hash"]
    p = ExtractionProvenance(**payload)
    assert p.core_code_hash == payload["core_code_hash"]


def test_resolved_models_round_trip() -> None:
    refs = (
        ResolvedModelRef(
            task="entity-recognition",
            uri="model://financial/entity-recognition/v0.2.1",
            weight_hash="sha256:abc",
            training_manifest_uri="manifest://morph/financial/v0.2.1",
        ),
    )
    p = ExtractionProvenance(
        **_new_only_kwargs(),
        resolved_models=refs,
    )
    assert p.resolved_models == refs
    rehydrated = ExtractionProvenance.model_validate(p.model_dump())
    assert rehydrated == p


def test_resolved_models_default_empty() -> None:
    p = ExtractionProvenance(**_new_only_kwargs())
    assert p.resolved_models == ()


def test_unknown_attribute_still_raises_attribute_error() -> None:
    p = ExtractionProvenance(**_new_only_kwargs())
    with pytest.raises(AttributeError):
        _ = p.totally_unknown_attribute


def test_old_name_serialization_does_not_warn() -> None:
    """``model_dump()`` should not warn — the warning is for *attribute*
    access, not serialization. The legacy-name aliases are emitted via
    a model_serializer and read the canonical value internally."""
    p = ExtractionProvenance(**_new_only_kwargs())
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        _ = p.model_dump()
    deprecation_warnings = [
        w for w in caught if issubclass(w.category, DeprecationWarning)
    ]
    assert not deprecation_warnings, (
        "model_dump() should not emit DeprecationWarning; got "
        f"{[str(w.message) for w in deprecation_warnings]}"
    )


def test_package_root_export() -> None:
    from kgspin_interface import ExtractionProvenance as PkgRoot
    assert PkgRoot is ExtractionProvenance
