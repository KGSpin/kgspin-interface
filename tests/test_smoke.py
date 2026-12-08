"""Smoke tests for the kgspin-interface contract layer.

The ``manifest`` module tests are retired — the
``manifest.py`` / ``PluginManifest`` / ``ReproducibilityManifest``
surface was dead code (no live consumer; the
plugin-manifest design was never adopted). Canonical
hashing stability is still covered by
``tests/test_canonical_edge_cases.py`` and ``tests/test_hashing.py`` —
the tripwire discipline that used to live in
``test_manifest_construction`` remains there.
"""

from __future__ import annotations

from kgspin_interface import SCHEMA_V2
from kgspin_interface.bundle import Bundle, EntitySubtype, EntityType
from kgspin_interface.hashing import canonical_bytes, sha256_hex


def test_version_constants_present() -> None:
    assert SCHEMA_V2


def test_bundle_construction() -> None:
    bundle = Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain="dummy",
        version="v0",
        types=(
            EntityType(
                name="ORG",
                semantic_definition="Organizations.",
                subtypes=(
                    EntitySubtype(name="COMPANY", semantic_definition="A company."),
                ),
            ),
        ),
    )
    assert bundle.types[0].subtypes[0].name == "COMPANY"


def test_canonical_hashing_is_stable() -> None:
    a = {"b": 2, "a": 1}
    b = {"a": 1, "b": 2}
    assert canonical_bytes(a) == canonical_bytes(b)
    assert sha256_hex(a) == sha256_hex(b)


def test_canonical_hashing_over_pydantic_model() -> None:
    bundle = Bundle(bundle_schema_version=SCHEMA_V2, domain="dummy", version="v0")
    h = sha256_hex(bundle)
    assert len(h) == 64
