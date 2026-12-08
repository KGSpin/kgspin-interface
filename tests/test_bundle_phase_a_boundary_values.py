"""Parameterized boundary-value test suite.

For every Bundle field carrying ``Field(ge=A, le=B)`` (or ``Field(ge=A)``
without an upper bound, or ``Literal[...]``), this module asserts:

- ``A`` (lower bound) is accepted.
- ``B`` (upper bound) is accepted.
- ``A − ε`` is rejected with ``ValidationError`` whose message names the field.
- ``B + ε`` is rejected with ``ValidationError`` whose message names the field.

For ``Field(ge=N)`` only (no upper bound), the upper-accept and
above-upper-reject cases are replaced with a single "unbounded-above"
assertion that a large legitimate value is accepted.

For ``Literal[...]``-bounded fields, every Literal value is asserted
accepted; one out-of-set value is asserted rejected.

The fixture below (``BOUNDARY_VALUE_CASES``) is the canonical enumeration.
A cardinality assertion at the bottom of the module fails CI if a new
``Field(ge=, le=)`` field is added to ``Bundle`` without a corresponding
row here — preventing range-constraint coverage drift.
"""

from __future__ import annotations

from typing import Any, get_origin

import pytest
from pydantic import ValidationError

from kgspin_interface.bundle import Bundle
from kgspin_interface.version import SCHEMA_V2

_REQUIRED_FIELDS: dict[str, Any] = {"bundle_schema_version": SCHEMA_V2, "domain": "test-domain", "version": "v0"}


def _make(**overrides: Any) -> Bundle:
    """Construct a Bundle with the required identifying fields + overrides."""
    return Bundle(**(_REQUIRED_FIELDS | overrides))


# =============================================================================
# Bounded numeric fields — (lower, upper) inclusive bounds
# =============================================================================
#
# Each row is (field_name, lower_bound, upper_bound, kind):
#   - kind="float"  → Field(ge=lower, le=upper)
#   - kind="int"    → Field(ge=lower, le=upper)
#   - kind="float_lower_only" → Field(ge=lower); upper is the
#     "large legitimate value" used for unbounded-above assertion.

# Original Bundle fields with bounds (preserved verbatim).
_PRE_PHASE_A_BOUNDED: list[tuple[str, float, float, str]] = [
    ("entity_confidence_floor", 0.0, 1.0, "float"),
    ("min_entity_length", 1, 20, "int"),
]

# Flat-field promotion bounded fields. Cluster names match the matrix sections in
# `extraction-arg-matrix.md` and the section comments in `bundle.py` line-for-line.
_PHASE_A_BOUNDED: list[tuple[str, float, float, str]] = [
    # NLI rescore (matrix §1.1)
    ("nli_rescore_threshold", 0.0, 1.0, "float"),
    ("nli_entailment_min", 0.0, 1.0, "float"),
    # GLiREL head (matrix §1.2)
    ("glirel_threshold", 0.0, 1.0, "float"),
    ("glirel_top_k", 1, 20, "int"),
    # Pairwise head (matrix §1.4)
    ("pairwise_threshold", 0.0, 1.0, "float"),
    ("pairwise_top_k", 1, 20, "int"),
    ("pairwise_jaccard_threshold", 0.0, 1.0, "float"),
    # Hybrid search (matrix §1.5)
    ("semantic_threshold", 0.0, 1.0, "float"),
    # Discovery / Recall (matrix §1.6)
    ("discovery_verb_threshold", 0.0, 1.0, "float"),
    ("discovery_entropy_min_confidence", 0.0, 1.0, "float"),
    ("fingerprint_singleton_min_confidence", 0.0, 1.0, "float"),
    ("discovery_rapid_confidence_floor", 0.0, 1.0, "float"),
    # Tuning knobs — Bucket-2 canonical (matrix §1.9)
    ("confidence_threshold", 0.0, 1.0, "float"),
    ("q_head_threshold", 0.0, 1.0, "float"),
    # Fan-out optionals (matrix §1.16)
    ("fan_out_top_k", 1, 20, "int"),
    ("fan_out_confidence_floor", 0.0, 1.0, "float"),
    ("fan_out_promotion_top_k", 1, 20, "int"),
    ("fan_out_promotion_min_prior", 0.0, 1.0, "float"),
    ("fan_out_type_compat_dominant_ratio", 0.0, 1_000_000.0, "float_lower_only"),
    ("fan_out_max_candidates_per_role", 1, 20, "int"),
    # Orchestrator batch size for per-anchor windows. ge=1, le=128 chosen to safely span the
    # expected 8–32 throughput range with headroom for future bursts.
    ("fan_out_anchor_batch_size", 1, 128, "int"),
    # Type-prior weights (matrix §1.6/§1.9)
    ("gliner_type_prior_weight", 0.0, 1.0, "float"),
    ("spacy_type_prior_weight", 0.0, 1.0, "float"),
    ("keyword_type_prior_weight", 0.0, 1.0, "float"),
    # Other tunables (matrix §1.10/§1.11)
    ("entity_index_threshold", 0.0, 1.0, "float"),
]

