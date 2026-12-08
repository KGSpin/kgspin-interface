"""Tests for the ``extraction_exclusion_rules`` Bundle field.

Promoted to a first-class Bundle field — closes a contract-divergence
finding (the blueprint wrapper's ``propagate_extraction_exclusion_rules``
pass had been writing this field to bundle.json, but the
Pydantic Bundle contract did not recognize it — ``extra="forbid"``
meant kgspin-core's load-time slicer stripped it before validation).

Coverage:

1. Default value is empty tuple (additive change preserves "no YAML
   override → same runtime behavior" invariant).
2. Construction with a single rule round-trips.
3. Construction with multiple rules round-trips.
4. Bundle with the field round-trips through ``model_dump`` →
   ``model_validate``.
5. Pre-existing bundles without the field still validate unchanged.
6. Extra keys inside a rule dict are permitted (rule grammar is
   the consumer's concern; we accept opaque dicts).
"""

from __future__ import annotations

from kgspin_interface.bundle import Bundle
from kgspin_interface.version import SCHEMA_V2


def test_extraction_exclusion_rules_default_is_empty() -> None:
    """Additive-change invariant: bundles authored before this field
    receive an empty tuple by default. No runtime behavior change."""
    bundle = Bundle(bundle_schema_version=SCHEMA_V2, domain="synthetic", version="v0")
    assert bundle.extraction_exclusion_rules == ()


def test_extraction_exclusion_rules_single_rule_round_trips() -> None:
    rule = {"name": "synthetic_rule", "description": "test-only"}
    bundle = Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain="synthetic",
        version="v0",
        extraction_exclusion_rules=(rule,),
    )
    assert bundle.extraction_exclusion_rules == (rule,)


def test_extraction_exclusion_rules_multiple_rules_round_trip() -> None:
    rules = (
        {"name": "rule_a", "description": "first"},
        {"name": "rule_b", "description": "second"},
    )
    bundle = Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain="synthetic",
        version="v0",
        extraction_exclusion_rules=rules,
    )
    assert bundle.extraction_exclusion_rules == rules


def test_extraction_exclusion_rules_model_dump_round_trip() -> None:
    """model_dump → model_validate must preserve the field. Mirrors the
    bundle.json round-trip path: ExtractionBundle serializes the list
    into bundle.json; if a consumer parses it back through Bundle, the
    field must survive."""
    import json as _json

    rules = ({"name": "rule_a"},)
    bundle = Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain="synthetic",
        version="v0",
        extraction_exclusion_rules=rules,
    )
    # model_dump preserves the tuple Python-typed; model_dump_json
    # serializes it as a JSON array — both must round-trip through
    # model_validate back to a tuple.
    dumped = bundle.model_dump()
    assert dumped["extraction_exclusion_rules"] == rules

    reconstructed = Bundle.model_validate(dumped)
    assert reconstructed.extraction_exclusion_rules == rules

    json_str = bundle.model_dump_json()
    json_dict = _json.loads(json_str)
    assert json_dict["extraction_exclusion_rules"] == [{"name": "rule_a"}]

    reconstructed_from_json = Bundle.model_validate(json_dict)
    assert reconstructed_from_json.extraction_exclusion_rules == rules


def test_extraction_exclusion_rules_legacy_bundle_validates_unchanged() -> None:
    """A bundle JSON from before this field existed (no
    extraction_exclusion_rules key) MUST still validate. This is the
    back-compat invariant for the additive change."""
    legacy_dict = {
        "bundle_schema_version": SCHEMA_V2,
        "domain": "synthetic",
        "version": "v0",
        # No extraction_exclusion_rules key.
    }
    bundle = Bundle.model_validate(legacy_dict)
    assert bundle.extraction_exclusion_rules == ()


def test_extraction_exclusion_rules_opaque_rule_grammar() -> None:
    """The rule dict shape is the consumer's concern, NOT this contract
    layer's. Bundle accepts arbitrary keys inside each rule dict —
    mirrors the ``quantum_unification: dict[str, Any]`` precedent."""
    rule_with_extra_keys = {
        "name": "complex_rule",
        "description": "test",
        "consumer_specific_key": ["a", "b"],
        "another_key": {"nested": True},
    }
    bundle = Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain="synthetic",
        version="v0",
        extraction_exclusion_rules=(rule_with_extra_keys,),
    )
    assert bundle.extraction_exclusion_rules == (rule_with_extra_keys,)


def test_extraction_exclusion_rules_is_in_model_fields() -> None:
    """Schema-contract trip-wire: the field MUST appear on
    ``Bundle.model_fields``. Companion to the blueprint
    ``tests/test_bundle_schema_contract.py`` coverage assertion."""
    assert "extraction_exclusion_rules" in Bundle.model_fields
