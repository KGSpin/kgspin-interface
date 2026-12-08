"""Backend- and domain-agnostic Join-Spec contract models.

Authored for World-Graph
cross-corpus joins. This module is the portable,
declarative *lens* shape that the loom engine (kgspin-loom) and the
demo Lens-UX (the downstream app) both build against. It contains **only**
the contract — no engine, no live-database integration, no
domain-specific vocabulary.

The shape is two blocks:

* ``seed_retrieval`` — how to find the starting set of nodes (an
  optional typed predicate filter + a result cap).
* ``structural_join`` — how to traverse/join out from the seeds (a set
  of path definitions, each a sequence of directed hops).

Design contracts:

* **Strict-by-default** — every core model is ``extra="forbid"``. A
  typo'd key fails fast at load time; it is never silently ignored.
  Forward-compatibility is provided *only* via the explicitly
  partitioned :class:`Guards.extensions` / :class:`Guards.vendor_attributes`
  dicts — never ``extra="allow"`` on the core schema.
* **Domain-agnostic** — node-type labels (``entity_type``), edge labels
  (``edge_type``) and attribute names (``field``) are free strings the
  *lens author* supplies. This module hard-codes no industry vocabulary
  (no "company", no "diagnosis", no SIC codes).
* **Backend-agnostic** — the models describe *what* to retrieve/join,
  never *how*. No backend assumptions leak in (capability resolution
  lives in :mod:`kgspin_interface.join_spec.capabilities`).
* **AST blow-up guard** — predicate nesting is bounded by the named
  constant :data:`MAX_PREDICATE_DEPTH`, enforced iteratively (no
  recursion) so a maliciously deep predicate fails closed with a
  localized error rather than a ``RecursionError``.
* **ReDoS-safe matching** — string matching is restricted to
  glob/prefix/suffix/contains/exact (:class:`MatchMode`). There is no
  open-ended regex operator in the contract.
"""

from __future__ import annotations

from collections import deque
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

# Current Join-Spec contract version. Bumped only by a change that
# revs the wire shape; consumers pin against it.
JOIN_SPEC_SCHEMA_VERSION = "1.0"

# AST blow-up guard. Maximum boolean-composition nesting
# depth of a predicate tree. A depth-1 predicate is a single leaf
# (compare/match); each enclosing and/or/not adds one level. The bound
# is enforced iteratively against the *raw* parsed structure before
# Pydantic constructs the recursive model, so a hostile deeply-nested
# input fails closed with a localized error instead of exhausting the
# interpreter stack. Named constant — never a magic literal.
MAX_PREDICATE_DEPTH = 32


class _StrictModel(BaseModel):
    """Base for every core Join-Spec model.

    ``extra="forbid"`` is the strict-by-default contract: an unknown key
    is a load-time error, not a silently dropped field. Forward-compat
    additions go through :class:`Guards.extensions`, never here.
    """

    model_config = ConfigDict(extra="forbid")


# --------------------------- Predicate AST ---------------------------


class ComparisonOperator(StrEnum):
    """Scalar comparison operators for a :class:`ComparisonPredicate`."""

    EQ = "eq"
    NEQ = "neq"
    LT = "lt"
    LTE = "lte"
    GT = "gt"
    GTE = "gte"
    IN = "in"
    NOT_IN = "not_in"


class MatchMode(StrEnum):
    """Restricted, ReDoS-safe string-match modes.

    There is deliberately **no** open-ended regex mode — a lens cannot
    smuggle a catastrophic-backtracking pattern through the contract.
    Backends implement these as ``LIKE``/glob/`startswith`, all linear.
    """

    EXACT = "exact"
    PREFIX = "prefix"
    SUFFIX = "suffix"
    CONTAINS = "contains"
    GLOB = "glob"


# Scalar literal a predicate may compare against.
ScalarValue = str | int | float | bool


class ComparisonPredicate(_StrictModel):
    """Compare an attribute ``field`` against a scalar (or a list, for
    ``in``/``not_in``)."""

    op: Literal["compare"] = "compare"
    field: str = Field(min_length=1)
    operator: ComparisonOperator
    value: ScalarValue | list[ScalarValue]

    @model_validator(mode="after")
    def _check_membership_value(self) -> ComparisonPredicate:
        is_membership = self.operator in (ComparisonOperator.IN, ComparisonOperator.NOT_IN)
        if is_membership and not isinstance(self.value, list):
            raise ValueError(
                f"operator {self.operator.value!r} requires a list value, "
                f"got {type(self.value).__name__}"
            )
        if not is_membership and isinstance(self.value, list):
            raise ValueError(
                f"operator {self.operator.value!r} requires a scalar value, got a list"
            )
        return self


