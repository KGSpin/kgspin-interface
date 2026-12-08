"""Tests for the anchor-head schema additions.

Adds:

  - ``EntitySubtype.enabled: Optional[bool] = None`` — per-entry
    toggle for entity-anchor entries.
  - ``AnchorKeywords.enabled: Optional[bool] = None`` — per-entry
    toggle for relationship-anchor entries.
  - ``Bundle.entity_anchor_head_enabled: bool = False`` — pipeline-
    level master switch.
  - ``Bundle.relationship_anchor_head_enabled: bool = False`` —
    pipeline-level master switch.
  - Two model_validator warnings (redundant disable, dead anchor
    entries).

The additions are purely contract-level. kgspin-core consumes the new
flags; kgspin-blueprint audits and migrates the on-disk bundles. The
interface tests here pin the contract surface only — no runtime semantics.

"""

from __future__ import annotations

import json as _json
import warnings

import pytest
from pydantic import ValidationError

from kgspin_interface.bundle import (
    AnchorKeywords,
    Bundle,
    EntitySubtype,
    EntityType,
    RelationshipPattern,
)
from kgspin_interface.version import SCHEMA_V2

# ----------------------------------------------------------------------
# Per-entry `enabled` on EntitySubtype
# ----------------------------------------------------------------------


def test_entity_subtype_enabled_default_is_none() -> None:
    """Legacy-fallback default — bundles authored before Stage 2 have
    no `enabled` key. The schema preserves that by defaulting to
    ``None``; kgspin-core treats ``None`` as ``True`` for back-compat."""
    subtype = EntitySubtype(name="LARGE_CAP")
    assert subtype.enabled is None


def test_entity_subtype_enabled_accepts_true_and_false() -> None:
    """Author can explicitly enable or disable an entry."""
    assert EntitySubtype(name="X", enabled=True).enabled is True
    assert EntitySubtype(name="X", enabled=False).enabled is False


def test_entity_subtype_enabled_rejects_non_bool() -> None:
    """``Optional[bool]`` rejects non-bool-coercible values (Pydantic's
    bool coercion accepts ``"true"``/``"yes"``/0/1, so the test uses a
    value outside that set)."""
    with pytest.raises(ValidationError):
        EntitySubtype(name="X", enabled=[True])  # type: ignore[arg-type]


def test_entity_subtype_enabled_round_trip() -> None:
    """The new field survives ``model_dump`` → ``model_validate``."""
    subtype = EntitySubtype(name="X", keywords=("foo",), enabled=False)
    dumped = subtype.model_dump()
    assert dumped["enabled"] is False
    reconstructed = EntitySubtype.model_validate(dumped)
    assert reconstructed.enabled is False


# ----------------------------------------------------------------------
# Per-entry `enabled` on AnchorKeywords
# ----------------------------------------------------------------------


def test_anchor_keywords_enabled_default_is_none() -> None:
    anchor = AnchorKeywords()
    assert anchor.enabled is None


def test_anchor_keywords_enabled_accepts_true_and_false() -> None:
    assert AnchorKeywords(enabled=True).enabled is True
    assert AnchorKeywords(enabled=False).enabled is False


def test_anchor_keywords_enabled_rejects_non_bool() -> None:
    with pytest.raises(ValidationError):
        AnchorKeywords(enabled=1.5)  # type: ignore[arg-type]


def test_anchor_keywords_enabled_round_trip() -> None:
    anchor = AnchorKeywords(
        keywords=("acquired",),
        signal_strength=0.7,
        enabled=False,
    )
    dumped = anchor.model_dump()
    assert dumped["enabled"] is False
    assert dumped["signal_strength"] == 0.7
    reconstructed = AnchorKeywords.model_validate(dumped)
    assert reconstructed.enabled is False
    assert reconstructed.signal_strength == 0.7


# ----------------------------------------------------------------------
# Bundle-level head toggles
# ----------------------------------------------------------------------


def test_bundle_entity_anchor_head_enabled_default_false() -> None:
    """Pipeline-level toggles default ``False``."""
    bundle = Bundle(bundle_schema_version=SCHEMA_V2, domain="synthetic", version="v0")
    assert bundle.entity_anchor_head_enabled is False


