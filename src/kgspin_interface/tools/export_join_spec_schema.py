"""Export the canonical Join-Spec JSON Schema.

The Lens-UX
front-end builds mock integrations against a *concrete, diffable*
artifact, not prose. This helper serializes
``kgspin_interface.join_spec.JoinSpec.model_json_schema()`` to a stable
JSON file (sorted keys, trailing newline) so a contract change shows up
as a reviewable line-level diff.

Usage::

    # print to stdout
    python -m kgspin_interface.tools.export_join_spec_schema

    # write to a file
    python -m kgspin_interface.tools.export_join_spec_schema schemas/join-spec.schema.json

Exit codes:
    0 — schema exported.
    2 — output path's parent directory does not exist.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from kgspin_interface.join_spec.schema import render_join_spec_schema

_EXIT_OK = 0
_EXIT_BAD_PATH = 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Export the canonical Join-Spec JSON Schema.",
    )
    parser.add_argument(
        "output",
        nargs="?",
        default=None,
        help="Output file path. Omit to print the schema to stdout.",
    )
    args = parser.parse_args(argv)

    rendered = render_join_spec_schema()

    if args.output is None:
        sys.stdout.write(rendered)
        return _EXIT_OK

    out_path = Path(args.output)
    if not out_path.parent.exists():
        sys.stderr.write(f"error: parent directory does not exist: {out_path.parent}\n")
        return _EXIT_BAD_PATH

    out_path.write_text(rendered)
    sys.stderr.write(f"Join-Spec JSON Schema written to {out_path}\n")
    return _EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
