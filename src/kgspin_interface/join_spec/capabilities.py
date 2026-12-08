"""Backend capability descriptor, engine-adapter Protocol, and the
portability-rubric resolution for the Join-Spec contract.

This module answers a single question for the loom engine: *given a
backend's declared capabilities, how does each portable join primitive
resolve — Native, gracefully Degrade, or explicit Reject?* It never
executes anything; it is the contract-level conformance map.

**Isolation contract (verified by
``tests/test_join_spec_isolation.py`` and the ruff ``banned-api``
rule):** this module imports **only** the standard library, Pydantic,
and ``kgspin_interface`` types. Zero imports from the loom engine, the
demo app, or any implementation package. The engine-adapter
:class:`EngineAdapter` Protocol describes the seam without depending on
either side of it.

**Graceful degrade:** an unrecognized capability flag
never raises. :meth:`BackendCapabilities.resolve` falls back to the
backend's ``default_resolution`` (``REJECT`` — fail-closed) for any
capability it does not explicitly map, so adding a capability to the
registry can never crash an older backend descriptor.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from kgspin_interface.join_spec.models import (
    AndPredicate,
    HopDirection,
    JoinSpec,
    MatchMode,
    MatchPredicate,
    NotPredicate,
    OrPredicate,
)


class Resolution(StrEnum):
    """How a backend resolves a required capability / join primitive.

    Ordered worst-to-best by :data:`_RESOLUTION_RANK` for "weakest link"
    aggregation across a primitive's required capabilities.
    """

    NATIVE = "native"
    DEGRADE = "degrade"
    REJECT = "reject"


# Lower rank == weaker. Aggregating multiple capabilities for one
# primitive takes the weakest (a primitive is only as portable as its
# least-supported requirement).
_RESOLUTION_RANK = {
    Resolution.REJECT: 0,
    Resolution.DEGRADE: 1,
    Resolution.NATIVE: 2,
}


def weakest(resolutions: list[Resolution]) -> Resolution:
    """Return the weakest (most-degraded) of the given resolutions.

    Empty input resolves to ``REJECT`` (fail-closed): a primitive with
    no satisfiable requirement cannot be claimed as supported.
    """
    if not resolutions:
        return Resolution.REJECT
    return min(resolutions, key=lambda r: _RESOLUTION_RANK[r])


class Capability(StrEnum):
    """Extensible registry of backend capability flags.

    Flags are an enum (not magic strings scattered through code) so the
    set is discoverable and type-checked. The registry is *extensible*:
    new members can be added here, and a backend descriptor that does
    not map a new member degrades gracefully to its default resolution
    rather than crashing (see :meth:`BackendCapabilities.resolve`).
    """

    NATIVE_GRAPH_TRAVERSAL = "native_graph_traversal"
    VARIABLE_LENGTH_PATHS = "variable_length_paths"
    DIRECTED_EDGES = "directed_edges"
    BIDIRECTIONAL_TRAVERSAL = "bidirectional_traversal"
    ATTRIBUTE_FILTER = "attribute_filter"
    BOOLEAN_COMPOSITION = "boolean_composition"
    GLOB_MATCH = "glob_match"
    CYCLE_DETECTION = "cycle_detection"
    RESULT_LIMIT = "result_limit"


class JoinPrimitive(StrEnum):
    """The portable primitives a join spec may exercise.

    Each primitive maps to exactly one :class:`Capability` in
    :data:`PRIMITIVE_CAPABILITY`. The portability rubric resolves every
    primitive against every backend row — there are no "silent"
    (unmapped) primitives.
    """

    SEED_ATTRIBUTE_FILTER = "seed_attribute_filter"
    SEED_GLOB_MATCH = "seed_glob_match"
    BOOLEAN_PREDICATE_COMPOSITION = "boolean_predicate_composition"
    FIXED_LENGTH_TRAVERSAL = "fixed_length_traversal"
    VARIABLE_LENGTH_PATH = "variable_length_path"
    DIRECTED_TRAVERSAL = "directed_traversal"
    BIDIRECTIONAL_TRAVERSAL = "bidirectional_traversal"
    CYCLE_GUARD = "cycle_guard"
    RESULT_LIMIT = "result_limit"


# Every primitive resolves through exactly one capability. Keeping this
# total (every JoinPrimitive present) is asserted in the conformance
# test — that is what "no silent primitives" guarantees.
PRIMITIVE_CAPABILITY: dict[JoinPrimitive, Capability] = {
    JoinPrimitive.SEED_ATTRIBUTE_FILTER: Capability.ATTRIBUTE_FILTER,
    JoinPrimitive.SEED_GLOB_MATCH: Capability.GLOB_MATCH,
    JoinPrimitive.BOOLEAN_PREDICATE_COMPOSITION: Capability.BOOLEAN_COMPOSITION,
    JoinPrimitive.FIXED_LENGTH_TRAVERSAL: Capability.NATIVE_GRAPH_TRAVERSAL,
    JoinPrimitive.VARIABLE_LENGTH_PATH: Capability.VARIABLE_LENGTH_PATHS,
    JoinPrimitive.DIRECTED_TRAVERSAL: Capability.DIRECTED_EDGES,
    JoinPrimitive.BIDIRECTIONAL_TRAVERSAL: Capability.BIDIRECTIONAL_TRAVERSAL,
    JoinPrimitive.CYCLE_GUARD: Capability.CYCLE_DETECTION,
    JoinPrimitive.RESULT_LIMIT: Capability.RESULT_LIMIT,
}


class BackendCapabilities(BaseModel):
    """Declarative per-backend capability descriptor.

    ``resolutions`` maps capabilities the backend has an explicit answer
    for; anything absent falls back to ``default_resolution``. The
    default is ``REJECT`` (fail-closed): a backend must *opt in* to
    claiming a capability.
    """

    model_config = ConfigDict(extra="forbid")

    backend: str = Field(min_length=1)
    description: str | None = None
    resolutions: dict[Capability, Resolution] = Field(default_factory=dict)
    default_resolution: Resolution = Resolution.REJECT

    def resolve(self, capability: Capability | str) -> Resolution:
        """Resolve a single capability, degrading gracefully.

        Accepts a :class:`Capability` or a bare string (e.g. a flag from
        a newer contract version this descriptor predates). An
        unrecognized flag returns ``default_resolution`` rather than
        raising — the graceful-degrade contract.
        """
        if not isinstance(capability, Capability):
            try:
                capability = Capability(capability)
            except ValueError:
                # Unknown flag from a newer registry — fail closed, never crash.
                return self.default_resolution
        return self.resolutions.get(capability, self.default_resolution)

    def resolve_primitive(self, primitive: JoinPrimitive | str) -> Resolution:
        """Resolve a join primitive against this backend.

        Unknown primitives degrade to ``default_resolution`` (never a
        ``KeyError``)."""
        if not isinstance(primitive, JoinPrimitive):
            try:
                primitive = JoinPrimitive(primitive)
            except ValueError:
                return self.default_resolution
        capability = PRIMITIVE_CAPABILITY.get(primitive)
        if capability is None:
            return self.default_resolution
        return self.resolve(capability)


@runtime_checkable
class EngineAdapter(Protocol):
    """The seam between the Join-Spec contract and a concrete backend.

    The loom engine implements this Protocol per backend. It is declared
    here, in the contract repo, so both the engine and the contract
    agree on the shape without either importing the other's
    implementation types. Implementations take a :class:`JoinSpec` and a
    backend's :class:`BackendCapabilities`; this contract layer makes no
    assumption about *how* the join executes.
    """

    def capabilities(self) -> BackendCapabilities:
        """Return the static capability descriptor for this backend."""
        ...

    def supports(self, primitive: JoinPrimitive) -> Resolution:
        """Resolve a single join primitive for this backend."""
        ...

    def plan(self, spec: JoinSpec) -> object:
        """Produce an (engine-defined) plan object for ``spec``.

        The return type is intentionally opaque (``object``) — the
        contract layer must not bake in any engine plan structure.
        """
        ...


# ----------------------- required-primitive analysis -----------------


def _predicate_uses(pred: object | None) -> tuple[bool, bool]:
    """Return ``(uses_boolean_composition, uses_glob_match)`` for a
    predicate tree, walked iteratively (no recursion)."""
    if pred is None:
        return (False, False)
    uses_boolean = False
    uses_glob = False
    stack: list[object] = [pred]
    while stack:
        node = stack.pop()
        if isinstance(node, (AndPredicate, OrPredicate)):
            uses_boolean = True
            stack.extend(node.operands)
        elif isinstance(node, NotPredicate):
            uses_boolean = True
            stack.append(node.operand)
        elif isinstance(node, MatchPredicate) and node.mode is MatchMode.GLOB:
            uses_glob = True
    return (uses_boolean, uses_glob)


def required_primitives(spec: JoinSpec) -> set[JoinPrimitive]:
    """Compute the set of join primitives a given spec actually uses.

    Drives the per-fixture portability matrix: the rubric shows how each
    backend resolves the primitives *this* lens requires.
    """
    required: set[JoinPrimitive] = set()

    seed_bool, seed_glob = _predicate_uses(spec.seed_retrieval.predicate)
    if spec.seed_retrieval.predicate is not None:
        required.add(JoinPrimitive.SEED_ATTRIBUTE_FILTER)
    if seed_glob:
        required.add(JoinPrimitive.SEED_GLOB_MATCH)
    if seed_bool:
        required.add(JoinPrimitive.BOOLEAN_PREDICATE_COMPOSITION)

    if spec.seed_retrieval.limit is not None:
        required.add(JoinPrimitive.RESULT_LIMIT)

    for path in spec.structural_join.paths:
        for hop in path.hops:
            if hop.is_variable_length:
                required.add(JoinPrimitive.VARIABLE_LENGTH_PATH)
            else:
                required.add(JoinPrimitive.FIXED_LENGTH_TRAVERSAL)
            if hop.direction is HopDirection.EITHER:
                required.add(JoinPrimitive.BIDIRECTIONAL_TRAVERSAL)
            else:
                required.add(JoinPrimitive.DIRECTED_TRAVERSAL)
        guard_bool, guard_glob = _predicate_uses(path.target_guard)
        if guard_bool:
            required.add(JoinPrimitive.BOOLEAN_PREDICATE_COMPOSITION)
        if guard_glob:
            required.add(JoinPrimitive.SEED_GLOB_MATCH)

    for guards in (spec.seed_retrieval.guards, spec.structural_join.guards):
        if guards.cycle_handling is not None:
            required.add(JoinPrimitive.CYCLE_GUARD)
        if guards.max_results is not None:
            required.add(JoinPrimitive.RESULT_LIMIT)

    return required


# --------------------------- rubric matrix ---------------------------


def build_rubric_matrix(
    backends: list[BackendCapabilities],
    primitives: list[JoinPrimitive] | None = None,
) -> dict[str, dict[JoinPrimitive, Resolution]]:
    """Resolve every ``(backend, primitive)`` cell.

    With ``primitives=None`` the full :class:`JoinPrimitive` set is used.
    Every cell is a concrete :class:`Resolution` — there is no ``None``
    cell, which is the "no silent primitives" guarantee.
    """
    cols = primitives if primitives is not None else list(JoinPrimitive)
    return {
        backend.backend: {prim: backend.resolve_primitive(prim) for prim in cols}
        for backend in backends
    }


# ------------------- reference backend descriptors -------------------
#
# Illustrative capability profiles spanning the resolution space, used
# by the conformance test and the portability-rubric demo. These are
# *descriptors* (data), not backend implementations — they assert no
# behavior and import nothing from any engine. A real deployment
# supplies its own descriptors; these exist so the rubric has concrete
# rows to resolve.

NATIVE_GRAPH_BACKEND = BackendCapabilities(
    backend="native_graph",
    description="Property-graph store with first-class traversal (e.g. a "
    "labeled-property-graph engine).",
    default_resolution=Resolution.REJECT,
    resolutions={
        Capability.NATIVE_GRAPH_TRAVERSAL: Resolution.NATIVE,
        Capability.VARIABLE_LENGTH_PATHS: Resolution.NATIVE,
        Capability.DIRECTED_EDGES: Resolution.NATIVE,
        Capability.BIDIRECTIONAL_TRAVERSAL: Resolution.NATIVE,
        Capability.ATTRIBUTE_FILTER: Resolution.NATIVE,
        Capability.BOOLEAN_COMPOSITION: Resolution.NATIVE,
        Capability.GLOB_MATCH: Resolution.NATIVE,
        Capability.CYCLE_DETECTION: Resolution.NATIVE,
        Capability.RESULT_LIMIT: Resolution.NATIVE,
    },
)

RELATIONAL_RECURSIVE_BACKEND = BackendCapabilities(
    backend="relational_recursive",
    description="Relational store emulating traversal via recursive CTEs; "
    "filtering and limits are native, multi-hop is emulated.",
    default_resolution=Resolution.REJECT,
    resolutions={
        Capability.NATIVE_GRAPH_TRAVERSAL: Resolution.DEGRADE,
        Capability.VARIABLE_LENGTH_PATHS: Resolution.DEGRADE,
        Capability.DIRECTED_EDGES: Resolution.NATIVE,
        Capability.BIDIRECTIONAL_TRAVERSAL: Resolution.DEGRADE,
        Capability.ATTRIBUTE_FILTER: Resolution.NATIVE,
        Capability.BOOLEAN_COMPOSITION: Resolution.NATIVE,
        Capability.GLOB_MATCH: Resolution.NATIVE,
        Capability.CYCLE_DETECTION: Resolution.DEGRADE,
        Capability.RESULT_LIMIT: Resolution.NATIVE,
    },
)

DOCUMENT_STORE_BACKEND = BackendCapabilities(
    backend="document_store",
    description="Document/key-value store: rich attribute filtering, but no "
    "graph traversal of any kind.",
    default_resolution=Resolution.REJECT,
    resolutions={
        Capability.ATTRIBUTE_FILTER: Resolution.NATIVE,
        Capability.BOOLEAN_COMPOSITION: Resolution.NATIVE,
        Capability.GLOB_MATCH: Resolution.DEGRADE,
        Capability.RESULT_LIMIT: Resolution.NATIVE,
        Capability.DIRECTED_EDGES: Resolution.REJECT,
        # traversal / variable-length / bidirectional / cycle fall through
        # to default_resolution = REJECT (graceful, no crash).
    },
)

VECTOR_STORE_BACKEND = BackendCapabilities(
    backend="vector_store",
    description="Vector/similarity index: equality filtering and limits only; "
    "no structural traversal.",
    default_resolution=Resolution.REJECT,
    resolutions={
        Capability.ATTRIBUTE_FILTER: Resolution.DEGRADE,
        Capability.RESULT_LIMIT: Resolution.NATIVE,
    },
)

# The standard backend rows the portability rubric resolves against.
REFERENCE_BACKENDS: list[BackendCapabilities] = [
    NATIVE_GRAPH_BACKEND,
    RELATIONAL_RECURSIVE_BACKEND,
    DOCUMENT_STORE_BACKEND,
    VECTOR_STORE_BACKEND,
]