class MatchPredicate(_StrictModel):
    """Restricted string match on an attribute ``field``."""

    op: Literal["match"] = "match"
    field: str = Field(min_length=1)
    mode: MatchMode
    pattern: str = Field(min_length=1)


class AndPredicate(_StrictModel):
    """Logical AND over one or more sub-predicates."""

    op: Literal["and"] = "and"
    operands: list[Predicate] = Field(min_length=1)


class OrPredicate(_StrictModel):
    """Logical OR over one or more sub-predicates."""

    op: Literal["or"] = "or"
    operands: list[Predicate] = Field(min_length=1)


class NotPredicate(_StrictModel):
    """Logical negation of a single sub-predicate."""

    op: Literal["not"] = "not"
    operand: Predicate


# Discriminated union over the ``op`` tag. The forward references to the
# composite predicates are resolved by ``model_rebuild`` below.
Predicate = Annotated[
    ComparisonPredicate | MatchPredicate | AndPredicate | OrPredicate | NotPredicate,
    Field(discriminator="op"),
]


def predicate_depth(raw: Any) -> int:
    """Return the boolean-composition depth of a *raw* predicate dict.

    Iterative (explicit queue, no recursion) so this is safe to call on
    adversarial input — it never adds Python stack frames proportional
    to the input depth. A leaf (``compare``/``match``) is depth 1; each
    enclosing ``and``/``or``/``not`` adds a level. Non-dict / malformed
    nodes contribute depth 1 (Pydantic surfaces the real shape error).
    """
    max_depth = 0
    # queue of (node, depth_of_this_node)
    queue: deque[tuple[Any, int]] = deque([(raw, 1)])
    while queue:
        node, depth = queue.popleft()
        if depth > max_depth:
            max_depth = depth
        if depth > MAX_PREDICATE_DEPTH:
            # Short-circuit: we already exceed the bound; no need to walk
            # the rest of a potentially huge tree.
            return depth
        if not isinstance(node, dict):
            continue
        op = node.get("op")
        if op in ("and", "or"):
            operands = node.get("operands")
            if isinstance(operands, list):
                for child in operands:
                    queue.append((child, depth + 1))
        elif op == "not":
            queue.append((node.get("operand"), depth + 1))
    return max_depth


class PredicateDepthExceeded(ValueError):
    """Raised when a predicate's nesting exceeds :data:`MAX_PREDICATE_DEPTH`.

    A ``ValueError`` subclass so Pydantic folds it into a normal
    ``ValidationError`` (with a ``loc``) when raised from a validator.
    """


def assert_predicate_depth(raw: Any) -> None:
    """Fail closed if a raw predicate exceeds :data:`MAX_PREDICATE_DEPTH`."""
    depth = predicate_depth(raw)
    if depth > MAX_PREDICATE_DEPTH:
        raise PredicateDepthExceeded(
            f"predicate nesting depth {depth} exceeds the maximum of "
            f"{MAX_PREDICATE_DEPTH} (MAX_PREDICATE_DEPTH)"
        )


# ----------------------------- Guards --------------------------------


class CycleHandling(StrEnum):
    """How a traversal should treat cycles in the structural join."""

    ALLOW = "allow"
    DEDUP_NODES = "dedup_nodes"
    REJECT_CYCLES = "reject_cycles"


class Guards(_StrictModel):
    """Bounded-execution guards, shared by both blocks.

    Known guard keys are strict (``extra="forbid"``). Forward-compatible
    additions live in the explicitly partitioned dicts:

    * :attr:`extensions` — additive guard keys not yet promoted to a
      first-class field; the protocol for
      "unknown guard key is rejected *unless* it follows the explicit
      extensions protocol".
    * :attr:`vendor_attributes` — backend-vendor-specific hints a
      particular adapter may honor and others ignore.

    A bare unknown key (e.g. ``fancy_guard: true``) is rejected; the
    same key under ``extensions:`` is accepted. That is the
    strict-by-default / forward-compat contract.
    """

    max_results: int | None = Field(default=None, ge=1)
    max_path_length: int | None = Field(default=None, ge=1)
    timeout_ms: int | None = Field(default=None, ge=1)
    cycle_handling: CycleHandling | None = None
    extensions: dict[str, Any] = Field(default_factory=dict)
    vendor_attributes: dict[str, Any] = Field(default_factory=dict)


