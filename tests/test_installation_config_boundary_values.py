"""InstallationConfig boundary-value parameterized tests.

Mirrors the Bundle pattern (``test_bundle_phase_a_boundary_values.py``).
For every field carrying ``Field(ge=A, le=B)``:

- ``A`` (lower bound) accepted.
- ``B`` (upper bound) accepted.
- ``A − ε`` rejected with ``ValidationError`` whose message names the field.
- ``B + ε`` rejected with ``ValidationError`` whose message names the field.

For ``Literal[...]``-bounded fields, every Literal value is asserted
accepted; one out-of-set value is asserted rejected.

A cardinality assertion at the bottom of the module fails CI if a new
``Field(ge=, le=)`` field is added to ``InstallationConfig`` without a
corresponding row here — preventing range-constraint coverage drift.
"""

from __future__ import annotations

from typing import get_origin

import pytest
from pydantic import ValidationError

from kgspin_interface.installation import InstallationConfig

# =============================================================================
# Bounded numeric fields — (field_name, lower_bound, upper_bound, kind)
# =============================================================================
#
#   - kind="float"  → Field(ge=lower, le=upper) on a float
#   - kind="int"    → Field(ge=lower, le=upper) on an int (or int | None)

BOUNDARY_VALUE_CASES: list[tuple[str, float, float, str]] = [
    ("nli_max_candidates_per_sentence", 1, 512, "int"),
    ("chunking_max_chars", 1000, 200000, "int"),
    ("chunking_overlap", 0.0, 0.5, "float"),
    ("extraction_max_workers", 1, 128, "int"),
    ("fan_out_window_tokens", 1, 131072, "int"),
    ("fan_out_sentence_size_estimate", 1, 10000, "int"),
    ("heuristic_distance_max_chars", 1, 100000, "int"),
]


# =============================================================================
# Literal-bounded fields — (field_name, accepted_values, rejected_value)
# =============================================================================

LITERAL_VALUE_CASES: list[tuple[str, tuple[str, ...], str]] = [
    (
        "chunking_method",
        ("macro_chunk", "sentence_chunk", "fixed_window"),
        "rolling_window",
    ),
]


# =============================================================================
# Tests — boundary cases for ge/le-bounded numeric fields
# =============================================================================


@pytest.mark.parametrize(
    ("field_name", "lower", "upper", "kind"),
    BOUNDARY_VALUE_CASES,
    ids=[row[0] for row in BOUNDARY_VALUE_CASES],
)
def test_lower_boundary_is_accepted(
    field_name: str, lower: float, upper: float, kind: str
) -> None:
    cfg = InstallationConfig(**{field_name: lower})
    assert getattr(cfg, field_name) == lower


@pytest.mark.parametrize(
    ("field_name", "lower", "upper", "kind"),
    BOUNDARY_VALUE_CASES,
    ids=[row[0] for row in BOUNDARY_VALUE_CASES],
)
def test_upper_boundary_is_accepted(
    field_name: str, lower: float, upper: float, kind: str
) -> None:
    cfg = InstallationConfig(**{field_name: upper})
    assert getattr(cfg, field_name) == upper


@pytest.mark.parametrize(
    ("field_name", "lower", "upper", "kind"),
    BOUNDARY_VALUE_CASES,
    ids=[row[0] for row in BOUNDARY_VALUE_CASES],
)
def test_below_lower_bound_is_rejected(
    field_name: str, lower: float, upper: float, kind: str
) -> None:
    epsilon = 1 if kind == "int" else 0.0001
    out_of_range = lower - epsilon if kind != "int" else int(lower) - 1
    with pytest.raises(ValidationError) as exc_info:
        InstallationConfig(**{field_name: out_of_range})
    assert field_name in str(exc_info.value)


@pytest.mark.parametrize(
    ("field_name", "lower", "upper", "kind"),
    BOUNDARY_VALUE_CASES,
    ids=[row[0] for row in BOUNDARY_VALUE_CASES],
)
def test_above_upper_bound_is_rejected(
    field_name: str, lower: float, upper: float, kind: str
) -> None:
    epsilon = 1 if kind == "int" else 0.0001
    out_of_range = upper + epsilon if kind != "int" else int(upper) + 1
    with pytest.raises(ValidationError) as exc_info:
        InstallationConfig(**{field_name: out_of_range})
    assert field_name in str(exc_info.value)


# =============================================================================
# Tests — Literal-bounded fields
# =============================================================================


