"""Export the canonical ``Bundle`` JSON Schema.

Consumers such as kgspin-core and kgspin-blueprint build against a
*concrete mechanical artifact*, not descriptive prose. This helper serializes
``kgspin_interface.bundle.Bundle.model_json_schema()`` — the full
cross-repo contract, including the ``CredibilityWeights`` /
``TechniqueCredibility`` / ``CredibilityCell`` sub-models and the
superposition threshold fields — to a stable, diffable JSON file.

Usage::

    # print to stdout
    python -m kgspin_interface.tools.export_bundle_schema

    # write to a file
    python -m kgspin_interface.tools.export_bundle_schema path/to/bundle-schema.json

The JSON is emitted with sorted keys and a trailing newline so the
artifact diffs cleanly across re-exports — a schema change shows up as a
reviewable line-level diff, which serves as the drift guard.

Exit codes:
    0 — schema exported.
    2 — output path's parent directory does not exist.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from kgspin_interface.bundle import Bundle

_EXIT_OK = 0
_EXIT_BAD_PATH = 2


def render_bundle_schema() -> str:
    """Return the canonical ``Bundle`` JSON Schema as a string.

    Sorted keys + trailing newline → the artifact is stable across
    re-exports and diffs cleanly in code review.
    """
    schema = Bundle.model_json_schema()
    return json.dumps(schema, indent=2, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Export the canonical Bundle JSON Schema.",
    )
    parser.add_argument(
        "output",
        nargs="?",
        default=None,
        help="Output file path. Omit to print the schema to stdout.",
    )
    args = parser.parse_args(argv)

    rendered = render_bundle_schema()

    if args.output is None:
        sys.stdout.write(rendered)
        return _EXIT_OK

    out_path = Path(args.output)
    if not out_path.parent.exists():
        sys.stderr.write(
            f"error: parent directory does not exist: {out_path.parent}\n"
        )
        return _EXIT_BAD_PATH

    out_path.write_text(rendered)
    sys.stderr.write(f"Bundle JSON Schema written to {out_path}\n")
    return _EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