def test_bundle_relationship_anchor_head_enabled_default_false() -> None:
    bundle = Bundle(bundle_schema_version=SCHEMA_V2, domain="synthetic", version="v0")
    assert bundle.relationship_anchor_head_enabled is False


def test_bundle_head_toggles_accept_true() -> None:
    bundle = Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain="synthetic",
        version="v0",
        entity_anchor_head_enabled=True,
        relationship_anchor_head_enabled=True,
    )
    assert bundle.entity_anchor_head_enabled is True
    assert bundle.relationship_anchor_head_enabled is True


def test_bundle_head_toggles_reject_non_bool() -> None:
    with pytest.raises(ValidationError):
        Bundle(
            bundle_schema_version=SCHEMA_V2,
            domain="synthetic",
            version="v0",
            entity_anchor_head_enabled=[True],  # type: ignore[arg-type]
        )


def test_bundle_head_toggles_round_trip() -> None:
    """Field is reachable on ``Bundle.model_fields`` and survives a
    ``model_dump_json`` → ``model_validate`` cycle. Pins the
    bundle.json serialization contract."""
    bundle = Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain="synthetic",
        version="v0",
        entity_anchor_head_enabled=True,
        relationship_anchor_head_enabled=True,
    )

    dumped = bundle.model_dump()
    assert dumped["entity_anchor_head_enabled"] is True
    assert dumped["relationship_anchor_head_enabled"] is True

    reconstructed = Bundle.model_validate(dumped)
    assert reconstructed.entity_anchor_head_enabled is True
    assert reconstructed.relationship_anchor_head_enabled is True

    json_dict = _json.loads(bundle.model_dump_json())
    reconstructed_from_json = Bundle.model_validate(json_dict)
    assert reconstructed_from_json.entity_anchor_head_enabled is True
    assert reconstructed_from_json.relationship_anchor_head_enabled is True


def test_bundle_anchor_head_fields_in_model_fields() -> None:
    """CI trip-wire — the new fields are part of ``Bundle.model_fields``
    so renames are caught downstream."""
    assert "entity_anchor_head_enabled" in Bundle.model_fields
    assert "relationship_anchor_head_enabled" in Bundle.model_fields


# ----------------------------------------------------------------------
# Back-compat — un-migrated bundles
# ----------------------------------------------------------------------


def test_legacy_bundle_without_new_fields_validates() -> None:
    """A bundle.json authored before Stage 2 (no new fields) still
    parses cleanly. The legacy fallback (``enabled=None``, head toggles
    defaulted ``False``) preserves the additive-change invariant."""
    legacy_payload = {
        # bundle_schema_version is REQUIRED-EXPLICIT as of WS-D; a bundle
        # predating Stage 2 still has to declare one, and that is the point.
        "bundle_schema_version": SCHEMA_V2,
        "domain": "synthetic",
        "version": "v0",
        "types": (),
        "relationship_patterns": (),
    }
    bundle = Bundle.model_validate(legacy_payload)
    assert bundle.entity_anchor_head_enabled is False
    assert bundle.relationship_anchor_head_enabled is False


# ----------------------------------------------------------------------
# Validator: redundant disable warning
# ----------------------------------------------------------------------


