"""``dep_anchor`` on RelationshipPattern.

Covers three properties:
1. Model + validation — field present, allowed values accepted, malformed
   values rejected with a clear message.
2. Round-trip — a bundle carrying ``dep_anchor`` survives
   load → serialize → load with no loss; bundles WITHOUT ``dep_anchor``
   round-trip byte-identically (additive / default-OFF).
3. Uniqueness deferred to core compile — this layer validates entry SHAPE
   only and does NOT reject duplicate ``dep_anchor`` across relations
   (no split SSOT).
"""
import pytest
from pydantic import ValidationError

from kgspin_interface.bundle import Bundle, EntityType, RelationshipPattern
from kgspin_interface.hashing import canonical_bytes, sha256_hex
from kgspin_interface.version import SCHEMA_V2

# --------------------------------------------------------------------------
# 1. Model + validation
# --------------------------------------------------------------------------

def test_dep_anchor_defaults_empty() -> None:
    """Absent ``dep_anchor`` defaults to an empty tuple (default-OFF)."""
    rp = RelationshipPattern(name="owns")
    assert rp.dep_anchor == ()


@pytest.mark.parametrize(
    "value",
    [
        ("poss",),
        ("compound",),
        ("prep:on",),
        ("prep:of",),
        ("poss", "compound"),
        ("prep:in", "prep:on", "poss"),
        ("prep:on_behalf_of",),  # multi-char token, underscores allowed
    ],
)
def test_dep_anchor_accepts_valid_values(value: tuple[str, ...]) -> None:
    """All contract-allowed entries validate and round-trip on the model."""
    rp = RelationshipPattern(
        name="controls",
        source_entity_types=("PERSON",),
        target_entity_types=("ORG",),
        dep_anchor=value,
    )
    assert rp.dep_anchor == value


@pytest.mark.parametrize(
    "bad",
    [
        ("prep:",),          # empty prep token
        ("prep",),           # bare 'prep' without token/colon
        ("subj",),           # unknown bare label
        ("dobj",),           # unknown bare label
        ("",),               # empty string
        ("POSS",),           # case-sensitive: not 'poss'
        ("Compound",),       # case-sensitive
        ("prep on",),        # space instead of colon
        ("poss", "prep:"),   # one good, one malformed → still rejected
    ],
)
def test_dep_anchor_rejects_malformed(bad: tuple[str, ...]) -> None:
    """Malformed entries raise ValidationError with a clear, field-named message."""
    with pytest.raises(ValidationError) as exc_info:
        RelationshipPattern(name="bad", dep_anchor=bad)
    message = str(exc_info.value)
    assert "dep_anchor" in message
    assert "prep:<token>" in message


def test_dep_anchor_error_names_offending_value() -> None:
    """The error identifies the specific offending entry and its index."""
    with pytest.raises(ValidationError) as exc_info:
        RelationshipPattern(name="bad", dep_anchor=("poss", "nope"))
    message = str(exc_info.value)
    assert "'nope'" in message
    assert "index 1" in message


# --------------------------------------------------------------------------
# 2. Round-trip
# --------------------------------------------------------------------------

def _bundle_with_dep_anchor() -> Bundle:
    return Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain="generic",
        version="v1",
        name="generic-v1",
        types=(
            EntityType(name="PERSON", semantic_definition="A person."),
            EntityType(name="ORG", semantic_definition="An organization."),
        ),
        relationship_patterns=(
            RelationshipPattern(
                name="owns",
                semantic_definition="Possessor owns possessed.",
                source_entity_types=("PERSON",),
                target_entity_types=("ORG",),
                dep_anchor=("poss", "prep:of"),
            ),
        ),
    )


def test_bundle_with_dep_anchor_round_trips() -> None:
    """A bundle carrying ``dep_anchor`` survives load → serialize → load."""
    bundle = _bundle_with_dep_anchor()
    restored = Bundle(**bundle.model_dump(mode="json"))
    assert restored == bundle
    assert restored.relationship_patterns[0].dep_anchor == ("poss", "prep:of")


def test_bundle_with_dep_anchor_canonical_stable() -> None:
    """Canonical bytes / hash are stable for a dep_anchor-carrying bundle."""
    bundle_a = _bundle_with_dep_anchor()
    bundle_b = _bundle_with_dep_anchor()
    assert canonical_bytes(bundle_a) == canonical_bytes(bundle_b)
    assert sha256_hex(bundle_a) == sha256_hex(bundle_b)


def test_existing_bundle_round_trips_byte_identical() -> None:
    """A bundle WITHOUT dep_anchor round-trips byte-identically (additive).

    The canonical serialization of a pre-feature bundle must not change:
    the new field defaults to ``()`` and a re-loaded copy hashes identically.
    """
    bundle = Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain="generic",
        version="v1",
        name="generic-v1",
        relationship_patterns=(
            RelationshipPattern(
                name="leads",
                source_entity_types=("PERSON",),
                target_entity_types=("ORG",),
            ),
        ),
    )
    restored = Bundle(**bundle.model_dump(mode="json"))
    assert canonical_bytes(restored) == canonical_bytes(bundle)
    assert sha256_hex(restored) == sha256_hex(bundle)
    # The default surfaces as an empty tuple on both sides.
    assert restored.relationship_patterns[0].dep_anchor == ()


# --------------------------------------------------------------------------
# 3. Uniqueness is core's job, not this layer's (no split SSOT)
# --------------------------------------------------------------------------

def test_interface_does_not_enforce_dep_anchor_uniqueness() -> None:
    """Two relations sharing a dep_anchor for the same (source, target) pair
    are accepted at the interface layer — the uniqueness HALT lives in
    core's compile (SSOT). This test pins that boundary so a future change
    that adds cross-relation uniqueness here is caught and re-litigated."""
    bundle = Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain="generic",
        version="v1",
        name="generic-v1",
        relationship_patterns=(
            RelationshipPattern(
                name="owns",
                source_entity_types=("PERSON",),
                target_entity_types=("ORG",),
                dep_anchor=("poss",),
            ),
            RelationshipPattern(
                name="controls",
                source_entity_types=("PERSON",),
                target_entity_types=("ORG",),
                dep_anchor=("poss",),  # duplicate dep for same type pair
            ),
        ),
    )
    assert len(bundle.relationship_patterns) == 2