@pytest.mark.parametrize(
    ("field_name", "accepted_values", "rejected_value"),
    LITERAL_VALUE_CASES,
    ids=[row[0] for row in LITERAL_VALUE_CASES],
)
def test_literal_accepts_every_member(
    field_name: str, accepted_values: tuple[str, ...], rejected_value: str
) -> None:
    for value in accepted_values:
        cfg = InstallationConfig(**{field_name: value})
        assert getattr(cfg, field_name) == value


@pytest.mark.parametrize(
    ("field_name", "accepted_values", "rejected_value"),
    LITERAL_VALUE_CASES,
    ids=[row[0] for row in LITERAL_VALUE_CASES],
)
def test_literal_rejects_out_of_set_value(
    field_name: str, accepted_values: tuple[str, ...], rejected_value: str
) -> None:
    with pytest.raises(ValidationError) as exc_info:
        InstallationConfig(**{field_name: rejected_value})
    assert field_name in str(exc_info.value)


# =============================================================================
# Cardinality assertion — fail CI on coverage drift
# =============================================================================


def _bounded_field_names_in_model() -> set[str]:
    """Return the names of all InstallationConfig fields declared with
    ``ge=…`` / ``le=…`` constraints (Pydantic v2 surfaces these as
    metadata entries on each FieldInfo)."""
    bounded: set[str] = set()
    for name, info in InstallationConfig.model_fields.items():
        if any(
            type(meta).__name__ in {"Ge", "Le", "Gt", "Lt"}
            for meta in info.metadata
        ):
            bounded.add(name)
    return bounded


def _literal_field_names_in_model() -> set[str]:
    """Return the names of all InstallationConfig fields whose annotation
    is a ``Literal[...]`` type."""
    literals: set[str] = set()
    for name, info in InstallationConfig.model_fields.items():
        annotation = info.annotation
        if get_origin(annotation) is None:
            continue
        try:
            from typing import Literal as _Lit
            if get_origin(annotation) is _Lit:
                literals.add(name)
        except ImportError:
            pass
        if "Literal" in repr(annotation):
            literals.add(name)
    return literals


def test_boundary_value_cases_covers_every_bounded_field() -> None:
    """Cardinality assertion: ``BOUNDARY_VALUE_CASES`` MUST enumerate
    every InstallationConfig field with a ge/le constraint. Adding a
    new bounded field without a corresponding row here fails this
    test — preventing range-constraint coverage drift (same rule as the
    Bundle suite)."""
    enumerated = {row[0] for row in BOUNDARY_VALUE_CASES}
    in_model = _bounded_field_names_in_model()
    missing_from_fixture = in_model - enumerated
    extra_in_fixture = enumerated - in_model
    assert not missing_from_fixture, (
        "InstallationConfig has bounded fields not enumerated in "
        f"BOUNDARY_VALUE_CASES: {sorted(missing_from_fixture)}. Add a "
        "row for each."
    )
    assert not extra_in_fixture, (
        "BOUNDARY_VALUE_CASES enumerates fields that are no longer "
        f"bounded on InstallationConfig: {sorted(extra_in_fixture)}. "
        "Remove the stale rows."
    )


def test_literal_value_cases_covers_every_literal_field() -> None:
    """Cardinality assertion: ``LITERAL_VALUE_CASES`` MUST enumerate
    every InstallationConfig field whose annotation is ``Literal[...]``."""
    enumerated = {row[0] for row in LITERAL_VALUE_CASES}
    in_model = _literal_field_names_in_model()
    missing = in_model - enumerated
    extra = enumerated - in_model
    assert not missing, (
        "InstallationConfig has Literal-bounded fields not enumerated "
        f"in LITERAL_VALUE_CASES: {sorted(missing)}."
    )
    assert not extra, (
        "LITERAL_VALUE_CASES enumerates fields that are no longer "
        f"Literal-bounded: {sorted(extra)}."
    )


# =============================================================================
# Optional-int fields — None is accepted alongside the bounds
# =============================================================================

_OPTIONAL_INT_FIELDS = (
    "fan_out_window_tokens",
    "fan_out_sentence_size_estimate",
)


@pytest.mark.parametrize("field_name", _OPTIONAL_INT_FIELDS)
def test_optional_int_field_accepts_none(field_name: str) -> None:
    cfg = InstallationConfig(**{field_name: None})
    assert getattr(cfg, field_name) is None
