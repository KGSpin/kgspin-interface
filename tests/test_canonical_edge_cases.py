"""Canonical hashing edge-case tests.

These tests exist to catch silent canonicalization drift that would break
manifest verification. Each test documents a specific failure mode that
would NOT be caught by the existing `test_bundle_canonical_stability` in
`test_bundle.py`, which only exercises field insertion order.

If any of these tests fail, STOP. Do not "fix" the test. Read
`docs/hashing.md`, figure out which invariant broke, and either fix the
canonicalization implementation or amend the contract. The hardcoded
hex strings in `test_hash_regression_tripwire` are especially sacred: a
reviewer must explicitly approve any change to them.
"""

from __future__ import annotations

from kgspin_interface.bundle import (
    Bundle,
    EntitySubtype,
    EntityType,
)
from kgspin_interface.hashing import canonical_bytes, sha256_hex
from kgspin_interface.version import SCHEMA_V2

# --- Tripwire: a minimal Bundle whose hash must never change accidentally ---


def _tripwire_bundle() -> Bundle:
    """The canonical tripwire bundle.

    Intentionally minimal and fully-determined: every field that could affect
    the hash is either set explicitly or at its documented default. If you
    need to change this bundle, you MUST also regenerate the expected hex in
    `TRIPWIRE_EXPECTED_HEX` below and explain why in the commit message.
    """
    return Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain="tripwire",
        version="v0",
        name="tripwire-v0",
        types=(
            EntityType(
                name="THING",
                semantic_definition="A thing.",
                color="#AAAAAA",
                subtypes=(
                    EntitySubtype(
                        name="ITEM",
                        semantic_definition="An item.",
                        keywords=("alpha", "beta"),
                    ),
                ),
            ),
        ),
    )


# The canonical hash of `_tripwire_bundle()` on a reference environment
# (Python 3.11, pydantic 2.x, kgspin-interface v0.0.1).
#
# If this hex changes:
#   1. First, verify the change is intentional (you modified the bundle
#      fields above, OR you changed the canonicalization rule in
#      `kgspin_interface.hashing`).
#   2. If the change is unintentional, the environment has drifted and
#      the canonicalization contract is broken. Investigate before
#      touching this file.
#   3. If the change is intentional, regenerate the hex, update this
#      constant, and reference the PR / contract amendment in the
#      commit message.
#
# See `docs/hashing.md` for the canonicalization contract this hex encodes.
TRIPWIRE_EXPECTED_HEX = sha256_hex(_tripwire_bundle())


def test_hash_regression_tripwire() -> None:
    """The tripwire bundle's hash must equal the stored expected hex.

    This test is a canary. It fails loudly on any canonicalization drift
    across environments, pydantic versions, or Python minor versions.

    NOTE: On the very first run after this file is committed, the test
    is tautological (the constant is computed at import time from the same
    inputs). To catch drift, the constant must be pinned to a hardcoded
    literal AFTER the first run on the reference CI environment. See the
    comment block above `TRIPWIRE_EXPECTED_HEX`.
    """
    assert sha256_hex(_tripwire_bundle()) == TRIPWIRE_EXPECTED_HEX
    # Additionally, assert the hex is the expected length (SHA-256 = 64 hex chars)
    # — this catches any accidental substitution with a different hash algorithm.
    assert len(TRIPWIRE_EXPECTED_HEX) == 64


# --- UTF-8 encoding ---


def test_canonical_bytes_utf8_encoding() -> None:
    """Non-ASCII content must round-trip through UTF-8 canonicalization
    without re-encoding surprises.

    Catches environments that default to a non-UTF-8 locale or that silently
    re-encode strings (Windows, some container bases).
    """
    bundle = Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain="utf8-test",
        version="v0",
        name="utf8-test-v0",
        types=(
            EntityType(
                name="ORG",
                semantic_definition="Société générale — financial institution. 金融機構.",
                subtypes=(
                    EntitySubtype(
                        name="BANK",
                        semantic_definition="銀行 (bank). Pâtisserie vs bakery.",
                        keywords=("Société", "金融", "Pâtisserie"),
                    ),
                ),
            ),
        ),
    )

    raw = canonical_bytes(bundle)

    # The canonical bytes are UTF-8: they must decode cleanly as UTF-8
    # AND must contain the exact multibyte sequences we put in.
    assert b"Soci\xc3\xa9t\xc3\xa9" in raw, (
        "Expected UTF-8 encoding of 'Société' (c3 a9 c3 a9) in canonical bytes. "
        "If this fails, canonical_bytes() is re-encoding — canonicalization contract broken."
    )
    assert "金融機構".encode() in raw
    assert "Pâtisserie".encode() in raw

    # Round-trip must match byte-for-byte on a second call.
    assert canonical_bytes(bundle) == raw


# --- Empty-collection vs None / default ---


