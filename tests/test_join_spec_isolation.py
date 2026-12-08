"""Isolation tests for the join-spec contract.

The join-spec contract is the LEAF
layer. It must never import the loom engine or the demo app, and
`capabilities.py` + the engine-adapter Protocol must import ONLY stdlib
+ Pydantic + kgspin-interface types.

Two layers of enforcement:
1. An in-process AST scan of every module under `join_spec/` (parses
   imports — stronger than a grep over source text).
2. The FORMAL dependency tool — ruff's `flake8-tidy-imports` banned-api
   rule (TID251) configured in pyproject.toml. We run `ruff check` to
   prove the project is clean AND that the rule actually fires on a
   banned import.
"""

from __future__ import annotations

import ast
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
JOIN_SPEC_DIR = REPO_ROOT / "src" / "kgspin_interface" / "join_spec"

BANNED_ROOTS = {"kgspin_loom", "kgspin_demo", "kgspin_demo_app"}

# capabilities.py + the engine-adapter Protocol may import ONLY these.
_STDLIB = set(sys.stdlib_module_names)
ALLOWED_ROOTS = _STDLIB | {"pydantic", "kgspin_interface"}


def _module_files() -> list[Path]:
    return sorted(JOIN_SPEC_DIR.glob("*.py"))


def _imported_roots(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def test_no_join_spec_module_imports_engine_or_demo():
    offenders = {}
    for path in _module_files():
        banned = _imported_roots(path) & BANNED_ROOTS
        if banned:
            offenders[path.name] = banned
    assert not offenders, f"join_spec modules import banned packages: {offenders}"


def test_capabilities_imports_only_stdlib_pydantic_interface():
    path = JOIN_SPEC_DIR / "capabilities.py"
    disallowed = _imported_roots(path) - ALLOWED_ROOTS
    assert not disallowed, (
        f"capabilities.py imports outside stdlib+pydantic+kgspin_interface: {disallowed}"
    )


def test_models_imports_only_stdlib_pydantic_interface():
    path = JOIN_SPEC_DIR / "models.py"
    disallowed = _imported_roots(path) - ALLOWED_ROOTS
    assert not disallowed, f"models.py imports unexpected packages: {disallowed}"


# --- the formal dependency tool (ruff banned-api / TID251) ---

_RUFF = shutil.which("ruff")


@pytest.mark.skipif(_RUFF is None, reason="ruff not on PATH")
def test_ruff_banned_api_passes_on_join_spec():
    result = subprocess.run(
        [_RUFF, "check", "--select", "TID251", str(JOIN_SPEC_DIR)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, f"ruff TID251 flagged join_spec:\n{result.stdout}"


@pytest.mark.skipif(_RUFF is None, reason="ruff not on PATH")
def test_ruff_banned_api_rule_actually_fires():
    # Prove the rule is live: a probe importing the loom engine must be
    # flagged by the configured banned-api rule.
    result = subprocess.run(
        [_RUFF, "check", "--select", "TID251", "--stdin-filename", "probe.py", "-"],
        cwd=REPO_ROOT,
        input="import kgspin_loom\n",
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0, "banned-api rule did not fire on `import kgspin_loom`"
    assert "TID251" in result.stdout