# 3 bounded fields added by the 15-field schema-recon promotion pass.
# Same shape as the flat-field rubric above.
_SCHEMA_RECON_BOUNDED: list[tuple[str, float, float, str]] = [
    ("anchor_singleton_min_confidence", 0.0, 1.0, "float"),
    ("cross_chunk_singleton_min_confidence", 0.0, 1.0, "float"),
    ("cross_chunk_adjacency_window", 1, 20, "int"),
]

# Superposition restoration — 3 superposition threshold
# fields promoted from declared-but-ghost (T2-δ) to first-class typed
# fields. Note `superposition_entropy_threshold` is `float_lower_only`
# (ge=0.0, NO le): it is a Shannon entropy in bits, not a probability,
# so the default 1.5 itself exceeds 1.0 — see the bundle.py field
# comment. The "upper" column for that row is the large legitimate
# value the unbounded-above assertion accepts.
_SUPERPOSITION_BOUNDED: list[tuple[str, float, float, str]] = [
    ("superposition_entropy_threshold", 0.0, 1000.0, "float_lower_only"),
    ("superposition_pool_cap", 1, 100, "int"),
    ("superposition_min_confidence", 0.0, 1.0, "float"),
    # Parity mirror of the engine dataclass'
    # unknown_type_credibility_threshold.
    ("unknown_type_credibility_threshold", 0.0, 1.0, "float"),
]

# Contract-integrity bounds — EMPTY since the native-bundle cutover
# (0.42.0). Its two entries bounded
# `discovery_singleton_min_confidence` and `gazetteer_confidence`, both among
# the nineteen mirrors of a deleted engine dataclass that no domain schema
# declares. The list stays, empty, rather than the concatenation below losing a
# named lane: a future change restoring one of these fields would have to say
# which lane it belongs in.
_CONTRACT_INTEGRITY_BOUNDED: list[tuple[str, float, float, str]] = []

# The one bounded field among the
# 11 engine-dataclass parity mirrors. A token count, ge=1 with no upper
# (a long-document bundle may legitimately raise the floor), so it takes
# the lower-only lane; the "upper" column is the large legitimate value
# the unbounded-above assertion accepts.
_R1_PARITY_BOUNDED: list[tuple[str, float, float, str]] = [
    ("span_shape_filter_min_tokens", 1, 1_000_000, "float_lower_only"),
]

BOUNDARY_VALUE_CASES: list[tuple[str, float, float, str]] = (
    _PRE_PHASE_A_BOUNDED
    + _PHASE_A_BOUNDED
    + _SCHEMA_RECON_BOUNDED
    + _SUPERPOSITION_BOUNDED
    + _CONTRACT_INTEGRITY_BOUNDED
    + _R1_PARITY_BOUNDED
)


# =============================================================================
# Literal-bounded fields — (field_name, accepted_values, rejected_value)
# =============================================================================

