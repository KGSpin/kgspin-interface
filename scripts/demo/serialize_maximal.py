#!/usr/bin/env python3
"""Serialize the maximal extraction-batch payload at a given flag state.

The flag-OFF invisibility demo:

    $ python scripts/demo/serialize_maximal.py --flags OFF \\
        | diff - tests/fixtures/baseline-pre-batch.json     # 0 lines
    $ python scripts/demo/serialize_maximal.py --flags OFF | shasum -a 256

The payload fed in has **every** extraction-batch field populated. With the
flags OFF the output is byte-identical to `tests/fixtures/baseline-pre-batch.json`
— a payload built without those fields at all and dumped with a plain
`model_dump()`. That equality is the product promise: downstream consumers
see no diff until someone turns a knob on.

`--emit-baseline` regenerates that fixture. Run it only when a *pre-batch*
field legitimately changes; if it starts producing a diff for any other
reason, the invisibility contract has been broken and the fixture is the
evidence, not the problem.

Output is `sort_keys=True, indent=2` with a trailing newline so the bytes are
stable across runs and the hash is meaningful.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from payload import build_maximal  # noqa: E402

from kgspin_interface.config.flags import (  # noqa: E402
    EXTRACTION_FLAG_NAMES,
    EXTRACTION_FLAG_PREFIX,
    ExtractionFlags,
)
from kgspin_interface.serializers.defaults import strip_gated  # noqa: E402

BASELINE_PATH = _REPO_ROOT / "tests" / "fixtures" / "baseline-pre-batch.json"
BASELINE_SHA_PATH = BASELINE_PATH.with_suffix(".json.sha256")

_SHORT_NAMES = tuple(
    name.removeprefix(EXTRACTION_FLAG_PREFIX) for name in EXTRACTION_FLAG_NAMES
)


def parse_flags(spec: str) -> ExtractionFlags:
    """Parse `OFF` / `ON` / a comma-separated list of short flag names."""
    token = spec.strip()
    if token.upper() == "OFF":
        return ExtractionFlags()
    if token.upper() == "ON":
        return ExtractionFlags.all_on()

    requested = [part.strip() for part in token.split(",") if part.strip()]
    unknown = [name for name in requested if name not in _SHORT_NAMES]
    if unknown:
        raise SystemExit(
            f"unknown flag(s): {', '.join(unknown)}; "
            f"expected OFF, ON, or a comma-separated subset of "
            f"{', '.join(_SHORT_NAMES)}"
        )
    return ExtractionFlags(**dict.fromkeys(requested, True))


def render(flags: ExtractionFlags) -> str:
    """The maximal payload, gated by `flags`, as deterministic JSON text."""
    gated = strip_gated(build_maximal(with_batch_fields=True), flags)
    return json.dumps(gated, sort_keys=True, indent=2) + "\n"


# The pre-batch key set, written out BY HAND on purpose.
#
# Do not replace this with an import of `GATED_FIELDS`. The baseline is the
# independent oracle the gating code is checked against; deriving it from the
# thing under test would make the byte-identity check circular and it would
# pass even if the registry drifted.
_POST_BATCH_KEYS = frozenset(
    {
        "transaction_time",
        "assertion_time",
        "provenance_stamp",
        "assertion_semantics",
        "typed_metadata",
    }
)


def _without_post_batch_keys(node: object) -> object:
    """Recursively delete every key this batch introduced.

    Reconstructs what 0.32.0 would have emitted for the same inputs. The DTOs
    now *have* these fields, so a plain `model_dump()` of a payload that never
    set them still emits them as `null` — which is precisely the leakage the
    contract forbids, and precisely what the baseline must not contain.
    """
    if isinstance(node, dict):
        return {
            key: _without_post_batch_keys(value)
            for key, value in node.items()
            if key not in _POST_BATCH_KEYS
        }
    if isinstance(node, list):
        return [_without_post_batch_keys(item) for item in node]
    return node


def render_baseline() -> str:
    """The pre-batch payload: built WITHOUT the new fields, keys removed by hand.

    Never calls `strip_gated` — see `_POST_BATCH_KEYS`.
    """
    pre_batch = _without_post_batch_keys(build_maximal(with_batch_fields=False))
    return json.dumps(pre_batch, sort_keys=True, indent=2) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--flags",
        default="OFF",
        help=(
            "OFF (default), ON, or a comma-separated subset of "
            f"{{{', '.join(_SHORT_NAMES)}}}"
        ),
    )
    parser.add_argument(
        "--emit-baseline",
        action="store_true",
        help=(
            "rewrite tests/fixtures/baseline-pre-batch.json (+ .sha256) from "
            "the pre-batch payload instead of printing"
        ),
    )
    args = parser.parse_args(argv)

    if args.emit_baseline:
        import hashlib

        text = render_baseline()
        BASELINE_PATH.parent.mkdir(parents=True, exist_ok=True)
        BASELINE_PATH.write_text(text, encoding="utf-8")
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        BASELINE_SHA_PATH.write_text(f"{digest}  baseline-pre-batch.json\n", encoding="utf-8")
        print(f"wrote {BASELINE_PATH.relative_to(_REPO_ROOT)}", file=sys.stderr)
        print(f"wrote {BASELINE_SHA_PATH.relative_to(_REPO_ROOT)}", file=sys.stderr)
        print(digest)
        return 0

    sys.stdout.write(render(parse_flags(args.flags)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
