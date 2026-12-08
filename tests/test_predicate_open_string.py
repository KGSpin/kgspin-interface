"""Contract tests for the OPEN-STRING `predicate` wire field, and for the
`ExtractionMethod` StrEnum that still lives in this layer.

History. This file was ``test_predicate_enum.py`` and pinned a closed
``Predicate`` StrEnum. That enum was DELETED in 0.32.0: a predicate is a
bundle-declared domain VALUE, and this repo is the corpus-agnostic contract
layer, so freezing any bundle's relationship vocabulary here was a domain
leak.

What the tests below now pin:

1. The wire format is UNCHANGED — a bare string ("acquired"), never an
   enum repr. This was the original requirement and it still holds.
2. The field is OPEN — a predicate from any bundle's vocabulary, including
   one this repo has never heard of, constructs and round-trips. This is
   the deliberate contract change; a regression to closed-vocabulary
   validation here would re-introduce the leak.
3. `ExtractionMethod` is NOT affected — it enumerates kgspin-core's own
   extraction machinery (an engine-internal vocabulary this layer does
   own), not a corpus's relationships.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

import kgspin_interface
from kgspin_interface import (
    ExtractionMethod,
    FetcherContext,
    TruePositive,
)
from kgspin_interface.hashing import sha256_hex


def _ctx() -> FetcherContext:
    return FetcherContext(
        domain="test-domain",
        entity_key="ACME",
        fetch_timestamp=datetime(2026, 5, 27, 20, 30, 0, tzinfo=UTC),
    )


def _tp(predicate: str) -> TruePositive:
    return TruePositive(
        subject="ACME",
        subject_type="TYPE_A",
        predicate=predicate,
        object="WIDGET",
        object_type="TYPE_A",
        source_url="https://example.invalid/doc",
        source_snippet="ACME acquired WIDGET in 2024.",
        fetch_context_hash=sha256_hex(_ctx()),
    )


# --- The enum is gone -------------------------------------------------------


def test_predicate_enum_is_not_exported() -> None:
    """`Predicate` must not be importable from the package root — a
    consumer that still does ``from kgspin_interface import Predicate``
    should fail loudly at import time, not silently pick up a shim."""
    assert not hasattr(kgspin_interface, "Predicate")
    assert "Predicate" not in kgspin_interface.__all__


def test_predicate_module_is_deleted() -> None:
    """The module itself is gone, not merely de-exported."""
    with pytest.raises(ModuleNotFoundError):
        __import__("kgspin_interface.predicate")


def test_true_positive_predicate_field_is_plain_str() -> None:
    """Static-analysis signal: the annotation is bare ``str``, so no
    consumer can rebind it to a closed vocabulary by accident."""
    assert TruePositive.model_fields["predicate"].annotation is str


# --- Open-string contract ---------------------------------------------------


@pytest.mark.parametrize(
    "predicate",
    [
        # Predicates that were enum members before 0.32.0 — these must
        # keep working byte-for-byte.
        "acquired",
        "competes_with",
        "divested",
        "holds_position_at",
        "is_subsidiary_of",
        "leads",
        "located_in",
        "offers",
        "owns",
        "partners_with",
        # Predicates that were NEVER in the enum. Before 0.32.0 each of
        # these raised ValidationError; accepting them IS the 0.32.0
        # contract change — a bundle owns its own relationship vocabulary.
        "influences",
        "co_authored_with",
        "binds_to",
        "regulates",
        "partnered_with",  # the bidirectional variant the enum rejected
    ],
)
def test_true_positive_accepts_any_bundle_declared_predicate(
    predicate: str,
) -> None:
    tp = _tp(predicate)
    assert tp.predicate == predicate
    assert isinstance(tp.predicate, str)


def test_true_positive_no_longer_rejects_out_of_vocabulary_predicate() -> None:
    """Explicit inverse of the deleted
    ``test_true_positive_rejects_invalid_predicate_string``.

    Named so the behavior change is greppable: validation of predicate
    vocabulary moved OUT of this layer to the bundle that declares it.
    """
    tp = _tp("a_predicate_this_repo_has_never_heard_of")
    assert tp.predicate == "a_predicate_this_repo_has_never_heard_of"


def test_true_positive_still_rejects_non_string_predicate() -> None:
    """Open ≠ untyped. The field is still a ``str`` — an int or None is
    still a validation error."""
    with pytest.raises(ValidationError):
        TruePositive(
            subject="ACME",
            subject_type="TYPE_A",
            predicate=None,  # type: ignore[arg-type]
            object="WIDGET",
            object_type="TYPE_A",
            source_url="https://example.invalid/doc",
            source_snippet="...",
            fetch_context_hash=sha256_hex(_ctx()),
        )


# --- Wire format (unchanged) ------------------------------------------------


def test_true_positive_model_dump_emits_bare_string() -> None:
    dumped = _tp("acquired").model_dump()
    assert dumped["predicate"] == "acquired"
    assert "Predicate" not in str(dumped["predicate"])


def test_true_positive_model_dump_json_emits_bare_string() -> None:
    payload = json.loads(_tp("acquired").model_dump_json())
    assert payload["predicate"] == "acquired"


def test_true_positive_json_round_trips_an_unknown_predicate() -> None:
    """The full wire cycle for a predicate this layer does not know:
    construct → JSON → re-validate, value intact."""
    original = _tp("influences")
    rebuilt = TruePositive.model_validate_json(original.model_dump_json())
    assert rebuilt.predicate == "influences"
    assert rebuilt == original


def test_bare_predicate_string_survives_json_dumps() -> None:
    """The comparison idiom downstream code relies on
    (``record["predicate"] == "acquired"``) needs no enum to hold."""
    record = {"predicate": _tp("acquired").predicate}
    assert json.dumps(record) == '{"predicate": "acquired"}'


# --- Invariants that must NOT have moved ------------------------------------


def test_true_positive_still_rejects_extra_fields() -> None:
    """Regression guard — dropping the enum must not loosen
    ``extra='forbid'``."""
    with pytest.raises(ValidationError):
        TruePositive(  # type: ignore[call-arg]
            subject="ACME",
            subject_type="TYPE_A",
            predicate="acquired",
            object="WIDGET",
            object_type="TYPE_A",
            source_url="https://example.invalid/doc",
            source_snippet="...",
            fetch_context_hash=sha256_hex(_ctx()),
            smuggled_field="domain leakage attempt",
        )


def test_true_positive_still_frozen() -> None:
    tp = _tp("acquired")
    with pytest.raises(ValidationError):
        tp.predicate = "offers"  # type: ignore[misc]


def test_true_positive_still_requires_fetch_context_hash() -> None:
    """Provenance stays mandatory."""
    with pytest.raises(ValidationError):
        TruePositive(  # type: ignore[call-arg]
            subject="ACME",
            subject_type="TYPE_A",
            predicate="acquired",
            object="WIDGET",
            object_type="TYPE_A",
            source_url="https://example.invalid/doc",
            source_snippet="...",
        )


# --- ExtractionMethod StrEnum contract (unaffected by 0.32.0) ---------------


def test_extraction_method_str_equality_backcompat() -> None:
    assert ExtractionMethod.SEMANTIC_FINGERPRINT == "semantic_fingerprint"
    assert ExtractionMethod.ANCHOR_HEAD == "anchor_head"
    assert ExtractionMethod.DISCOVERY_HEAD == "discovery_head"
    assert ExtractionMethod.PAIRWISE_GLIREL == "pairwise_glirel"
    assert ExtractionMethod.L_MODULE_RELATIONSHIP_RULE == "l_module_relationship_rule"
    assert ExtractionMethod.FAN_OUT == "fan_out"


def test_extraction_method_json_dumps_emits_bare_string() -> None:
    """Cache JSON must contain
    'semantic_fingerprint', not 'ExtractionMethod.SEMANTIC_FINGERPRINT'."""
    record = {"extraction_method": ExtractionMethod.SEMANTIC_FINGERPRINT}
    assert json.dumps(record) == '{"extraction_method": "semantic_fingerprint"}'


def test_extraction_method_l_module_relationship_rule_present() -> None:
    """This member was added to kgspin-core's enum and later relocated
    here — verify it survived both that
    move and the 0.32.0 Predicate deletion."""
    assert ExtractionMethod("l_module_relationship_rule") is (
        ExtractionMethod.L_MODULE_RELATIONSHIP_RULE
    )


def test_extraction_method_remains_closed() -> None:
    """`ExtractionMethod` is NOT collateral damage of the Predicate
    deletion: it enumerates this cluster's own extraction machinery, an
    engine-internal vocabulary this layer legitimately owns."""
    with pytest.raises(ValueError):
        ExtractionMethod("not_an_extraction_method")
