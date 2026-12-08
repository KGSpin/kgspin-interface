"""``semantic_anchors`` on the Bundle model (v5 wave).

The leaf was renamed from ``deterministic_anchors`` in kgspin-core and read
there, but never modelled here. Because the type/subtype models set
``extra="forbid"``, a bundle authoring it was REJECTED rather than ignored — so
the rename could not close until the contract could describe the field.

Modelled at BOTH levels: kgspin-core's collector recurses into subtypes, so a
type-only model would be a half-migration: the subtype level left unmodelled.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from kgspin_interface.bundle import (
    EntitySubtype,
    EntityType,
    SemanticAnchor,
    SemanticAnchors,
)


def test_modelled_at_both_levels():
    """A type-only model would be a half-migration."""
    assert "semantic_anchors" in EntityType.model_fields
    assert "semantic_anchors" in EntitySubtype.model_fields


def test_defaults_to_absent_so_existing_bundles_are_unaffected():
    assert EntityType(name="ORG").semantic_anchors is None
    assert EntitySubtype(name="COMPANY").semantic_anchors is None


def test_strip_defaults_true_matching_the_consumer():
    """kgspin-core reads ``entry.get('strip', True)``; a default of False here
    would silently change behaviour for every anchor that omits the key."""
    assert SemanticAnchor(pattern="Inc.").strip is True


def test_round_trips_in_the_shape_the_consumer_reads():
    got = SemanticAnchors(
        prefix=[SemanticAnchor(pattern="Dr.")],
        suffix=[SemanticAnchor(pattern="LLC", strip=False)],
    ).model_dump()
    assert got == {
        "prefix": ({"pattern": "Dr.", "strip": True},),
        "suffix": ({"pattern": "LLC", "strip": False},),
    }


def test_a_type_carrying_anchors_validates():
    t = EntityType(name="ORG", subtypes=[EntitySubtype(
        name="COMPANY",
        semantic_anchors=SemanticAnchors(suffix=[SemanticAnchor(pattern="Inc.")]),
    )])
    assert t.subtypes[0].semantic_anchors.suffix[0].pattern == "Inc."


def test_the_pre_rename_name_is_refused_not_ignored():
    """``extra="forbid"`` is what makes the clean break loud rather than silent:
    a bundle still on ``deterministic_anchors`` is told, not quietly given zero
    anchors."""
    with pytest.raises(ValidationError):
        EntityType(name="ORG", deterministic_anchors={"suffix": []})


def test_unknown_keys_inside_an_anchor_are_refused():
    with pytest.raises(ValidationError):
        SemanticAnchor(pattern="Inc.", strp=True)