# ------------------------- structural_join ---------------------------


class HopDirection(StrEnum):
    """Direction of a single hop relative to the source node."""

    OUTBOUND = "outbound"
    INBOUND = "inbound"
    EITHER = "either"


class Hop(_StrictModel):
    """One hop in a path.

    ``edge_type`` is a free, domain-supplied label (no contract-level
    vocabulary). A hop is *fixed-length* when ``min_hops == max_hops``,
    and *variable-length* when ``max_hops`` differs from ``min_hops`` or
    is ``None`` (unbounded). ``min_hops`` of 0 expresses an optional hop.
    """

    edge_type: str = Field(min_length=1)
    direction: HopDirection = HopDirection.OUTBOUND
    min_hops: int = Field(default=1, ge=0)
    max_hops: int | None = Field(default=1, ge=1)

    @model_validator(mode="after")
    def _check_hop_range(self) -> Hop:
        if self.max_hops is not None and self.max_hops < self.min_hops:
            raise ValueError(
                f"max_hops ({self.max_hops}) must be >= min_hops ({self.min_hops})"
            )
        return self

    @property
    def is_variable_length(self) -> bool:
        """True when this hop spans a range (not a single fixed hop)."""
        return self.max_hops is None or self.max_hops != self.min_hops


class PathDefinition(_StrictModel):
    """An ordered sequence of hops, optionally filtered at the target."""

    name: str | None = None
    hops: list[Hop] = Field(min_length=1)
    target_guard: Predicate | None = None


class StructuralJoin(_StrictModel):
    """How to traverse/join out from the retrieved seeds."""

    paths: list[PathDefinition] = Field(min_length=1)
    guards: Guards = Field(default_factory=Guards)


# -------------------------- seed_retrieval ---------------------------


class SeedRetrieval(_StrictModel):
    """How to find the starting set of nodes for the join.

    ``entity_type`` is an optional, domain-supplied node-type label.
    ``predicate`` is an optional typed filter AST. ``limit`` caps the
    seed set.
    """

    entity_type: str | None = Field(default=None, min_length=1)
    predicate: Predicate | None = None
    limit: int | None = Field(default=None, ge=1)
    guards: Guards = Field(default_factory=Guards)


# ------------------------------ JoinSpec -----------------------------


class JoinSpec(_StrictModel):
    """The portable, backend-/domain-agnostic join-spec lens contract."""

    join_spec_version: str = Field(min_length=1)
    name: str | None = None
    seed_retrieval: SeedRetrieval
    structural_join: StructuralJoin

    @model_validator(mode="after")
    def _check_predicate_depths(self) -> JoinSpec:
        """Defense-in-depth depth bound for programmatic construction.

        The primary guard runs pre-parse in
        :func:`kgspin_interface.join_spec.schema.validate_join_spec_yaml`
        (before Pydantic recurses). This after-validator re-checks the
        constructed tree so a model built directly in Python (bypassing
        the YAML entry point) is held to the same bound.
        """
        for pred in self._iter_root_predicates():
            assert_predicate_depth(_predicate_to_raw(pred))
        return self

    def _iter_root_predicates(self) -> list[Predicate]:
        roots: list[Predicate] = []
        if self.seed_retrieval.predicate is not None:
            roots.append(self.seed_retrieval.predicate)
        for path in self.structural_join.paths:
            if path.target_guard is not None:
                roots.append(path.target_guard)
        return roots


def _predicate_to_raw(pred: Any) -> Any:
    """Project a constructed predicate model back to its raw dict shape
    for :func:`predicate_depth` (which walks ``op``/``operands``)."""
    if isinstance(pred, (AndPredicate, OrPredicate)):
        return {"op": pred.op, "operands": [_predicate_to_raw(o) for o in pred.operands]}
    if isinstance(pred, NotPredicate):
        return {"op": pred.op, "operand": _predicate_to_raw(pred.operand)}
    return {"op": getattr(pred, "op", None)}


# Resolve the forward references in the recursive predicate union.
AndPredicate.model_rebuild()
OrPredicate.model_rebuild()
NotPredicate.model_rebuild()
PathDefinition.model_rebuild()
SeedRetrieval.model_rebuild()
JoinSpec.model_rebuild()
