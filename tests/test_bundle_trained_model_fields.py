"""Bundle — trained-pipeline ModelReference fields.

Tests for ``ModelReference`` and the three optional ``Bundle`` slots
(``entity_recognition_model`` / ``relationship_extraction_model`` /
``quality_assessment_model``).

The contract these tests lock:

- ``ModelReference`` is a frozen, ``extra="forbid"`` pydantic model with
  exactly two fields: ``ref: str (min_length=1)`` and
  ``invoker: Literal["phi_adapter"]``.
- Bundles authored before these fields validate unchanged (back-compat).
- Populated bundles round-trip through ``model_dump_json`` /
  ``model_validate_json`` lossless on all three slots.
- ``ModelReference`` is re-exported at the package root.
- The closed-set invoker Literal is locked here as a trip-wire — when a
  future release adds an invoker, this test fails and forces author to
  update assertion + minor bump in tandem.
"""

from __future__ import annotations

from typing import get_args

import pytest
from pydantic import ValidationError

from kgspin_interface.bundle import Bundle, ModelReference
from kgspin_interface.version import SCHEMA_V2

_VALID_REF = "domain_models/financial/entity-recognition/v0.4.0"


def test_bundle_without_model_fields_validates() -> None:
    """Back-compat: a Bundle constructed without any of the new model
    fields validates cleanly; all three attributes default to None."""
    bundle = Bundle(bundle_schema_version=SCHEMA_V2, domain="x", version="v0")
    assert bundle.entity_recognition_model is None
    assert bundle.relationship_extraction_model is None
    assert bundle.quality_assessment_model is None


def test_bundle_with_entity_recognition_model_validates() -> None:
    """Populating only ``entity_recognition_model`` succeeds; the other
    two slots remain None."""
    ref = ModelReference(ref=_VALID_REF, invoker="phi_adapter")
    bundle = Bundle(bundle_schema_version=SCHEMA_V2, domain="financial", version="v0", entity_recognition_model=ref)
    assert bundle.entity_recognition_model == ref
    assert bundle.relationship_extraction_model is None
    assert bundle.quality_assessment_model is None


def test_bundle_with_all_three_model_fields_validates() -> None:
    """All three slots can be populated simultaneously and round-trip
    through ``model_dump`` lossless."""
    er = ModelReference(ref=_VALID_REF, invoker="phi_adapter")
    re = ModelReference(
        ref="domain_models/financial/relationship-extraction/v0.1.0",
        invoker="phi_adapter",
    )
    qa = ModelReference(
        ref="domain_models/financial/quality-assessment/v0.1.0",
        invoker="phi_adapter",
    )
    bundle = Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain="financial",
        version="v0",
        entity_recognition_model=er,
        relationship_extraction_model=re,
        quality_assessment_model=qa,
    )
    rebuilt = Bundle(**bundle.model_dump())
    assert rebuilt.entity_recognition_model == er
    assert rebuilt.relationship_extraction_model == re
    assert rebuilt.quality_assessment_model == qa


def test_model_reference_rejects_unknown_invoker() -> None:
    """The ``invoker`` Literal rejects values outside the closed set."""
    with pytest.raises(ValidationError):
        ModelReference(ref=_VALID_REF, invoker="not_a_real_invoker")


def test_model_reference_rejects_missing_ref() -> None:
    """``ref`` is required."""
    with pytest.raises(ValidationError):
        ModelReference(invoker="phi_adapter")  # type: ignore[call-arg]


def test_model_reference_rejects_missing_invoker() -> None:
    """``invoker`` is required."""
    with pytest.raises(ValidationError):
        ModelReference(ref=_VALID_REF)  # type: ignore[call-arg]


def test_model_reference_rejects_empty_ref() -> None:
    """``min_length=1`` blocks empty ``ref``."""
    with pytest.raises(ValidationError):
        ModelReference(ref="", invoker="phi_adapter")


def test_model_reference_rejects_extra_fields() -> None:
    """``extra="forbid"`` blocks shadow-key drift."""
    with pytest.raises(ValidationError):
        ModelReference(  # type: ignore[call-arg]
            ref=_VALID_REF,
            invoker="phi_adapter",
            shadow="bad",
        )


def test_model_reference_round_trip_json() -> None:
    """``model_dump`` produces the canonical two-key dict; rebuild is
    identical."""
    ref = ModelReference(ref=_VALID_REF, invoker="phi_adapter")
    dump = ref.model_dump()
    assert dump == {"ref": _VALID_REF, "invoker": "phi_adapter"}
    rebuilt = ModelReference(**dump)
    assert rebuilt == ref


def test_bundle_with_model_fields_round_trips_through_json() -> None:
    """The frozen + extra-forbid combination on ``ModelReference`` and
    ``Bundle`` is the contract that lets blueprint's compiled
    ``bundle.json`` flow through this layer cleanly. Locking the
    JSON round-trip equality is the load-bearing assertion."""
    er = ModelReference(ref=_VALID_REF, invoker="phi_adapter")
    re = ModelReference(
        ref="domain_models/financial/relationship-extraction/v0.1.0",
        invoker="phi_adapter",
    )
    qa = ModelReference(
        ref="domain_models/financial/quality-assessment/v0.1.0",
        invoker="phi_adapter",
    )
    bundle = Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain="financial",
        version="v0",
        entity_recognition_model=er,
        relationship_extraction_model=re,
        quality_assessment_model=qa,
    )
    rehydrated = Bundle.model_validate_json(bundle.model_dump_json())
    assert rehydrated == bundle


def test_bundle_with_invalid_inner_model_field_propagates_error() -> None:
    """When a Bundle is built with a dict-shaped ModelReference whose
    ``invoker`` is invalid, pydantic's error list MUST navigate the
    failing path (entity_recognition_model -> invoker). Bare
    ``pytest.raises(ValidationError)`` is "Test Theater"; consumers
    (blueprint compiler error reporting, admin registry write
    failures) depend on the path being navigable."""
    with pytest.raises(ValidationError) as exc_info:
        Bundle(
            bundle_schema_version=SCHEMA_V2,
            domain="x",
            version="v0",
            entity_recognition_model={
                "ref": _VALID_REF,
                "invoker": "not_real",
            },
        )
    errors = exc_info.value.errors()
    matching = [
        err
        for err in errors
        if "entity_recognition_model" in err["loc"] and "invoker" in err["loc"]
    ]
    assert matching, (
        f"Expected an error with loc containing both "
        f"'entity_recognition_model' and 'invoker'; got: {errors}"
    )


def test_package_root_export() -> None:
    """``from kgspin_interface import ModelReference`` resolves to the
    same class as ``kgspin_interface.bundle.ModelReference``."""
    from kgspin_interface import ModelReference as RootModelReference
    from kgspin_interface.bundle import ModelReference as BundleModelReference

    assert RootModelReference is BundleModelReference


def test_invoker_literal_closed_set() -> None:
    """Trip-wire: when a future release adds (e.g.) ``flash_invoker``,
    this test fails and forces the author to update both this
    assertion and the package minor bump in tandem. Locks the
    closed-set contract."""
    invoker_field = ModelReference.model_fields["invoker"]
    accepted = set(get_args(invoker_field.annotation))
    assert accepted == {"phi_adapter"}, (
        f"ModelReference.invoker accepted set drifted: {accepted}. "
        "Adding an invoker is an additive minor bump in kgspin-interface; "
        "update this assertion and the version constants in tandem."
    )
