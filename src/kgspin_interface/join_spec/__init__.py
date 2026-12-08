"""Join-Spec contract — the portable, backend-/domain-agnostic lens shape.

Authored for the World-Graph
cross-corpus program. This subpackage is the *linchpin*
contract that the loom engine (kgspin-loom) and the demo Lens-UX
(the downstream app) both build against. It is contract-only: models,
capability descriptors, the engine-adapter Protocol, JSON-Schema export,
and load-time validation. No engine, no live-database integration, no
domain vocabulary.

Isolation: nothing here imports the loom engine or the demo app — see
the ``banned-api`` ruff rule and ``tests/test_join_spec_isolation.py``.
"""

from __future__ import annotations

from kgspin_interface.exceptions import JoinSpecValidationError
from kgspin_interface.join_spec.capabilities import (
    PRIMITIVE_CAPABILITY,
    REFERENCE_BACKENDS,
    BackendCapabilities,
    Capability,
    EngineAdapter,
    JoinPrimitive,
    Resolution,
    build_rubric_matrix,
    required_primitives,
    weakest,
)
from kgspin_interface.join_spec.models import (
    JOIN_SPEC_SCHEMA_VERSION,
    MAX_PREDICATE_DEPTH,
    AndPredicate,
    ComparisonOperator,
    ComparisonPredicate,
    CycleHandling,
    Guards,
    Hop,
    HopDirection,
    JoinSpec,
    MatchMode,
    MatchPredicate,
    NotPredicate,
    OrPredicate,
    PathDefinition,
    Predicate,
    PredicateDepthExceeded,
    SeedRetrieval,
    StructuralJoin,
    assert_predicate_depth,
    predicate_depth,
)
from kgspin_interface.join_spec.schema import (
    export_join_spec_schema,
    format_success,
    load_join_spec_yaml_text,
    render_join_spec_schema,
    validate_join_spec_yaml,
)

__all__ = [
    # version / bounds
    "JOIN_SPEC_SCHEMA_VERSION",
    "MAX_PREDICATE_DEPTH",
    # top-level + block models
    "JoinSpec",
    "SeedRetrieval",
    "StructuralJoin",
    "PathDefinition",
    "Hop",
    "HopDirection",
    "Guards",
    "CycleHandling",
    # predicate AST
    "Predicate",
    "ComparisonPredicate",
    "MatchPredicate",
    "AndPredicate",
    "OrPredicate",
    "NotPredicate",
    "ComparisonOperator",
    "MatchMode",
    "predicate_depth",
    "assert_predicate_depth",
    "PredicateDepthExceeded",
    # capabilities + rubric
    "Capability",
    "Resolution",
    "JoinPrimitive",
    "PRIMITIVE_CAPABILITY",
    "BackendCapabilities",
    "EngineAdapter",
    "REFERENCE_BACKENDS",
    "build_rubric_matrix",
    "required_primitives",
    "weakest",
    # schema + validation
    "render_join_spec_schema",
    "export_join_spec_schema",
    "validate_join_spec_yaml",
    "load_join_spec_yaml_text",
    "format_success",
    "JoinSpecValidationError",
]
