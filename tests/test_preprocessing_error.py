"""`PreprocessingError` lives beside the plugin contract.

The package also names no retired error package.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import kgspin_interface
from kgspin_interface.plugin import PreprocessingError

_ROOT = Path(__file__).resolve().parents[1]


def test_is_exported_beside_the_plugin_contract() -> None:
    assert kgspin_interface.PreprocessingError is PreprocessingError
    assert "PreprocessingError" in kgspin_interface.__all__
    assert issubclass(PreprocessingError, Exception)


def test_message_and_context() -> None:
    err = PreprocessingError("cannot strip markup", context={"stage": "parse"})
    assert str(err) == "cannot strip markup"
    assert err.context == {"stage": "parse"}
    assert PreprocessingError("m").context == {}


def test_context_is_copied() -> None:
    src = {"stage": "parse"}
    err = PreprocessingError("m", context=src)
    src["stage"] = "changed"
    assert err.context == {"stage": "parse"}


def test_context_is_keyword_only() -> None:
    with pytest.raises(TypeError):
        PreprocessingError("m", {"stage": "parse"})  # type: ignore[misc]


def test_no_source_file_imports_the_retired_error_package() -> None:
    offenders = []
    for path in sorted((_ROOT / "src" / "kgspin_interface").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            offenders += [f"{path}: {n}" for n in names if n.split(".")[0] == "kgspin_errors"]
    assert offenders == []


def test_pyproject_does_not_name_the_retired_error_package() -> None:
    text = (_ROOT / "pyproject.toml").read_text(encoding="utf-8").lower()
    assert "kgspin-errors" not in text and "kgspin_errors" not in text
