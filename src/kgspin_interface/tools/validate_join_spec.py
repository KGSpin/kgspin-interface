"""Operator-facing validation utility for join-spec lens YAML.

The target: a *non-technical
operator* runs this on a lens YAML and gets either a human-readable
success message or a specific, localized error — never a raw Python
stack trace.

Usage::

    python -m kgspin_interface.tools.validate_join_spec path/to/lens.yaml

Exit codes:
    0 — lens is valid (success summary printed to stdout).
    1 — lens is invalid (localized error report printed to stderr).
    2 — usage error (no path given).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from kgspin_interface.exceptions import JoinSpecValidationError
from kgspin_interface.join_spec.schema import format_success, validate_join_spec_yaml

_EXIT_OK = 0
_EXIT_INVALID = 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate a join-spec lens YAML file.",
    )
    parser.add_argument("lens", help="Path to the lens YAML file to validate.")
    args = parser.parse_args(argv)

    path = Path(args.lens)
    try:
        spec = validate_join_spec_yaml(path)
    except JoinSpecValidationError as exc:
        # The exception message IS the localized, human-readable report.
        sys.stderr.write(f"✗ {path}\n{exc}\n")
        return _EXIT_INVALID

    sys.stdout.write(format_success(spec, source=str(path)) + "\n")
    return _EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
