"""Audit an on-disk installation config against the
``InstallationConfig`` schema.

Operator-facing CLI helper that loads an
installation config (YAML or JSON) and reports any out-of-range
tunings against the typed
``kgspin_interface.installation.InstallationConfig`` schema. Mirrors
the ``audit_bundle`` pattern.

Usage::

    python -m kgspin_interface.tools.audit_installation path/to/installation.yaml

YAML support requires PyYAML; install it via ``pip install pyyaml`` if
it is not already present on the operator's machine. JSON is supported
without additional dependencies.

Exit codes:
    0 — installation config validates cleanly against the V1 schema.
    1 — one or more out-of-range tunings (the helper prints the per-
        field error lines so the operator can adjust).
    2 — file missing, malformed, non-dict top-level, or YAML missing
        when a .yaml/.yml file is supplied.

The schema bounds are defined once, on the field constraints of
``kgspin_interface.installation.InstallationConfig``; refer to them there rather
than copying them.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from kgspin_interface.installation import InstallationConfig

_EXIT_OK = 0
_EXIT_OUT_OF_RANGE = 1
_EXIT_FILE_PROBLEM = 2


def _load(path: Path) -> dict[str, Any] | None:
    """Load YAML or JSON from `path`. Returns None on parse failure (the
    caller already logged the error to stderr)."""
    suffix = path.suffix.lower()
    raw_text = path.read_text()
    if suffix in {".yaml", ".yml"}:
        try:
            import yaml  # type: ignore[import-not-found]
        except ImportError:
            print(
                f"ERROR: {path} is a YAML file but PyYAML is not installed. "
                "Install it via `pip install pyyaml` or supply a JSON file.",
                file=sys.stderr,
            )
            return None
        try:
            return yaml.safe_load(raw_text)
        except yaml.YAMLError as exc:
            print(
                f"ERROR: installation file is not valid YAML: {path}: {exc}",
                file=sys.stderr,
            )
            return None
    try:
        return json.loads(raw_text)
    except json.JSONDecodeError as exc:
        print(
            f"ERROR: installation file is not valid JSON: {path}: {exc}",
            file=sys.stderr,
        )
        return None


def _slice_to_installation_fields(data: dict[str, Any]) -> dict[str, Any]:
    """Return only those keys from `data` that are declared fields on
    `InstallationConfig`. Mirrors the audit_bundle slice step so legacy
    keys outside the typed contract do not cause spurious
    ``extra="forbid"`` errors at the audit stage."""
    return {k: v for k, v in data.items() if k in InstallationConfig.model_fields}


def audit(installation_path: Path) -> int:
    """Audit an installation config file. Returns the exit code."""
    if not installation_path.is_file():
        print(
            f"ERROR: installation file not found: {installation_path}",
            file=sys.stderr,
        )
        return _EXIT_FILE_PROBLEM
    raw = _load(installation_path)
    if raw is None:
        return _EXIT_FILE_PROBLEM
    if not isinstance(raw, dict):
        print(
            f"ERROR: installation file top-level is not a mapping: "
            f"{installation_path}",
            file=sys.stderr,
        )
        return _EXIT_FILE_PROBLEM

    sliced = _slice_to_installation_fields(raw)
    try:
        InstallationConfig.model_validate(sliced)
    except ValidationError as exc:
        print(
            f"OUT-OF-RANGE: {installation_path} has {exc.error_count()} "
            "field(s) outside the V1 InstallationConfig bounds:",
            file=sys.stderr,
        )
        for error in exc.errors():
            field = ".".join(str(p) for p in error["loc"])
            print(
                f"  - {field}: {error['msg']} (input={error.get('input')!r})",
                file=sys.stderr,
            )
        print(
            "\nThe bounds are declared on "
            "kgspin_interface.installation.InstallationConfig.",
            file=sys.stderr,
        )
        return _EXIT_OUT_OF_RANGE
    print(
        f"OK: {installation_path} validates cleanly against the "
        "InstallationConfig V1 schema."
    )
    return _EXIT_OK


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m kgspin_interface.tools.audit_installation",
        description=(
            "Audit an installation config (YAML or JSON) against the "
            "InstallationConfig V1 schema. Reports out-of-range "
            "tunings."
        ),
    )
    parser.add_argument(
        "installation_path",
        type=Path,
        help="Path to the installation config file (.yaml / .yml / .json).",
    )
    args = parser.parse_args(argv)
    return audit(args.installation_path)


if __name__ == "__main__":
    sys.exit(main())
