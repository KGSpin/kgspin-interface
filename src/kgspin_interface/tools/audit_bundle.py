"""Audit an on-disk bundle.json against the Bundle schema.

Operator-facing CLI helper that loads a bundle.json file
and reports any out-of-range tunings against the typed
``kgspin_interface.bundle.Bundle`` schema. Runs purely on
``Bundle.model_validate(...)``; the helper just prints the report.

Usage::

    python -m kgspin_interface.tools.audit_bundle path/to/bundle.json

Exit codes:
    0 — bundle validates cleanly against the Bundle schema.
    1 — bundle has one or more out-of-range tunings (the helper prints
        the per-field error lines so the operator can adjust).
    2 — bundle file missing, malformed JSON, or non-dict top-level.

The helper slices the loaded dict to the keys present on Bundle before
validation. This mirrors the kgspin-core dataclass loader's
slice-and-validate hook (``_bundle_pydantic_validator.py``); it ensures
non-Bundle keys (like nested authoring blocks the dataclass owns)
do not produce false-positive ``extra="forbid"`` errors against the
typed contract.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from kgspin_interface.bundle import Bundle, EntityConstraints

_EXIT_OK = 0
_EXIT_OUT_OF_RANGE = 1
_EXIT_FILE_PROBLEM = 2


def _slice_to_bundle_fields(data: dict[str, Any]) -> dict[str, Any]:
    """Return only those keys from ``data`` that are declared fields on
    ``Bundle``. Mirrors the kgspin-core validator hook's slice step so
    legacy keys outside the typed contract do not cause spurious
    ``extra="forbid"`` errors at the audit stage.

    Also inner-slices ``entity_constraints`` to ``EntityConstraints``'
    declared fields. Necessary because the runtime dataclass merges
    loader-built keys (``precision_pass``, ``types_hierarchy``,
    ``entity_stoplist``, …) into ``entity_constraints``; the on-disk
    bundle.json carries those merged keys but the typed authoring
    schema rejects them under ``extra='forbid'``. The audit helper's
    job is to surface BOUND violations, not to enforce the typed-
    authoring contract on loader-derived inner keys.
    """
    sliced = {k: v for k, v in data.items() if k in Bundle.model_fields}
    if isinstance(sliced.get("entity_constraints"), dict):
        ec_fields = set(EntityConstraints.model_fields.keys())
        sliced["entity_constraints"] = {
            k: v for k, v in sliced["entity_constraints"].items()
            if k in ec_fields
        }
    return sliced


def audit(bundle_path: Path) -> int:
    """Audit a bundle.json file. Returns the exit code."""
    if not bundle_path.is_file():
        print(f"ERROR: bundle file not found: {bundle_path}", file=sys.stderr)
        return _EXIT_FILE_PROBLEM
    try:
        raw = json.loads(bundle_path.read_text())
    except json.JSONDecodeError as exc:
        print(
            f"ERROR: bundle file is not valid JSON: {bundle_path}: {exc}",
            file=sys.stderr,
        )
        return _EXIT_FILE_PROBLEM
    if not isinstance(raw, dict):
        print(
            f"ERROR: bundle file top-level is not a JSON object: {bundle_path}",
            file=sys.stderr,
        )
        return _EXIT_FILE_PROBLEM

    sliced = _slice_to_bundle_fields(raw)
    # Bundle requires `domain` and `version`; if a fixture omits them,
    # supply audit-only placeholders so we can still surface bound errors.
    if "domain" not in sliced:
        sliced["domain"] = raw.get("domain", "<audit-placeholder>")
    if "version" not in sliced:
        sliced["version"] = raw.get("version", "<audit-placeholder>")

    try:
        Bundle.model_validate(sliced)
    except ValidationError as exc:
        print(
            f"OUT-OF-RANGE: {bundle_path} has {exc.error_count()} field(s) "
            "outside the Bundle schema bounds:",
            file=sys.stderr,
        )
        for error in exc.errors():
            field = ".".join(str(p) for p in error["loc"])
            print(
                f"  - {field}: {error['msg']} (input={error.get('input')!r})",
                file=sys.stderr,
            )
        print(
            "\nThe bounds are declared on kgspin_interface.bundle.Bundle.",
            file=sys.stderr,
        )
        return _EXIT_OUT_OF_RANGE
    print(
        f"OK: {bundle_path} validates cleanly against the "
        "Bundle schema."
    )
    return _EXIT_OK


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m kgspin_interface.tools.audit_bundle",
        description=(
            "Audit a bundle.json file against the typed Bundle schema. "
            "Reports any out-of-range tunings."
        ),
    )
    parser.add_argument(
        "bundle_path",
        type=Path,
        help="Path to the bundle.json file to audit.",
    )
    args = parser.parse_args(argv)
    return audit(args.bundle_path)


if __name__ == "__main__":
    sys.exit(main())
