"""JSON Schema export and load-time validation for the Join-Spec contract.

Two responsibilities, both contract-only (no engine, no I/O beyond
reading the lens text the caller hands us):

1. :func:`render_join_spec_schema` / :func:`export_join_spec_schema` —
   emit the derived JSON Schema artifact so the Lens-UX front-end can
   build mock integrations against a concrete, diffable shape
   (vp-prod condition).

2. :func:`validate_join_spec_yaml` — fail-closed load-time validation of
   a lens YAML. On success it returns the parsed :class:`JoinSpec`. On
   failure it raises
   :class:`kgspin_interface.exceptions.JoinSpecValidationError` with a
   **human-readable, localized** report — each problem carries its
   JSONPath and (for YAML input) its 1-based line number. It never lets
   a raw Pydantic/PyYAML traceback escape, and it converts a hostile
   deeply-nested predicate into a localized error rather than a
   ``RecursionError``.

PyYAML is an *optional* dependency. The schema-export path never needs
it; :func:`validate_join_spec_yaml` imports it lazily and raises a
clear, actionable error if it is missing.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from kgspin_interface.exceptions import JoinSpecValidationError
from kgspin_interface.join_spec.models import (
    MAX_PREDICATE_DEPTH,
    JoinSpec,
)


def render_join_spec_schema() -> str:
    """Return the canonical Join-Spec JSON Schema as a string.

    Sorted keys + trailing newline so the artifact diffs cleanly across
    re-exports — a contract change is a reviewable line-level diff."""
    schema = JoinSpec.model_json_schema()
    return json.dumps(schema, indent=2, sort_keys=True) + "\n"


def export_join_spec_schema() -> dict[str, Any]:
    """Return the canonical Join-Spec JSON Schema as a dict."""
    return JoinSpec.model_json_schema()


# --------------------- YAML line-number tracking ---------------------


def _line_tracking_loader() -> type:
    """Build a PyYAML ``SafeLoader`` subclass that annotates every
    mapping with the 1-based source line of each key.

    Returns the loader class. Imported lazily so PyYAML stays optional.
    """
    import yaml  # type: ignore[import-untyped]  # local import — optional dependency

    class _LineLoader(yaml.SafeLoader):  # type: ignore[misc]
        pass

    def _construct_mapping(loader: Any, node: Any, deep: bool = False) -> dict[Any, Any]:
        mapping: dict[Any, Any] = yaml.SafeLoader.construct_mapping(loader, node, deep=deep)
        # Record line numbers for each key under a side-channel dict so
        # we never pollute the validated payload.
        lines: dict[str, int] = {}
        for key_node, _ in node.value:
            key = key_node.value
            lines[key] = key_node.start_mark.line + 1  # 1-based
        # __line_map__ on the dict object via a parallel attribute store.
        _LINE_MAPS[id(mapping)] = (lines, node.start_mark.line + 1)
        return mapping

    _LineLoader.add_constructor(
        yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_mapping
    )
    return _LineLoader


# Side-channel: maps id(dict) -> (per-key line map, mapping start line).
# Populated during a single parse and consumed immediately afterward;
# the parsed object graph holds the dicts alive for the lookup window.
_LINE_MAPS: dict[int, tuple[dict[str, int], int]] = {}


def _locate_line(data: Any, loc: tuple[Any, ...]) -> int | None:
    """Best-effort: walk ``data`` along the Pydantic error ``loc`` path
    and return the source line of the deepest reachable key."""
    node = data
    best: int | None = None
    for part in loc:
        if isinstance(node, dict):
            info = _LINE_MAPS.get(id(node))
            if info is not None:
                lines, start = info
                best = lines.get(part, best if best is not None else start)
            if part in node:
                node = node[part]
            else:
                break
        elif isinstance(node, list) and isinstance(part, int) and 0 <= part < len(node):
            node = node[part]
        else:
            break
    if best is None and isinstance(node, dict):
        info = _LINE_MAPS.get(id(node))
        if info is not None:
            best = info[1]
    return best


def _jsonpath(loc: tuple[Any, ...]) -> str:
    """Render a Pydantic error ``loc`` tuple as a JSONPath string."""
    out = "$"
    for part in loc:
        if isinstance(part, int):
            out += f"[{part}]"
        else:
            out += f".{part}"
    return out


# ----------------------------- validation ----------------------------


def _require_yaml() -> None:
    try:
        import yaml  # noqa: F401
    except ModuleNotFoundError as exc:  # pragma: no cover - environment guard
        raise JoinSpecValidationError(
            "PyYAML is required to validate a join-spec lens from YAML. "
            "Install it with `pip install kgspin-interface[dev]` (or "
            "`pip install pyyaml`)."
        ) from exc


def load_join_spec_yaml_text(text: str) -> JoinSpec:
    """Validate a join-spec lens from a YAML *string*.

    Returns the parsed :class:`JoinSpec` on success; raises
    :class:`JoinSpecValidationError` (localized) on any failure.
    """
    _require_yaml()
    import yaml
    from pydantic import ValidationError

    loader = _line_tracking_loader()
    _LINE_MAPS.clear()
    try:
        data = yaml.load(text, Loader=loader)  # noqa: S506 - custom SafeLoader subclass
    except yaml.YAMLError as exc:
        line = None
        mark = getattr(exc, "problem_mark", None)
        if mark is not None:
            line = mark.line + 1
        loc = f" (line {line})" if line else ""
        raise JoinSpecValidationError(
            f"Join-spec YAML could not be parsed{loc}: {getattr(exc, 'problem', exc)}",
            problems=[{"jsonpath": "$", "line": line, "message": "invalid YAML syntax"}],
        ) from None

    if not isinstance(data, dict):
        raise JoinSpecValidationError(
            "Join-spec lens must be a YAML mapping at the top level "
            f"(got {type(data).__name__}).",
            problems=[{"jsonpath": "$", "line": 1, "message": "top level must be a mapping"}],
        )

    # Pre-parse AST blow-up guard — runs BEFORE Pydantic recurses, so a
    # hostile deeply-nested predicate fails closed with a localized
    # message instead of exhausting the interpreter stack. Raises a
    # localized JoinSpecValidationError directly.
    _guard_raw_predicate_depths(data)

    try:
        spec = JoinSpec.model_validate(data)
    except ValidationError as exc:
        raise _render_validation_error(exc, data) from None
    except RecursionError:
        # Defense in depth: should be unreachable thanks to the pre-parse
        # guard, but never let a raw RecursionError escape.
        raise JoinSpecValidationError(
            "Join-spec is too deeply nested to validate "
            f"(exceeds MAX_PREDICATE_DEPTH={MAX_PREDICATE_DEPTH}).",
            problems=[{"jsonpath": "$", "line": None, "message": "predicate nesting too deep"}],
        ) from None
    finally:
        _LINE_MAPS.clear()

    return spec


def validate_join_spec_yaml(path: str | Path) -> JoinSpec:
    """Validate a join-spec lens from a YAML *file path*.

    Thin operator-facing wrapper over :func:`load_join_spec_yaml_text`.
    """
    p = Path(path)
    if not p.exists():
        raise JoinSpecValidationError(
            f"Join-spec lens file not found: {p}",
            problems=[{"jsonpath": "$", "line": None, "message": "file not found"}],
        )
    return load_join_spec_yaml_text(p.read_text(encoding="utf-8"))


def _guard_raw_predicate_depths(data: dict[str, Any]) -> None:
    """Walk the raw payload for predicate roots and bound their depth."""
    seed = data.get("seed_retrieval")
    if isinstance(seed, dict) and seed.get("predicate") is not None:
        _bound_or_raise(seed["predicate"], "$.seed_retrieval.predicate")
    sj = data.get("structural_join")
    if isinstance(sj, dict):
        paths = sj.get("paths")
        if isinstance(paths, list):
            for i, path in enumerate(paths):
                if isinstance(path, dict) and path.get("target_guard") is not None:
                    _bound_or_raise(
                        path["target_guard"],
                        f"$.structural_join.paths[{i}].target_guard",
                    )


def _bound_or_raise(raw_pred: Any, jsonpath: str) -> None:
    from kgspin_interface.join_spec.models import predicate_depth

    depth = predicate_depth(raw_pred)
    if depth > MAX_PREDICATE_DEPTH:
        line = _locate_line(raw_pred, ()) if isinstance(raw_pred, dict) else None
        message = (
            f"predicate nesting depth {depth} exceeds the maximum of "
            f"{MAX_PREDICATE_DEPTH} (MAX_PREDICATE_DEPTH)"
        )
        raise JoinSpecValidationError(
            f"Join-spec validation failed at {jsonpath}"
            f"{f' (line {line})' if line else ''}: {message}",
            problems=[{"jsonpath": jsonpath, "line": line, "message": message}],
        )


def _render_validation_error(exc: Any, data: dict[str, Any]) -> JoinSpecValidationError:
    """Turn a Pydantic ``ValidationError`` into a localized report."""
    problems: list[dict[str, Any]] = []
    lines: list[str] = []
    for err in exc.errors():
        loc = tuple(p for p in err["loc"] if not _is_union_tag(p))
        jsonpath = _jsonpath(loc)
        line = _locate_line(data, loc)
        msg = err.get("msg", "invalid value")
        problems.append({"jsonpath": jsonpath, "line": line, "message": msg})
        where = f"{jsonpath}{f' (line {line})' if line else ''}"
        lines.append(f"  • {where}: {msg}")

    header = (
        f"Join-spec validation failed with {len(problems)} "
        f"problem{'s' if len(problems) != 1 else ''}:"
    )
    return JoinSpecValidationError("\n".join([header, *lines]), problems=problems)


def _is_union_tag(part: Any) -> bool:
    """Drop the discriminated-union tag segments Pydantic inserts into
    ``loc`` (e.g. the matched model name) so the JSONPath stays clean."""
    return isinstance(part, str) and part.endswith("Predicate")


def format_success(spec: JoinSpec, source: str | None = None) -> str:
    """Build a human-readable success message for a validated lens."""
    src = f" ({source})" if source else ""
    name = spec.name or "<unnamed>"
    n_paths = len(spec.structural_join.paths)
    n_hops = sum(len(p.hops) for p in spec.structural_join.paths)
    has_filter = "yes" if spec.seed_retrieval.predicate is not None else "no"
    return (
        f"✓ Join-spec lens '{name}' is valid{src}.\n"
        f"  schema version : {spec.join_spec_version}\n"
        f"  seed type      : {spec.seed_retrieval.entity_type or '<any>'}\n"
        f"  seed filter    : {has_filter}\n"
        f"  join paths     : {n_paths} ({n_hops} hop"
        f"{'s' if n_hops != 1 else ''} total)"
    )
