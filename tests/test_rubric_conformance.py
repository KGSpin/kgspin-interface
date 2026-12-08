"""Portability-rubric conformance tests.

Binding demo-signal (both VPs): the contract must resolve **every**
join primitive to exactly one of Native / Degrade / Reject for **every**
backend row — no "silent" (unmapped) primitives. These tests assert that
property mechanically and generate the matrix the demo captures.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kgspin_interface.join_spec import (
    PRIMITIVE_CAPABILITY,
    REFERENCE_BACKENDS,
    BackendCapabilities,
    Capability,
    JoinPrimitive,
    Resolution,
    build_rubric_matrix,
    required_primitives,
    validate_join_spec_yaml,
    weakest,
)

FIXTURES = Path(__file__).parent / "fixtures" / "join_spec"


def test_every_primitive_maps_to_a_capability():
    # PRIMITIVE_CAPABILITY must be total over JoinPrimitive — otherwise a
    # primitive could resolve "silently".
    for prim in JoinPrimitive:
        assert prim in PRIMITIVE_CAPABILITY
        assert isinstance(PRIMITIVE_CAPABILITY[prim], Capability)


def test_full_matrix_has_no_silent_cells():
    matrix = build_rubric_matrix(REFERENCE_BACKENDS)
    assert set(matrix.keys()) == {b.backend for b in REFERENCE_BACKENDS}
    for backend, row in matrix.items():
        # Every primitive present, every cell a real Resolution.
        assert set(row.keys()) == set(JoinPrimitive), backend
        for prim, res in row.items():
            assert isinstance(res, Resolution), (backend, prim)


def test_all_three_resolutions_appear_in_reference_matrix():
    # The reference backends are chosen to span the resolution space, so
    # the demo matrix is meaningful (not all-Native).
    seen = {
        res
        for row in build_rubric_matrix(REFERENCE_BACKENDS).values()
        for res in row.values()
    }
    assert seen == {Resolution.NATIVE, Resolution.DEGRADE, Resolution.REJECT}


@pytest.mark.parametrize("name", ["ai_datacenter_lens.yaml", "healthcare_lens.yaml"])
def test_per_fixture_matrix_resolves_required_primitives(name):
    spec = validate_join_spec_yaml(FIXTURES / name)
    prims = sorted(required_primitives(spec), key=lambda p: p.value)
    assert prims, "fixture should require at least one primitive"
    matrix = build_rubric_matrix(REFERENCE_BACKENDS, prims)
    for backend, row in matrix.items():
        assert set(row.keys()) == set(prims), backend
        for res in row.values():
            assert isinstance(res, Resolution)


def test_fixtures_require_distinct_primitive_sets():
    # The two lenses are domain-distinct AND shape-distinct: the AI lens
    # uses glob + bidirectional traversal; healthcare does not.
    ai = required_primitives(validate_join_spec_yaml(FIXTURES / "ai_datacenter_lens.yaml"))
    hc = required_primitives(validate_join_spec_yaml(FIXTURES / "healthcare_lens.yaml"))
    assert JoinPrimitive.SEED_GLOB_MATCH in ai
    assert JoinPrimitive.BIDIRECTIONAL_TRAVERSAL in ai
    assert JoinPrimitive.SEED_GLOB_MATCH not in hc
    assert ai != hc


# --- graceful degrade ---


def test_unknown_capability_degrades_to_default_not_crash():
    backend = BackendCapabilities(backend="b", default_resolution=Resolution.REJECT)
    # An unrecognized flag string must NOT raise.
    assert backend.resolve("totally_new_flag_v2") is Resolution.REJECT
    degrader = BackendCapabilities(backend="d", default_resolution=Resolution.DEGRADE)
    assert degrader.resolve("totally_new_flag_v2") is Resolution.DEGRADE


def test_unknown_primitive_degrades_to_default():
    backend = BackendCapabilities(backend="b", default_resolution=Resolution.REJECT)
    assert backend.resolve_primitive("some_future_primitive") is Resolution.REJECT


def test_unmapped_known_capability_uses_default():
    # A capability the descriptor simply didn't list → default (fail-closed).
    backend = BackendCapabilities(
        backend="b",
        resolutions={Capability.ATTRIBUTE_FILTER: Resolution.NATIVE},
        default_resolution=Resolution.REJECT,
    )
    assert backend.resolve(Capability.NATIVE_GRAPH_TRAVERSAL) is Resolution.REJECT
    assert backend.resolve(Capability.ATTRIBUTE_FILTER) is Resolution.NATIVE


# --- weakest-link aggregation ---


def test_weakest_takes_most_degraded():
    assert weakest([Resolution.NATIVE, Resolution.DEGRADE]) is Resolution.DEGRADE
    assert weakest([Resolution.NATIVE, Resolution.REJECT]) is Resolution.REJECT
    assert weakest([Resolution.NATIVE, Resolution.NATIVE]) is Resolution.NATIVE
    # empty → REJECT (fail-closed)
    assert weakest([]) is Resolution.REJECT
