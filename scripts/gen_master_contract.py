"""Write ``src/kgspin_interface/schemas/master-contract-v1.json``: the master-contract
field sets, their digest, and the known-answer vectors (0.55.1).

The file is GENERATED; change it only by running this script. The content comes from
:func:`kgspin_interface.master_contract.render_master_contract_json`, so the vectors are
sealed by the same code consumers import; nothing is restated here.

Usage::

    uv run python scripts/gen_master_contract.py           # rewrite in place
    uv run python scripts/gen_master_contract.py --check   # exit 1 if out of sync
    uv run python scripts/gen_master_contract.py --list-inputs   # the files the output derives from

The ``vectors`` tests in ``tests/test_master_promotion_055.py`` assert the shipped file
equals this script's output.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))

OUT = REPO / "src" / "kgspin_interface" / "schemas" / "master-contract-v1.json"

#: The modules the field sets and the vectors are functions of: the master layer, the five
#: 0.54.0 carriers' modules (their master fields are listed), the id rule's helpers, and the
#: synthetic fixtures the vectors are built from. Every other module is outside.
INPUTS: tuple[str, ...] = tuple(f"src/kgspin_interface/{name}.py" for name in (
    "master_contract", "master_snapshot", "master_promotion", "master_diff",
    "provenance", "hashing", "exceptions", "testing",
    "extraction_record", "ingest", "master_binding", "source_links", "master_growth",
)) + ("scripts/gen_master_contract.py",)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 if out of sync")
    parser.add_argument("--list-inputs", action="store_true",
                        help="print the repo-relative input files, one per line, and exit")
    args = parser.parse_args(argv)
    if args.list_inputs:
        print("\n".join(INPUTS))
        return 0
    from kgspin_interface.master_contract import render_master_contract_json

    fresh = render_master_contract_json()
    current = OUT.read_text(encoding="utf-8") if OUT.is_file() else None
    if args.check:
        if current != fresh:
            print(f"{OUT.relative_to(REPO)} is out of sync with master_contract — run "
                  "scripts/gen_master_contract.py", file=sys.stderr)
            return 1
        return 0
    if current != fresh:
        OUT.write_text(fresh, encoding="utf-8")
        print(f"regenerated {OUT.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
