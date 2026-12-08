"""Flag-gated serialization — the empty/absent default contract.

The product promise of the 0.33.0 extraction batch is **invisibility
by default**: with all four `extraction.*` flags OFF, a downstream consumer's
payload is byte-identical to what it was before the batch landed. Not
`"valid_time": null` — *physically absent*.

:func:`serialize_gated` is where that promise is enforced. It is the single
read-site for every flag in
`kgspin_interface.config.flags.EXTRACTION_FLAG_NAMES`, which is why the two
modules must ship in one merge unit (a flag declared but never read is
vestigial config, not a placeholder).

**Correction at the right layer.** The stripping happens here, in the
serializer, and *not* as a downstream post-processing filter — the DTOs must
never emit a `null` key that something else later removes. Callers who want the raw model keep using
``model_dump()``; nothing about the DTOs changed.

**Two independent reasons a key is dropped:**

1. **Flag OFF.** The gate. Non-negotiable — the whole contract.
2. **Value empty.** Even with the flag ON, a value carrying no information
   (``None``, ``{}``, ``[]``, or a container whose ``is_empty()`` is true) is
   dropped rather than leaked as an empty structure. This is what makes
   "field omitted entirely" and "field explicitly ``None``" serialize
   identically, and what keeps a flag flipped ON over unpopulated data from
   perturbing the baseline.

**Recursion.** Gated fields live on four DTOs that nest inside each other
(`GraphView` holds entities and relationships; `RelationshipDetail` holds
`EvidenceProvenance` bodies). A top-level-only strip would let a gated key
survive one level down, so the walk is recursive over dicts and sequences.
The recursion is over the *dumped* structure, not the model tree, so it is
agnostic to which DTO carries what.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final

from pydantic import BaseModel

from kgspin_interface.config.flags import EXTRACTION_FLAG_NAMES, ExtractionFlags

__all__ = [
    "GATED_FIELDS",
    "gated_field_names",
    "serialize_gated",
    "strip_gated",
]

GATED_FIELDS: Final[Mapping[str, frozenset[str]]] = {
    "extraction.wg9_temporal": frozenset({"transaction_time", "assertion_time"}),
    "extraction.wg10_provenance": frozenset({"provenance_stamp"}),
    "extraction.wg11_assertion": frozenset({"assertion_semantics"}),
    "extraction.prd057_metadata": frozenset({"typed_metadata"}),
}
"""Flag name → the field names that flag gates.

This mapping IS the consumption proof for the liveness test: every name in
`EXTRACTION_FLAG_NAMES` must appear here, and every field named here must
exist on at least one DTO. Note `extraction.wg9_temporal` gates two fields — the flag count (4)
and the gated-field count (5) are deliberately different numbers.

`valid_from` / `valid_to` are **not** here. They are the pre-existing,
already-accepted valid-time axis;
gating them would hide a shipped contract behind a new flag and break every
consumer reading them today.
"""

_FLAG_FOR_FIELD: Final[Mapping[str, str]] = {
    field: flag for flag, fields in GATED_FIELDS.items() for field in fields
}


def gated_field_names() -> frozenset[str]:
    """Every field name gated by any extraction-batch flag."""
    return frozenset(_FLAG_FOR_FIELD)


def _is_empty(value: Any) -> bool:
    """True for a value that carries no information.

    **One structural rule, applied uniformly**: ``None``, an empty
    container, or a container all of whose values are themselves empty.
    Everything else is a value.

    Deliberately *not* consulted: any per-class notion of emptiness. A
    second, class-specific predicate would mean two definitions of "empty"
    that drift apart — and the one the serializer actually applies runs
    against the *dumped* structure, where the class is gone. So: an
    all-``None`` `ProvenanceStamp` is empty (every value is empty), while a
    `TypeMetadataContainer` carrying only `type_name` is **not** — the
    producer set that string on purpose, and silently dropping data someone
    explicitly wrote is worse than emitting a sparse object.

    ``0``, ``False`` and ``""`` are NOT empty — they are values. Only
    ``None`` and structural emptiness qualify.
    """
    if value is None:
        return True
    if isinstance(value, Mapping):
        return not value or all(_is_empty(v) for v in value.values())
    if isinstance(value, str | bytes):
        return False
    if isinstance(value, Sequence):
        return not value
    return False


def _walk(node: Any, enabled: Mapping[str, bool]) -> Any:
    """Recursively drop gated keys that are OFF or empty."""
    if isinstance(node, Mapping):
        result: dict[Any, Any] = {}
        for key, value in node.items():
            flag = _FLAG_FOR_FIELD.get(key) if isinstance(key, str) else None
            if flag is not None and (not enabled[flag] or _is_empty(value)):
                continue
            result[key] = _walk(value, enabled)
        return result
    if isinstance(node, str | bytes):
        return node
    if isinstance(node, Sequence):
        return [_walk(item, enabled) for item in node]
    return node


def _enabled_map(flags: ExtractionFlags | None) -> dict[str, bool]:
    enabled = (flags or ExtractionFlags()).as_mapping()
    # Defensive: a flag added to the registry but not to GATED_FIELDS would
    # KeyError in `_walk`. The liveness test makes that unreachable; this
    # keeps the failure mode obvious if someone bypasses it.
    for flag_name in EXTRACTION_FLAG_NAMES:
        enabled.setdefault(flag_name, False)
    return enabled


def strip_gated(data: Any, flags: ExtractionFlags | None = None) -> Any:
    """Apply the gate to an **already-dumped** structure.

    The same enforcement as :func:`serialize_gated`, for callers holding a
    plain dict/list rather than a model — a composed payload assembled from
    several DTOs, or a mapping that came off the wire. Pure: the input is
    not mutated.

    ``flags=None`` means all OFF, matching :func:`serialize_gated`.
    """
    return _walk(data, _enabled_map(flags))


def serialize_gated(
    model: BaseModel,
    flags: ExtractionFlags | None = None,
    **dump_kwargs: Any,
) -> dict[str, Any]:
    """Dump `model` with extraction-batch fields gated by `flags`.

    Args:
        model: any contract DTO. Models carrying no gated field pass
            through unchanged — this is safe to call on anything.
        flags: the flag set. ``None`` (the default) means **all OFF**, i.e.
            the pre-batch payload shape. Defaulting to OFF rather than
            requiring an explicit argument is deliberate: a caller who
            forgets the parameter gets the conservative contract, not a
            surprise payload.
        **dump_kwargs: forwarded to ``model.model_dump()``. ``mode`` defaults
            to ``"json"`` so the output is JSON-native (enums as their string
            values, no Python objects), which is what the byte-identity
            comparisons in the test suite need.

    Returns:
        A plain dict with every OFF-gated and every empty gated key
        physically absent at every level of nesting.

    Note:
        This does not strip ordinary ``None`` fields — only *gated* ones.
        Callers wanting the port's usual light-read trimming still pass
        ``exclude_none=True``, and the two compose.
    """
    dump_kwargs.setdefault("mode", "json")
    result = _walk(model.model_dump(**dump_kwargs), _enabled_map(flags))
    assert isinstance(result, dict)  # a model always dumps to a mapping
    return result