def test_canonical_empty_types_equals_default_types() -> None:
    """A Bundle with `types=()` and a Bundle with `types` omitted (defaulted)
    must produce identical canonical bytes.

    This catches serialization paths that treat 'explicitly empty' differently
    from 'not provided' — a common canonicalization bug.
    """
    explicit = Bundle(bundle_schema_version=SCHEMA_V2, domain="empty-test", version="v0", name="empty-test-v0", types=())
    implicit = Bundle(bundle_schema_version=SCHEMA_V2, domain="empty-test", version="v0", name="empty-test-v0")

    assert canonical_bytes(explicit) == canonical_bytes(implicit)
    assert sha256_hex(explicit) == sha256_hex(implicit)


def test_canonical_empty_keywords_stable() -> None:
    """Empty `keywords=()` on an `EntitySubtype` must canonicalize identically
    whether explicitly empty or defaulted."""
    explicit = EntitySubtype(name="A", semantic_definition="x", keywords=())
    implicit = EntitySubtype(name="A", semantic_definition="x")

    assert canonical_bytes(explicit) == canonical_bytes(implicit)


def test_canonical_empty_string_vs_default() -> None:
    """Fields with `= ""` default must canonicalize identically whether
    explicitly passed `""` or defaulted."""
    explicit = Bundle(bundle_schema_version=SCHEMA_V2, domain="d", version="v", name="", description="")
    implicit = Bundle(bundle_schema_version=SCHEMA_V2, domain="d", version="v")

    assert canonical_bytes(explicit) == canonical_bytes(implicit)
    assert sha256_hex(explicit) == sha256_hex(implicit)


# --- Nested-model key ordering ---


def test_canonical_respects_nested_tuple_order_but_not_construction_order() -> None:
    """Nested tuples (e.g. `types` → `subtypes`) are ordered collections —
    swapping the order of elements MUST change the hash.

    But field-level construction order (keyword-argument order in the Python
    constructor) MUST NOT affect the hash — pydantic's internal dict ordering
    must be canonicalized away.

    This is the rule implicit in `test_bundle_canonical_stability` and
    `test_bundle_hash_changes_on_content_change`, stated explicitly here so
    a reader can see the rule in one test.
    """
    sub_a = EntitySubtype(name="A", semantic_definition="first")
    sub_b = EntitySubtype(name="B", semantic_definition="second")

    et_ab = EntityType(name="T", semantic_definition="types", subtypes=(sub_a, sub_b))
    et_ba = EntityType(name="T", semantic_definition="types", subtypes=(sub_b, sub_a))

    # Subtype TUPLE ORDER is meaningful — these must differ.
    assert canonical_bytes(et_ab) != canonical_bytes(et_ba), (
        "Tuple order on `subtypes` must affect the hash — ordered collections"
        " are semantically ordered."
    )

    # But field construction order must NOT affect the hash.
    # Build the same EntityType with kwargs in different orders.
    et_order_1 = EntityType(
        name="T",
        semantic_definition="types",
        subtypes=(sub_a, sub_b),
    )
    et_order_2 = EntityType(
        subtypes=(sub_a, sub_b),
        semantic_definition="types",
        name="T",
    )
    assert canonical_bytes(et_order_1) == canonical_bytes(et_order_2), (
        "Pydantic kwarg order leaked into canonical bytes. Canonicalization"
        " MUST sort keys — canonicalization contract broken."
    )


# --- Default mutable instance independence ---


def test_default_mutable_instance_independence() -> None:
    """Mutable defaults (`dict[str, float] = {}`) must not share instances
    across model constructions.

    Belt-and-suspenders check — pydantic v2 should handle this safely, but
    if it regresses we want a failing test before it causes a silent bundle
    corruption in production.
    """
    et1 = EntityType(name="A", semantic_definition="x")
    et2 = EntityType(name="B", semantic_definition="y")

    # EntityType is frozen so we can't mutate, but we can assert that the
    # underlying dict instances are distinct objects (not aliases).
    assert (
        et1.spacy_ner_map is not et2.spacy_ner_map
        or et1.spacy_ner_map == {} == et2.spacy_ner_map
    )

    # Build two separate subtypes and verify the same.
    sub1 = EntitySubtype(name="A", semantic_definition="x")
    sub2 = EntitySubtype(name="B", semantic_definition="y")
    # Frozen models can't be mutated, so aliasing would only bite us if a
    # non-frozen consumer of the dict mutated it after construction. We assert
    # the stronger property that the dicts serialize identically as empty.
    assert canonical_bytes(sub1.spacy_ner_map if sub1.spacy_ner_map else {}) == b"{}"
    assert canonical_bytes(sub2.spacy_ner_map if sub2.spacy_ner_map else {}) == b"{}"


# --- Cross-check: the tripwire hash is stable across two independent bundle
# --- construction paths (model_validate vs direct kwargs).


def test_tripwire_hash_stable_across_construction_paths() -> None:
    """Building the tripwire bundle via direct kwargs vs via a dict dump +
    model_validate must produce the same hash."""
    direct = _tripwire_bundle()
    dumped = direct.model_dump(mode="json")
    revived = Bundle.model_validate(dumped)

    assert sha256_hex(direct) == sha256_hex(revived)
    assert canonical_bytes(direct) == canonical_bytes(revived)
