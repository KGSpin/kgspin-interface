#!/usr/bin/env python3
"""Per-feature ablation runner — the experiment-ready counts table.

Serializes a fixture payload with exactly one extraction-batch flag ON (or
all OFF) and counts how many populated instances of that feature's fields
survive. One row per feature:

| Row | Counts |
|---|---|
| `wg9_temporal_populated_count`     | populated `transaction_time` + `assertion_time` |
| `wg10_provenance_stamps_count`     | individual per-field stamps inside `provenance_stamp` |
| `wg11_assertion_semantics_count`   | populated `assertion_semantics` containers |
| `prd057_typed_metadata_count`      | populated `typed_metadata` containers |

Usage::

    python scripts/demo/ablation.py --feature all --flag ON
    python scripts/demo/ablation.py --feature wg9 --flag OFF
    python scripts/demo/ablation_wg9.py --flag ON

Ablation semantics: each feature is measured **in isolation** — its own flag
ON, the other three OFF — so a row cannot be inflated by a neighbouring
feature. With `--flag OFF` every row must read 0; that is the negative
control, and it is as much a part of the experiment as the positive case.

**This is a mechanical counts runner, not a scored experiment.** It reports
field-population counts over a fixture. It makes no statistical claim, and it
is not a substitute for a pre-registered experiment design.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(_REPO_ROOT / "src"))

from kgspin_interface.config.flags import ExtractionFlags  # noqa: E402
from kgspin_interface.graph_store import GraphView  # noqa: E402
from kgspin_interface.serializers.defaults import serialize_gated  # noqa: E402

DEFAULT_FIXTURE = _REPO_ROOT / "tests" / "fixtures" / "demo_entity.json"

FEATURES: dict[str, dict[str, Any]] = {
    "wg9": {
        "flag_attr": "wg9_temporal",
        "row": "wg9_temporal_populated_count",
        "fields": ("transaction_time", "assertion_time"),
        "mode": "occurrences",
    },
    "wg10": {
        "flag_attr": "wg10_provenance",
        "row": "wg10_provenance_stamps_count",
        "fields": ("provenance_stamp",),
        "mode": "mapping_entries",
    },
    "wg11": {
        "flag_attr": "wg11_assertion",
        "row": "wg11_assertion_semantics_count",
        "fields": ("assertion_semantics",),
        "mode": "occurrences",
    },
    "prd057": {
        "flag_attr": "prd057_metadata",
        "row": "prd057_typed_metadata_count",
        "fields": ("typed_metadata",),
        "mode": "occurrences",
    },
}


def _count(node: Any, fields: tuple[str, ...], mode: str) -> int:
    """Recursively count populated occurrences of `fields` in `node`."""
    total = 0
    if isinstance(node, dict):
        for key, value in node.items():
            if key in fields and value not in (None, {}, []):
                total += len(value) if mode == "mapping_entries" else 1
            total += _count(value, fields, mode)
    elif isinstance(node, list):
        for item in node:
            total += _count(item, fields, mode)
    return total


def run_feature(view: GraphView, feature: str, flag_on: bool) -> tuple[str, int]:
    """Serialize with only this feature's flag set, and count its fields."""
    spec = FEATURES[feature]
    flags = ExtractionFlags(**{spec["flag_attr"]: True}) if flag_on else ExtractionFlags()
    payload = serialize_gated(view, flags)
    return spec["row"], _count(payload, spec["fields"], spec["mode"])


def main(argv: list[str] | None = None, *, default_feature: str = "all") -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--feature",
        default=default_feature,
        choices=[*FEATURES, "all"],
        help="which feature to ablate (default: %(default)s)",
    )
    parser.add_argument(
        "--flag",
        default="ON",
        choices=["ON", "OFF"],
        help="the ablated feature's flag state (default: %(default)s)",
    )
    parser.add_argument(
        "--fixture",
        type=Path,
        default=DEFAULT_FIXTURE,
        help="payload to process (default: %(default)s)",
    )
    args = parser.parse_args(argv)

    view = GraphView.model_validate(json.loads(args.fixture.read_text("utf-8")))
    features = list(FEATURES) if args.feature == "all" else [args.feature]
    flag_on = args.flag == "ON"

    print(f"fixture: {args.fixture.relative_to(_REPO_ROOT)}")
    print(f"flag state: {args.flag} (ablated feature only; others forced OFF)")
    print()
    print("| row | count |")
    print("|---|---|")
    rows = [run_feature(view, feature, flag_on) for feature in features]
    for row, count in rows:
        print(f"| {row} | {count} |")
    print()
    for row, count in rows:
        print(f"{row} = {count}")

    if flag_on and any(count < 1 for _, count in rows):
        print("\nFAIL: a flag-ON row is 0 — the feature is not experiment-ready.")
        return 1
    if not flag_on and any(count != 0 for _, count in rows):
        print("\nFAIL: a flag-OFF row is non-zero — the gate leaked.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
