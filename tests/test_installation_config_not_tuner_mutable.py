"""InstallationConfig 'not tuner-mutable' test.

Asserts that no field on ``InstallationConfig`` carries metadata
(constraint metadata or ``json_schema_extra`` keys) that any future
tuner CI gate could mistakenly interpret as tuner-mutable.

Reinforces at the test layer that installation fields are not tuner-mutable: even if
a future field author accidentally tags an InstallationConfig field
with tuner-mutable metadata, this test fails before merge.

The blocklist below mirrors the metadata keys a tuner CI gate
inspects — see the cross-repo memo for the canonical list.
"""

from __future__ import annotations

from kgspin_interface.installation import InstallationConfig

# Keys a tuner read-only-categories CI gate inspects. If any of
# these appear in an InstallationConfig field's `json_schema_extra` (or
# equivalent metadata channel), the tuner gate would incorrectly classify
# the field as tuner-mutable. INSTALLATION fields must never carry these.
_TUNER_METADATA_BLOCKLIST: frozenset[str] = frozenset(
    {
        "tuner_mutable",
        "role",  # e.g., role="bundle" or role="tuner-mutable"
        "tuner_role",
        "category",  # e.g., category="BUNDLE"
        "mutation_type",
    }
)


def test_no_field_carries_tuner_mutable_metadata_keys() -> None:
    """For every field on InstallationConfig, assert that
    ``info.json_schema_extra`` (if present) carries no key in the
    tuner-CI blocklist."""
    offenders: list[tuple[str, str]] = []
    for name, info in InstallationConfig.model_fields.items():
        extra = info.json_schema_extra
        if not extra or not isinstance(extra, dict):
            continue
        for key in extra:
            if key in _TUNER_METADATA_BLOCKLIST:
                offenders.append((name, key))
    assert not offenders, (
        f"InstallationConfig fields carry tuner-CI-recognized metadata "
        f"keys; INSTALLATION fields "
        f"are read-only from the tuner. Offenders: {offenders}"
    )


def test_no_field_metadata_object_smuggles_tuner_attribute() -> None:
    """Pydantic v2 stores constraints (Ge, Le, ...) in ``info.metadata``
    as objects; assert none of those objects carry an attribute name
    that overlaps the tuner blocklist (defense-in-depth against a
    custom ``Annotated`` wrapper landing here later)."""
    offenders: list[tuple[str, str]] = []
    for name, info in InstallationConfig.model_fields.items():
        for meta in info.metadata:
            for key in _TUNER_METADATA_BLOCKLIST:
                if hasattr(meta, key):
                    offenders.append((name, f"{type(meta).__name__}.{key}"))
    assert not offenders, (
        f"InstallationConfig field metadata objects expose tuner-CI "
        f"attribute names; offenders: {offenders}"
    )
