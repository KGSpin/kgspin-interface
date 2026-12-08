"""Contract tests for the Join-Spec Pydantic models.

Covers strict-by-default validation, the predicate AST discriminated
union, hop direction / variable-length semantics, the extensible guard
partition, and the AST depth bound.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from kgspin_interface.join_spec import (
    MAX_PREDICATE_DEPTH,
    AndPredicate,
    ComparisonPredicate,
    Guards,
    Hop,
    HopDirection,
    JoinSpec,
    MatchPredicate,
    NotPredicate,
    PredicateDepthExceeded,
    assert_predicate_depth,
    predicate_depth,
)


def _minimal_spec_dict() -> dict:
    return {
        "join_spec_version": "1.0",
        "seed_retrieval": {"entity_type": "thing"},
        "structural_join": {"paths": [{"hops": [{"edge_type": "rel"}]}]},
    }


# --- strict-by-default (extra="forbid") ---


def test_unknown_top_level_key_rejected():
    data = _minimal_spec_dict()
    data["typo_field"] = 1
    with pytest.raises(ValidationError) as ei:
        JoinSpec.model_validate(data)
    assert "Extra inputs are not permitted" in str(ei.value)


def test_unknown_guard_key_rejected_but_extensions_allowed():
    # bare unknown guard key → rejected
    with pytest.raises(ValidationError):
        Guards.model_validate({"fancy_guard": True})
    # same key under the explicit extensions partition → accepted
    g = Guards.model_validate({"extensions": {"fancy_guard": True}})
    assert g.extensions["fancy_guard"] is True
    # vendor_attributes is the other sanctioned partition
    g2 = Guards.model_validate({"vendor_attributes": {"neo4j_hint": "x"}})
    assert g2.vendor_attributes["neo4j_hint"] == "x"


# --- predicate AST discriminated union ---


def test_predicate_union_dispatches_on_op():
    spec = JoinSpec.model_validate(
        {
            "join_spec_version": "1.0",
            "seed_retrieval": {
                "predicate": {
                    "op": "and",
                    "operands": [
                        {"op": "compare", "field": "a", "operator": "eq", "value": 1},
                        {"op": "match", "field": "b", "mode": "glob", "pattern": "x*"},
                        {"op": "not", "operand": {
                            "op": "compare", "field": "c", "operator": "gt", "value": 2}},
                    ],
                }
            },
            "structural_join": {"paths": [{"hops": [{"edge_type": "rel"}]}]},
        }
    )
    pred = spec.seed_retrieval.predicate
    assert isinstance(pred, AndPredicate)
    assert isinstance(pred.operands[0], ComparisonPredicate)
    assert isinstance(pred.operands[1], MatchPredicate)
    assert isinstance(pred.operands[2], NotPredicate)


def test_unknown_predicate_op_rejected():
    with pytest.raises(ValidationError):
        ComparisonPredicate.model_validate(
            {"op": "regex", "field": "x", "operator": "eq", "value": 1}
        )


def test_membership_operator_requires_list():
    with pytest.raises(ValidationError):
        ComparisonPredicate.model_validate(
            {"op": "compare", "field": "x", "operator": "in", "value": "scalar"}
        )
    # scalar operator with a list is also rejected
    with pytest.raises(ValidationError):
        ComparisonPredicate.model_validate(
            {"op": "compare", "field": "x", "operator": "eq", "value": [1, 2]}
        )
    ok = ComparisonPredicate.model_validate(
        {"op": "compare", "field": "x", "operator": "in", "value": [1, 2]}
    )
    assert ok.value == [1, 2]


# --- hop semantics ---


def test_hop_variable_length_detection():
    fixed = Hop(edge_type="rel", min_hops=1, max_hops=1)
    var = Hop(edge_type="rel", min_hops=1, max_hops=3)
    unbounded = Hop(edge_type="rel", min_hops=1, max_hops=None)
    assert fixed.is_variable_length is False
    assert var.is_variable_length is True
    assert unbounded.is_variable_length is True


def test_hop_range_validator():
    with pytest.raises(ValidationError):
        Hop(edge_type="rel", min_hops=3, max_hops=1)


def test_hop_direction_default_outbound():
    assert Hop(edge_type="rel").direction is HopDirection.OUTBOUND


# --- AST depth bound ---


def _nest(n: int) -> dict:
    p: dict = {"op": "compare", "field": "x", "operator": "eq", "value": 1}
    for _ in range(n):
        p = {"op": "not", "operand": p}
    return p


def test_predicate_depth_counts_levels():
    assert predicate_depth({"op": "compare", "field": "x", "operator": "eq", "value": 1}) == 1
    assert predicate_depth(_nest(1)) == 2
    assert predicate_depth(_nest(5)) == 6


def test_predicate_depth_is_iterative_on_huge_input():
    # Far beyond the Python recursion limit — must NOT raise RecursionError.
    deep = _nest(5000)
    depth = predicate_depth(deep)
    assert depth > MAX_PREDICATE_DEPTH


def test_assert_predicate_depth_raises_over_bound():
    assert_predicate_depth(_nest(MAX_PREDICATE_DEPTH - 1))  # at the bound: ok
    with pytest.raises(PredicateDepthExceeded):
        assert_predicate_depth(_nest(MAX_PREDICATE_DEPTH + 1))


def test_model_validator_enforces_depth_on_direct_construction():
    data = _minimal_spec_dict()
    data["seed_retrieval"]["predicate"] = _nest(MAX_PREDICATE_DEPTH + 5)
    with pytest.raises(ValidationError):
        JoinSpec.model_validate(data)