LITERAL_VALUE_CASES: list[tuple[str, tuple[str, ...], str]] = [
    (
        "hybrid_search_mode",
        ("hybrid", "lexical_only", "semantic_only"),
        "fuzzy_only",
    ),
    (
        "fan_out_entity_mode",
        (
            "greedy",
            "gliner",
            "spacy",
            "greedy+gliner",
            "greedy+spacy",
            "gliner+spacy",
        ),
        "ensemble",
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
    bundle = _make(**{field_name: lower})
    assert getattr(bundle, field_name) == lower


@pytest.mark.parametrize(
    ("field_name", "lower", "upper", "kind"),
    [row for row in BOUNDARY_VALUE_CASES if row[3] != "float_lower_only"],
    ids=[
        row[0] for row in BOUNDARY_VALUE_CASES if row[3] != "float_lower_only"
    ],
)
def test_upper_boundary_is_accepted(
    field_name: str, lower: float, upper: float, kind: str
) -> None:
    bundle = _make(**{field_name: upper})
    assert getattr(bundle, field_name) == upper


@pytest.mark.parametrize(
    ("field_name", "lower", "upper", "kind"),
    BOUNDARY_VALUE_CASES,
    ids=[row[0] for row in BOUNDARY_VALUE_CASES],
)
def test_below_lower_bound_is_rejected(
    field_name: str, lower: float, upper: float, kind: str
) -> None:
    epsilon = 1 if kind == "int" else 0.0001
    out_of_range = (
        lower - epsilon if kind != "int" else int(lower) - 1
    )
    with pytest.raises(ValidationError) as exc_info:
        _make(**{field_name: out_of_range})
    assert field_name in str(exc_info.value)


@pytest.mark.parametrize(
    ("field_name", "lower", "upper", "kind"),
    [row for row in BOUNDARY_VALUE_CASES if row[3] != "float_lower_only"],
    ids=[
        row[0] for row in BOUNDARY_VALUE_CASES if row[3] != "float_lower_only"
    ],
)
def test_above_upper_bound_is_rejected(
    field_name: str, lower: float, upper: float, kind: str
) -> None:
    epsilon = 1 if kind == "int" else 0.0001
    out_of_range = (
        upper + epsilon if kind != "int" else int(upper) + 1
    )
    with pytest.raises(ValidationError) as exc_info:
        _make(**{field_name: out_of_range})
    assert field_name in str(exc_info.value)


@pytest.mark.parametrize(
    ("field_name", "lower", "upper", "kind"),
    [row for row in BOUNDARY_VALUE_CASES if row[3] == "float_lower_only"],
    ids=[
        row[0] for row in BOUNDARY_VALUE_CASES if row[3] == "float_lower_only"
    ],
)
def test_unbounded_above_accepts_large_value(
    field_name: str, lower: float, upper: float, kind: str
) -> None:
    """For Field(ge=N) only (no upper), assert a large legitimate value is
    accepted — confirms the constraint is one-sided as documented."""
    bundle = _make(**{field_name: upper})
    assert getattr(bundle, field_name) == upper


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
        bundle = _make(**{field_name: value})
        assert getattr(bundle, field_name) == value


@pytest.mark.parametrize(
    ("field_name", "accepted_values", "rejected_value"),
    LITERAL_VALUE_CASES,
    ids=[row[0] for row in LITERAL_VALUE_CASES],
)
def test_literal_rejects_out_of_set_value(
    field_name: str, accepted_values: tuple[str, ...], rejected_value: str
) -> None:
    with pytest.raises(ValidationError) as exc_info:
        _make(**{field_name: rejected_value})
    assert field_name in str(exc_info.value)


# =============================================================================
# Tests — heuristic weight vectors (per-entry [0, 1] via field_validator)
# =============================================================================


def test_heuristic_distance_weights_accepts_unit_interval_entries() -> None:
    bundle = _make(heuristic_distance_weights=(0.0, 0.5, 1.0))
    assert bundle.heuristic_distance_weights == (0.0, 0.5, 1.0)


def test_heuristic_distance_weights_rejects_below_zero() -> None:
    with pytest.raises(ValidationError) as exc_info:
        _make(heuristic_distance_weights=(0.0, -0.1, 1.0))
    assert "heuristic_distance_weights" in str(exc_info.value)


def test_heuristic_distance_weights_rejects_above_one() -> None:
    with pytest.raises(ValidationError) as exc_info:
        _make(heuristic_distance_weights=(0.5, 1.5))
    assert "heuristic_distance_weights" in str(exc_info.value)


def test_heuristic_scoring_weights_accepts_unit_interval_entries() -> None:
    bundle = _make(
        heuristic_scoring_weights={"baseline": 0.0, "verb": 0.5, "jaccard": 1.0}
    )
    assert bundle.heuristic_scoring_weights == {
        "baseline": 0.0,
        "verb": 0.5,
        "jaccard": 1.0,
    }


def test_heuristic_scoring_weights_rejects_below_zero() -> None:
    with pytest.raises(ValidationError) as exc_info:
        _make(heuristic_scoring_weights={"baseline": -0.1})
    assert "heuristic_scoring_weights" in str(exc_info.value)


def test_heuristic_scoring_weights_rejects_above_one() -> None:
    with pytest.raises(ValidationError) as exc_info:
        _make(heuristic_scoring_weights={"baseline": 1.5})
    assert "heuristic_scoring_weights" in str(exc_info.value)


# =============================================================================
# Cardinality assertion — fail CI on coverage drift
# =============================================================================


def _bounded_field_names_in_model() -> set[str]:
    """Inspect ``Bundle.model_fields`` and return the names of all fields
    declared with ``ge=...`` / ``le=...`` constraints (Pydantic v2 surfaces
    these as metadata entries on each FieldInfo). Optional[T] fields with
    bounds are detected via ``Annotated`` metadata on their inner type when
    Pydantic preserves it; the wrapper function below scans both the
    field-level and the constraint-list metadata."""
    bounded: set[str] = set()
    for name, info in Bundle.model_fields.items():
        if any(
            type(meta).__name__ in {"Ge", "Le", "Gt", "Lt"}
            for meta in info.metadata
        ):
            bounded.add(name)
    return bounded


def _literal_field_names_in_model() -> set[str]:
    """Return the names of all Bundle fields whose annotation is a
    ``Literal[...]`` type."""
    literals: set[str] = set()
    for name, info in Bundle.model_fields.items():
        annotation = info.annotation
        if get_origin(annotation) is None:
            continue
        # `Literal[...]` shows up via typing.Literal — its origin is the
        # Literal special form; the args are the accepted values.
        try:
            from typing import Literal as _Lit
            if get_origin(annotation) is _Lit:
                literals.add(name)
        except ImportError:
            pass
        # Pydantic-internal: annotation may be wrapped; check via repr.
        if "Literal" in repr(annotation):
            literals.add(name)
    return literals


def test_boundary_value_cases_covers_every_bounded_field() -> None:
    """Cardinality assertion: ``BOUNDARY_VALUE_CASES`` MUST enumerate
    every Bundle field with a ge/le constraint. Adding a new bounded field
    without a corresponding row here fails this test — preventing
    range-constraint coverage drift."""
    enumerated = {row[0] for row in BOUNDARY_VALUE_CASES}
    in_model = _bounded_field_names_in_model()
    missing_from_fixture = in_model - enumerated
    extra_in_fixture = enumerated - in_model
    assert not missing_from_fixture, (
        "Bundle has bounded fields not enumerated in BOUNDARY_VALUE_CASES: "
        f"{sorted(missing_from_fixture)}. Add a row for each."
    )
    assert not extra_in_fixture, (
        "BOUNDARY_VALUE_CASES enumerates fields that are no longer bounded "
        f"on Bundle: {sorted(extra_in_fixture)}. Remove the stale rows."
    )


def test_literal_value_cases_covers_every_literal_field() -> None:
    """Cardinality assertion: ``LITERAL_VALUE_CASES`` MUST enumerate every
    Bundle field whose annotation is ``Literal[...]``. Adding a new
    Literal-bounded field without a corresponding row fails this test."""
    enumerated = {row[0] for row in LITERAL_VALUE_CASES}
    in_model = _literal_field_names_in_model()
    missing = in_model - enumerated
    extra = enumerated - in_model
    assert not missing, (
        "Bundle has Literal-bounded fields not enumerated in "
        f"LITERAL_VALUE_CASES: {sorted(missing)}."
    )
    assert not extra, (
        "LITERAL_VALUE_CASES enumerates fields that are no longer "
        f"Literal-bounded: {sorted(extra)}."
    )
