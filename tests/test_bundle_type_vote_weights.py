"""Tests for the ``type_vote_weights`` Bundle field.

The field is a pure schema addition. The algorithm consumer lives
in kgspin-core and the financial-bundle default weights live
in kgspin-blueprint. This repo declares the contract
surface only.

Coverage:

1. Default value is an empty dict (additive change preserves "no YAML
   override → same runtime behavior" invariant).
2. Construction with populated weights round-trips through
   ``model_dump`` → ``model_validate``.
3. Schema-strict typing — non-dict input raises ValidationError.
4. Forward-compat — the dict is OPEN; arbitrary domain-author-declared
   type names are accepted (no enumeration in the schema: the
   vocabulary is bundle-local and domain-coupled).
5. The field is reachable via ``Bundle.model_fields`` (CI trip-wire).
6. Pre-existing bundles without the field still validate unchanged.
"""

from __future__ import annotations

import json as _json

import pytest
from pydantic import ValidationError

from kgspin_interface.bundle import Bundle
from kgspin_interface.version import SCHEMA_V2


def test_type_vote_weights_default_is_empty_dict() -> None:
    """Additive-change invariant: bundles authored before the field receive
    an empty dict by default. No runtime behavior change — kgspin-core
    falls back to its built-in weight defaults."""
    bundle = Bundle(bundle_schema_version=SCHEMA_V2, domain="synthetic", version="v0")
    assert bundle.type_vote_weights == {}


def test_type_vote_weights_populated_round_trips() -> None:
    """Populated weights survive a ``model_dump`` → ``model_validate``
    round trip — the bundle.json serialization path."""
    weights = {"COMPANY": 1.0, "PERSON": 0.8}
    bundle = Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain="synthetic",
        version="v0",
        type_vote_weights=weights,
    )
    assert bundle.type_vote_weights == weights

    dumped = bundle.model_dump()
    assert dumped["type_vote_weights"] == weights

    reconstructed = Bundle.model_validate(dumped)
    assert reconstructed.type_vote_weights == weights

    json_str = bundle.model_dump_json()
    json_dict = _json.loads(json_str)
    assert json_dict["type_vote_weights"] == weights

    reconstructed_from_json = Bundle.model_validate(json_dict)
    assert reconstructed_from_json.type_vote_weights == weights


def test_type_vote_weights_rejects_non_dict_input() -> None:
    """Schema-strict typing — non-dict input raises ValidationError."""
    with pytest.raises(ValidationError):
        Bundle(
            bundle_schema_version=SCHEMA_V2,
            domain="synthetic",
            version="v0",
            type_vote_weights=["COMPANY", "PERSON"],  # type: ignore[arg-type]
        )


def test_type_vote_weights_rejects_non_float_values() -> None:
    """Schema-strict typing — non-numeric values raise ValidationError.
    Pydantic permits int → float coercion; this test guards against
    string-typed weights, which would silently break consumers."""
    with pytest.raises(ValidationError):
        Bundle(
            bundle_schema_version=SCHEMA_V2,
            domain="synthetic",
            version="v0",
            type_vote_weights={"COMPANY": "high"},  # type: ignore[dict-item]
        )


def test_type_vote_weights_forward_compat_unknown_type_names() -> None:
    """The dict is OPEN — domain authors may declare type names that do
    not exist in kgspin-core's hardcoded knowledge today (e.g., a
    domain-author-only ``"FUTURE_TYPE"``). kgspin-core's consumer
    ignores type names not present in the entity hierarchy; this layer
    does not enumerate the accepted keys.

    Pattern, not enumeration: the bundle-local domain-coupled
    posture means the schema MUST NOT hardcode financial type names."""
    weights = {
        "COMPANY": 1.0,
        "CORPORATE_LEADER": 0.4,
        "FUTURE_TYPE": 0.5,
        "SOME_DOMAIN_SPECIFIC_TYPE": 0.7,
    }
    bundle = Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain="synthetic",
        version="v0",
        type_vote_weights=weights,
    )
    assert bundle.type_vote_weights == weights


def test_type_vote_weights_is_in_model_fields() -> None:
    """Schema-contract trip-wire: the field MUST appear on
    ``Bundle.model_fields``. Companion to the kgspin-core
    consumer (which reads ``bundle.type_vote_weights``) and the
    kgspin-blueprint propagation pass."""
    assert "type_vote_weights" in Bundle.model_fields


def test_type_vote_weights_legacy_bundle_validates_unchanged() -> None:
    """A legacy bundle JSON (no ``type_vote_weights`` key) MUST still
    validate. Back-compat invariant for the additive change — paired
    with Bundle's ``extra="forbid"`` posture, the
    Field(default_factory=dict) is what makes this work."""
    legacy_dict = {
        "bundle_schema_version": SCHEMA_V2,
        "domain": "synthetic",
        "version": "v0",
        # No type_vote_weights key.
    }
    bundle = Bundle.model_validate(legacy_dict)
    assert bundle.type_vote_weights == {}


def test_type_vote_weights_int_values_coerced_to_float() -> None:
    """Pydantic permits int → float coercion for ``dict[str, float]``.
    YAML authors who write ``COMPANY: 1`` (no decimal) get the same
    result as ``COMPANY: 1.0``. This is intentional — the value space
    is float, but YAML's lossy int-vs-float distinction shouldn't
    require domain authors to remember decimal points."""
    bundle = Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain="synthetic",
        version="v0",
        type_vote_weights={"COMPANY": 1, "PERSON": 0.8},  # type: ignore[dict-item]
    )
    assert bundle.type_vote_weights["COMPANY"] == 1.0
    assert isinstance(bundle.type_vote_weights["COMPANY"], float)