def test_redundant_disable_emits_warning() -> None:
    """``enabled=False`` + ``signal_strength=0.0`` on a RelationshipPattern's
    anchor_keywords is redundant — warn but accept."""
    pattern = RelationshipPattern(
        name="holds_position_at",
        anchor_keywords=AnchorKeywords(
            keywords=("holds",),
            signal_strength=0.0,
            enabled=False,
        ),
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        Bundle(
            bundle_schema_version=SCHEMA_V2,
            domain="synthetic",
            version="v0",
            relationship_patterns=(pattern,),
            relationship_anchor_head_enabled=True,
        )
    redundant = [
        w for w in caught
        if issubclass(w.category, UserWarning)
        and "redundant signals" in str(w.message)
    ]
    assert len(redundant) == 1


def test_redundant_disable_silent_when_only_enabled_false() -> None:
    """No warning when only ``enabled=False`` (the recommended posture
    per Tenet 4)."""
    pattern = RelationshipPattern(
        name="holds_position_at",
        anchor_keywords=AnchorKeywords(
            keywords=("holds",),
            signal_strength=0.3,
            enabled=False,
        ),
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        Bundle(
            bundle_schema_version=SCHEMA_V2,
            domain="synthetic",
            version="v0",
            relationship_patterns=(pattern,),
            relationship_anchor_head_enabled=True,
        )
    redundant = [
        w for w in caught
        if issubclass(w.category, UserWarning)
        and "redundant signals" in str(w.message)
    ]
    assert redundant == []


# ----------------------------------------------------------------------
# Validator: dead-code warnings
# ----------------------------------------------------------------------


def test_dead_entity_anchors_warning_when_head_off() -> None:
    """Bundle ships entity-anchor entries but the head is off —
    entries are dead code at runtime. Warn."""
    entity_type = EntityType(
        name="COMPANY",
        subtypes=(EntitySubtype(name="LARGE_CAP", keywords=("inc",)),),
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        Bundle(
            bundle_schema_version=SCHEMA_V2,
            domain="synthetic",
            version="v0",
            types=(entity_type,),
            entity_anchor_head_enabled=False,
        )
    dead = [
        w for w in caught
        if issubclass(w.category, UserWarning)
        and "entity-anchor entries" in str(w.message)
    ]
    assert len(dead) == 1


def test_dead_entity_anchors_silent_when_head_on() -> None:
    entity_type = EntityType(
        name="COMPANY",
        subtypes=(EntitySubtype(name="LARGE_CAP", keywords=("inc",)),),
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        Bundle(
            bundle_schema_version=SCHEMA_V2,
            domain="synthetic",
            version="v0",
            types=(entity_type,),
            entity_anchor_head_enabled=True,
        )
    dead = [
        w for w in caught
        if issubclass(w.category, UserWarning)
        and "entity-anchor entries" in str(w.message)
    ]
    assert dead == []


def test_dead_relationship_anchors_warning_when_head_off() -> None:
    pattern = RelationshipPattern(
        name="holds_position_at",
        anchor_keywords=AnchorKeywords(keywords=("holds",), signal_strength=0.3),
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        Bundle(
            bundle_schema_version=SCHEMA_V2,
            domain="synthetic",
            version="v0",
            relationship_patterns=(pattern,),
            relationship_anchor_head_enabled=False,
        )
    dead = [
        w for w in caught
        if issubclass(w.category, UserWarning)
        and "relationship-anchor entries" in str(w.message)
    ]
    assert len(dead) == 1


def test_dead_relationship_anchors_silent_when_head_on() -> None:
    pattern = RelationshipPattern(
        name="holds_position_at",
        anchor_keywords=AnchorKeywords(keywords=("holds",), signal_strength=0.3),
    )
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        Bundle(
            bundle_schema_version=SCHEMA_V2,
            domain="synthetic",
            version="v0",
            relationship_patterns=(pattern,),
            relationship_anchor_head_enabled=True,
        )
    dead = [
        w for w in caught
        if issubclass(w.category, UserWarning)
        and "relationship-anchor entries" in str(w.message)
    ]
    assert dead == []


def test_dead_warnings_silent_when_no_anchor_entries() -> None:
    """Empty bundle with both heads off — no warnings (the head being
    off matches absence of entries; nothing redundant)."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        Bundle(bundle_schema_version=SCHEMA_V2, domain="synthetic", version="v0")
    dead = [
        w for w in caught
        if issubclass(w.category, UserWarning)
        and (
            "entity-anchor entries" in str(w.message)
            or "relationship-anchor entries" in str(w.message)
        )
    ]
    assert dead == []


# ----------------------------------------------------------------------
# Extra=forbid trip-wire
# ----------------------------------------------------------------------


def test_unknown_field_still_rejected() -> None:
    """Fail-fast invariant — adding ``enabled`` did not loosen
    ``extra=forbid``. Unknown fields still raise."""
    with pytest.raises(ValidationError):
        EntitySubtype(name="X", bogus_field=True)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        AnchorKeywords(bogus_field=True)  # type: ignore[call-arg]
