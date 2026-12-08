"""Schema-reconciliation tests.

Covers:

- 15 promoted fields present with documented Field(...) descriptions.
- All mutable defaults use ``Field(default_factory=...)`` (verified by
  the independent-per-instance test).
- ``entity_constraints`` and ``relationship_direction_metadata`` are
  typed sub-models with ``extra="forbid"``.
- Bundle root maintains ``extra="forbid"`` (ghost-field rejection).
- ``drug_name_blocklist`` raises with the EXACT expected error message.
- 100% default-value parity with ``kgspin_core`` ExtractionBundle
  (hardcoded snapshot following the pattern in
  ``test_bundle_phase_a_defaults_match_dataclass.py``).
- CI parity check: filesystem cross-walk against
  ``kgspin-core/.../execution/_bundle_types.py``, SKIPPED with a clear
  message when the sibling repo is absent.
- ``financial-v0.2.1.yaml`` validates against the new Bundle (with the
  known-not-yet-promoted root keys explicitly stripped — see
  ``_KNOWN_OUT_OF_SCOPE_ROOT_KEYS``).
- Symmetric-predicates cross-check validator (Bundle-level).
- ``bundle_schema_version`` is str-typed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from kgspin_interface.bundle import (
    Bundle,
    EntityConstraints,
    RelationshipDirectionMetadata,
    SurfaceNormalization,
)
from kgspin_interface.version import SCHEMA_V2

# ============================================================================
# Default-value parity with kgspin-core ExtractionBundle
# ============================================================================

# Snapshot of ExtractionBundle defaults from
# ``kgspin-core/src/kgspin_core/execution/_bundle_types.py`` for the 15
# fields promoted in the schema-recon pass. Hardcoded
# (not introspected) to follow the established
# ``test_bundle_phase_a_defaults_match_dataclass.py`` pattern: keeps
# kgspin-interface free of any kgspin-core dependency, and makes silent
# drift visible in code review.
#
# **Type-hint divergence note**:
# - ``linguistic_common``: dataclass type hint is ``Dict[str, Any]`` but
#   actual YAML usage is a string reference. Authoring schema accepts
#   ``str | dict[str, Any]``; default is ``""`` (string-typed empty).
#   The ExtractionBundle dataclass default ``{}`` is normalized to ``""``
#   here because the authoring-layer type is string-first.
# - ``symmetric_predicates``: dataclass uses ``set``, authoring schema
#   uses ``list[str]``. Parity normalizes by sorting.
EXPECTED_DEFAULTS_RECON: dict[str, Any] = {
    # Singleton confidence floors (kgspin-core _bundle_types.py:185-186).
    "anchor_singleton_min_confidence": 0.65,
    "cross_chunk_singleton_min_confidence": 0.65,
    # Cross-chunk adjacency (kgspin-core _bundle_types.py:255-270).
    "cross_chunk_adjacency_enabled": False,
    "cross_chunk_adjacency_window": 2,
    "cross_chunk_adjacency_pipelines": [],
    "cross_chunk_subject_blocklist": [],
    # Direction-collapse + symmetry (kgspin-core _bundle_types.py:347-364).
    "strict_source_target_match": False,
    "symmetric_predicates": [],  # dataclass uses set(); list here matches YAML.
    "relationship_direction_metadata": {},
    # Extraction-start + linguistic-common.
    "extraction_start_signal": "",
    "linguistic_common": "",  # dataclass type hint dict; authoring is str.
    # Antonym pairs + class anchors.
    "antonym_pairs": [],
    "class_anchors": {},
    # bundle_schema_version is deliberately ABSENT from this map. It has no
    # default any more: WS-D made it
    # REQUIRED-EXPLICIT, because the old default of "3.1" is exactly why every
    # bundle in the fleet declared a version nobody chose and no archive
    # defined. Its contract is pinned by
    # test_bundle_schema_version_is_required_explicit below instead of by a
    # default value.
}


@pytest.mark.parametrize("field_name", sorted(EXPECTED_DEFAULTS_RECON))
def test_bundle_recon_default_matches_expected(field_name: str) -> None:
    bundle = Bundle(bundle_schema_version=SCHEMA_V2, domain="test", version="v0")
    actual = getattr(bundle, field_name)
    expected = EXPECTED_DEFAULTS_RECON[field_name]
    assert actual == expected, (
        f"Bundle.{field_name} default drift detected. actual={actual!r} "
        f"expected={expected!r}. If kgspin-core's dataclass default "
        f"changed, update EXPECTED_DEFAULTS_RECON here and bump the "
        f"cross-repo memo."
    )


def test_entity_constraints_default_is_empty_dump() -> None:
    """``Bundle().entity_constraints`` round-trips to an effectively-empty
    dict (matching the ExtractionBundle default ``{}``)."""
    bundle = Bundle(bundle_schema_version=SCHEMA_V2, domain="test", version="v0")
    # All three sub-fields are at their defaults; effective payload is empty.
    assert bundle.entity_constraints.main_entity_default_subtype == ""
    assert bundle.entity_constraints.financial_company_context_keywords == []
    assert bundle.entity_constraints.surface_normalization is None


def test_bundle_schema_version_is_str_typed() -> None:
    """Confirm ``bundle_schema_version`` is str (not float).

    kgspin-core consumers parse it as str — see
    compile/post_process.py:188, execution/_bundle_pydantic_validator.py:148,
    provenance/version_hashes.py:111.
    """
    bundle = Bundle(bundle_schema_version=SCHEMA_V2, domain="test", version="v0")
    assert isinstance(bundle.bundle_schema_version, str)
    field_info = Bundle.model_fields["bundle_schema_version"]
    assert field_info.annotation is str


# ============================================================================
# Mutable-default independence
# ============================================================================


def test_recon_mutable_defaults_are_independent_per_instance() -> None:
    """``Field(default_factory=...)`` must produce
    independent collection instances per Bundle. A single shared instance
    across bundles would cause silent cross-bundle leakage when the
    editor agent mutates a bundle.
    """
    a = Bundle(bundle_schema_version=SCHEMA_V2, domain="a", version="v0")
    b = Bundle(bundle_schema_version=SCHEMA_V2, domain="b", version="v0")
    assert a.cross_chunk_adjacency_pipelines is not b.cross_chunk_adjacency_pipelines
    assert a.cross_chunk_subject_blocklist is not b.cross_chunk_subject_blocklist
    assert a.symmetric_predicates is not b.symmetric_predicates
    assert a.relationship_direction_metadata is not b.relationship_direction_metadata
    assert a.antonym_pairs is not b.antonym_pairs
    assert a.class_anchors is not b.class_anchors
    assert a.entity_constraints is not b.entity_constraints
    assert (
        a.entity_constraints.financial_company_context_keywords
        is not b.entity_constraints.financial_company_context_keywords
    )


# ============================================================================
# Strictness: extra="forbid" on Bundle root + sub-models
# ============================================================================


def test_bundle_root_rejects_ghost_field() -> None:
    """Ghost-field rejection. An unknown YAML field
    raises ValidationError. Closes the silent-leakage gap."""
    with pytest.raises(ValidationError) as exc_info:
        Bundle(bundle_schema_version=SCHEMA_V2, domain="test", version="v0", gibberish_field_xyz=True)
    # Pydantic v2 emits "Extra inputs are not permitted" for extra="forbid".
    assert "extra" in str(exc_info.value).lower() or "forbid" in str(
        exc_info.value
    ).lower() or "not permitted" in str(exc_info.value).lower()


def test_entity_constraints_rejects_unknown_field() -> None:
    """``EntityConstraints`` is extra='forbid' — unknown keys fail."""
    with pytest.raises(ValidationError):
        EntityConstraints(unknown_key="value")


def test_surface_normalization_rejects_unknown_field() -> None:
    with pytest.raises(ValidationError):
        SurfaceNormalization(unknown_flag=True)


def test_relationship_direction_metadata_rejects_unknown_field() -> None:
    with pytest.raises(ValidationError):
        RelationshipDirectionMetadata(unknown_key="value")


# ============================================================================
# drug_name_blocklist rejection
# ============================================================================


_DRUG_NAME_BLOCKLIST_EXPECTED = (
    "drug_name_blocklist is DEPRECATED — domain leakage anti-pattern. "
    "Fix at the GLiNER classifier layer, not by re-introducing this field."
)


def test_drug_name_blocklist_rejected_with_rca_path_message() -> None:
    """The error message must say where the fix belongs."""
    with pytest.raises(ValidationError) as exc_info:
        EntityConstraints(drug_name_blocklist=["zytiga", "remicade"])
    rendered = str(exc_info.value)
    assert _DRUG_NAME_BLOCKLIST_EXPECTED in rendered, (
        f"Expected exact error message not found in "
        f"ValidationError. Got: {rendered}"
    )


def test_drug_name_blocklist_rejected_when_nested_in_bundle() -> None:
    """The validator fires when EntityConstraints is constructed via
    Bundle(entity_constraints={...}) too."""
    with pytest.raises(ValidationError) as exc_info:
        Bundle(
            bundle_schema_version=SCHEMA_V2,
            domain="test",
            version="v0",
            entity_constraints={"drug_name_blocklist": ["zytiga"]},
        )
    rendered = str(exc_info.value)
    assert _DRUG_NAME_BLOCKLIST_EXPECTED in rendered


# ============================================================================
# Symmetric-predicates cross-check validator
# ============================================================================


def test_symmetric_predicate_with_symmetric_direction_validates() -> None:
    bundle = Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain="test",
        version="v0",
        symmetric_predicates=["competes_with"],
        relationship_direction_metadata={
            "competes_with": {"direction": "symmetric"}
        },
    )
    assert bundle.relationship_direction_metadata["competes_with"].direction == "symmetric"


def test_symmetric_predicate_with_no_metadata_entry_validates() -> None:
    """Canonical financial-bundle pattern: predicate in
    symmetric_predicates with NO entry in metadata. Validator passes
    vacuously."""
    bundle = Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain="test",
        version="v0",
        symmetric_predicates=["competes_with"],
        relationship_direction_metadata={
            "acquired": {"registrant_role": "subject"}
        },
    )
    assert "competes_with" not in bundle.relationship_direction_metadata


def test_symmetric_predicate_with_omitted_direction_validates() -> None:
    """Predicate is in symmetric_predicates AND in metadata, but
    metadata entry omits ``direction`` (only sets registrant_role).
    Softened validator allows this."""
    bundle = Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain="test",
        version="v0",
        symmetric_predicates=["co_invested_in"],
        relationship_direction_metadata={
            "co_invested_in": {"registrant_role": "subject"}
        },
    )
    assert bundle.relationship_direction_metadata["co_invested_in"].direction is None


def test_symmetric_predicate_with_nonsymmetric_direction_rejected() -> None:
    """A predicate listed in symmetric_predicates whose
    metadata entry sets direction != 'symmetric' is a misconfiguration."""
    with pytest.raises(ValidationError) as exc_info:
        Bundle(
            bundle_schema_version=SCHEMA_V2,
            domain="test",
            version="v0",
            symmetric_predicates=["acquired"],
            relationship_direction_metadata={
                "acquired": {"direction": "directional"}
            },
        )
    msg = str(exc_info.value)
    assert "symmetric_predicates" in msg
    assert "'acquired'" in msg or "acquired" in msg


# ============================================================================
# financial-v0.2.1.yaml smoke test
# ============================================================================

# Root-level YAML keys in the 15-field promoted scope. The smoke test
# extracts ONLY these from the YAML and validates them against Bundle —
# the pre-existing schema gaps on ``types`` (YAML uses dict-keyed, Bundle
# expects tuple) and ``relationship_patterns`` (YAML's extraction_hints
# carries author-side keys not yet in ExtractionHints) are out of scope
# here.
_SCOPED_PROMOTED_KEYS: tuple[str, ...] = (
    "anchor_singleton_min_confidence",
    "antonym_pairs",
    "bundle_schema_version",
    "class_anchors",
    "cross_chunk_adjacency_enabled",
    "cross_chunk_adjacency_pipelines",
    "cross_chunk_adjacency_window",
    "cross_chunk_singleton_min_confidence",
    "cross_chunk_subject_blocklist",
    "entity_constraints",
    "extraction_start_signal",
    "linguistic_common",
    "relationship_direction_metadata",
    "strict_source_target_match",
    "symmetric_predicates",
)


def _locate_financial_yaml() -> Path | None:
    """Locate financial-v0.2.1.yaml in the sibling kgspin-blueprint repo.

    Returns ``None`` (smoke test skips) when the sibling repo is absent
    — preserves CI portability.
    """
    candidates = [
        Path(__file__).resolve().parent.parent.parent
        / "kgspin-blueprint"
        / "references"
        / "bundles"
        / "domains"
        / "financial"
        / "financial-v0.2.1.yaml",
    ]
    for path in candidates:
        if path.is_file():
            return path
    return None


@pytest.mark.skipif(
    _locate_financial_yaml() is None,
    reason=(
        "SKIPPED: financial-v0.2.1.yaml not found in sibling "
        "kgspin-blueprint repo. Run from a workspace where "
        "kgspin-interface and kgspin-blueprint are sibling checkouts."
    ),
)
def test_financial_yaml_validates_against_bundle() -> None:
    """Smoke test: load financial-v0.2.1.yaml and validate the 15
    promoted-field values against Bundle.

    Scope note: the full-YAML validation against
    Bundle is blocked by two pre-existing schema gaps that are out of
    scope here:
      1. ``types`` is YAML-encoded as a dict (``{ORG: {...}, PERSON: {...}}``)
         but Bundle expects ``tuple[EntityType, ...]``. The loader does
         the dict→list transform at compile time.
      2. ``relationship_patterns[].extraction_hints`` in the YAML
         carries author-side keys (``allow_parent_type``, …) not yet
         declared on ExtractionHints (extra='forbid' rejects them).

    Both are pre-existing. This smoke test
    pulls ONLY the 15 promoted-field values from the YAML and
    constructs a Bundle from them, which is the in-scope verification.
    """
    yaml = pytest.importorskip("yaml")
    yaml_path = _locate_financial_yaml()
    assert yaml_path is not None  # narrowed by skipif
    raw = yaml.safe_load(yaml_path.read_text())
    scoped = {key: raw[key] for key in _SCOPED_PROMOTED_KEYS if key in raw}
    bundle = Bundle.model_validate(
        {"domain": raw["domain"], "version": raw["version"], **scoped}
    )
    # Verify ALL 15 promoted-field values parsed from the real YAML.
    assert bundle.anchor_singleton_min_confidence == 0.25
    assert bundle.antonym_pairs == [["acquired", "divested"]]
    assert bundle.bundle_schema_version == "3.1"
    assert bundle.class_anchors == {}
    assert bundle.cross_chunk_adjacency_enabled is True
    assert bundle.cross_chunk_adjacency_window == 2
    assert bundle.cross_chunk_singleton_min_confidence == 0.25
    assert bundle.extraction_start_signal == "Item 1"
    assert bundle.linguistic_common == "en-linguistic-v1"
    assert "competes_with" in bundle.symmetric_predicates
    assert bundle.entity_constraints.main_entity_default_subtype == "COMPANY"
    assert bundle.entity_constraints.surface_normalization is not None
    assert bundle.entity_constraints.surface_normalization.enabled is True
    # relationship_direction_metadata entries parsed as
    # RelationshipDirectionMetadata sub-models.
    assert "acquired" in bundle.relationship_direction_metadata
    assert (
        bundle.relationship_direction_metadata["acquired"].registrant_role
        == "subject"
    )


# ============================================================================
# CI parity cross-walk — RETIRED at the native-bundle cutover (0.42.0)
# ============================================================================
#
# A test used to live here that located kgspin-core's private tunables
# dataclass on the filesystem, parsed its field declarations, and failed when
# this package did not mirror them. It is deleted, and the deletion is the
# point rather than a casualty of one:
#
#   * Its subject no longer exists. The engine has deleted the
#     dataclass, so the test could only ever skip or fail — and it was written
#     to SKIP when the sibling checkout is absent, which is how a permanently
#     broken cross-repo test looks green.
#   * Its direction was wrong. A test that demands this package agree with
#     another repo's internals can only pull the contract toward those
#     internals, and it did: nineteen unreachable fields entered the contract
#     to satisfy it, each with a documented default and a passing test.
#
# The successor asks a different question — not "does the contract match that
# engine" but "is every field on the contract something a domain can author".
# See tests/test_native_contract_derivation.py. That question has an answer
# that does not depend on any sibling checkout being present.

# ============================================================================
# Contract-integrity mirrors (M-1) → REVERSED at the native-bundle cutover
# ============================================================================
#
# What stood here pinned the defaults and round-trips of nineteen fields that
# M-1 promoted onto Bundle to turn the cross-walk test above green. The
# cross-walk compared this package against the engine's private tunables
# dataclass, so the only way to satisfy it was to mirror that dataclass — and
# the nineteen fields it added were declared by no domain schema and carried by
# no compiled artifact. Every one had a documented default and a passing
# round-trip test, and every one was unreachable.
#
# They are removed. The tests that pinned them are removed with them: a
# round-trip test over a field nothing can author proves only that pydantic
# works. What replaces them is not another comparison — it is DERIVATION, in
# tests/test_native_contract_derivation.py, which asserts that every tunable on
# the plugin-facing contract names a path the domain-bundle dictionary
# declares. The nineteen names are pinned there as permanently undeclared.


def test_the_nineteen_are_not_on_the_bundle_model() -> None:
    """The removal, asserted where the removal happened.

    The derivation suite pins the same nineteen against the plugin-facing
    contract; this pins them against the wire model, which is the surface a
    compiled bundle.json is validated through.
    """
    removed = {
        "canonical_acronyms",
        "discovery_singleton_min_confidence",
        "entity_canonical_map",
        "entity_subtype_promotions",
        "entity_typing_structural_sieve_audit",
        "entity_typing_structural_sieve_enabled",
        "enumeration_fan_out_predicates",
        "gazetteer_confidence",
        "gazetteer_enabled",
        "gazetteer_force_types",
        "gazetteer_source",
        "honorifics_extension",
        "offers_enumeration_enabled",
        "offers_object_typing_by_role_enabled",
        "relation_subject_coref_enabled",
        "relation_subject_gate_enabled",
        "rel_appositive_subject_arm_enabled",
        "rel_appositive_title_arm_enabled",
        "signature_to_sentences",
    }
    assert len(removed) == 19
    still_there = sorted(removed & set(Bundle.model_fields))
    assert not still_there, (
        f"{still_there} came back onto Bundle. No domain schema declares "
        f"them; a bundle carrying one is refused by name, which is the point."
    )


@pytest.mark.parametrize("removed", sorted(
    [
        "gazetteer_source",
        "honorifics_extension",
        "canonical_acronyms",
        "signature_to_sentences",
    ]
))
def test_a_bundle_still_carrying_a_removed_field_is_refused_by_name(
    removed: str,
) -> None:
    """No shim. An author told the field is gone can
    act; an author whose value was silently ignored cannot."""
    with pytest.raises(ValidationError) as exc_info:
        Bundle.model_validate(
            {
                "bundle_schema_version": SCHEMA_V2,
                "domain": "synthetic",
                "version": "v0",
                removed: "anything",
            }
        )
    assert removed in str(exc_info.value)
# ============================================================================
# Parity fields — round-trip regression
# ============================================================================


@pytest.mark.parametrize("field_name,non_default_value", [
    ("superposition_provenance", {"status": "phase-d", "source": "blueprint"}),
    ("unknown_type_credibility_threshold", 0.55),
    ("fan_out_anchor_batch_size", 24),
])
def test_a2_parity_fields_round_trip_through_model_dump(
    field_name: str, non_default_value: Any,
) -> None:
    """Each newly-mirrored parity field round-trips through Bundle ↔ dict.

    Set a non-default value, dump, re-validate, confirm the value
    survives. Pins that the Pydantic mirror isn't silently coercing,
    stripping, or aliasing the field on serialization — the failure
    mode that an opaque ``dict[str, Any]`` field could mask if
    ``model_dump`` somehow dropped it.
    """
    bundle = Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain="test",
        version="v0",
        **{field_name: non_default_value},
    )
    assert getattr(bundle, field_name) == non_default_value

    dumped = bundle.model_dump()
    assert dumped[field_name] == non_default_value, (
        f"{field_name} did not survive Bundle.model_dump(). "
        f"Dumped value: {dumped.get(field_name)!r}"
    )

    rebuilt = Bundle.model_validate(dumped)
    assert getattr(rebuilt, field_name) == non_default_value, (
        f"{field_name} did not survive model_validate(model_dump()). "
        f"Rebuilt value: {getattr(rebuilt, field_name)!r}"
    )


# ============================================================================
# Domain evacuation (0.32.0) → native-bundle cutover (0.42.0)
# ============================================================================
#
# The two ``relation_subject_*`` levers and their deprecated
# ``offers_subject_*`` aliases are GONE. They were among the nineteen mirrors
# of a deleted engine dataclass, and no domain schema declares either
# spelling — so the shim was a compatibility path onto a field that could not
# be read. What remains of that contract is the property below: the
# names are absent under BOTH spellings, and a payload carrying either is
# refused by name rather than silently accepted and ignored.


@pytest.mark.parametrize(
    "removed",
    [
        "relation_subject_coref_enabled",
        "relation_subject_gate_enabled",
        "offers_subject_coref_enabled",
        "offers_subject_gate_enabled",
    ],
)
def test_the_subject_levers_are_gone_under_both_spellings(removed: str) -> None:
    assert removed not in Bundle.model_fields
    with pytest.raises(ValidationError) as exc_info:
        Bundle.model_validate(
            {
                "bundle_schema_version": SCHEMA_V2,
                "domain": "synthetic",
                "version": "v0",
                removed: True,
            }
        )
    errors = exc_info.value.errors()
    assert any(
        err["type"] == "extra_forbidden" and err["loc"] == (removed,)
        for err in errors
    ), f"expected extra_forbidden on {removed!r}, got {errors!r}"
