"""Write ``src/kgspin_interface/schemas/relationship-fields-v0.json``: the JSON Schemas of the
experimental relationship-fields and mentions-record shapes, and their known-answer vectors
(0.60.0, experimental).

The file is GENERATED; change it only by running this script. The content comes from
:func:`kgspin_interface.relationship_fields.render_relationship_fields_json`, so the schemas
and vectors are sealed by the same code consumers import; nothing is restated here.

Usage::

    uv run python scripts/gen_relationship_fields.py           # rewrite in place
    uv run python scripts/gen_relationship_fields.py --check   # exit 1 if out of sync
    uv run python scripts/gen_relationship_fields.py --list-inputs   # the input files

``tests/test_relationship_fields_060.py`` asserts the shipped file equals this script's output.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

OUT = REPO / "src" / "kgspin_interface" / "schemas" / "relationship-fields-v0.json"

#: The modules the schemas and vectors are functions of.
INPUTS: tuple[str, ...] = tuple(f"src/kgspin_interface/{name}.py" for name in (
    "relationship_fields", "graph_store", "hashing", "testing",
)) + ("src/kgspin_interface/extraction_batch/metadata.py",
      "scripts/gen_relationship_fields.py")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 if out of sync")
    parser.add_argument("--list-inputs", action="store_true",
                        help="print the repo-relative input files, one per line, and exit")
    args = parser.parse_args(argv)
    if args.list_inputs:
        print("\n".join(INPUTS))
        return 0
    from kgspin_interface.relationship_fields import render_relationship_fields_json

    fresh = render_relationship_fields_json()
    current = OUT.read_text(encoding="utf-8") if OUT.is_file() else None
    if args.check:
        if current != fresh:
            print(f"{OUT.relative_to(REPO)} is out of sync with relationship_fields — run "
                  "scripts/gen_relationship_fields.py", file=sys.stderr)
            return 1
        return 0
    if current != fresh:
        OUT.write_text(fresh, encoding="utf-8")
        print(f"regenerated {OUT.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
