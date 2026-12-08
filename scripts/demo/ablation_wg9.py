#!/usr/bin/env python3
"""WG-9 ablation runner — a named entry point onto `ablation.py`.

Exists so the WG-9 ablation is one command::

    python scripts/demo/ablation_wg9.py --flag ON

Everything it does lives in `ablation.py`; this only pins `--feature wg9`.
The other three features are reachable from the same runner
(`ablation.py --feature wg10|wg11|prd057|all`) rather than through four
copies of this file.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ablation import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(default_feature="wg9"))
