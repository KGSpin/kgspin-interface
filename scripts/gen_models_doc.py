"""Regenerate the export-derived regions of ``docs/models.md`` and ``README.md``.

The pinned public surface is ``kgspin_interface.__all__``. The hand-written
prose in both files drifted from it (the README pass of 2026-10-11 found the
version line two releases stale), so the parts that ARE derivable — the
version, the symbol count, and the per-module export index — are rendered
here, between marker comments, and nowhere else:

    <!-- BEGIN GENERATED: <region> (scripts/gen_models_doc.py) -->
    ...
    <!-- END GENERATED: <region> -->

Everything outside the markers stays hand-written. Each exported name is
attributed to the module ``__init__.py`` imports it from (read from the AST,
so constants and type aliases resolve too).

Usage::

    uv run python scripts/gen_models_doc.py           # rewrite in place
    uv run python scripts/gen_models_doc.py --check   # exit 1 if out of sync
    uv run python scripts/gen_models_doc.py --list-inputs   # the files the output derives from

``tests/test_models_doc_sync.py`` runs the ``--check`` path.
"""

from __future__ import annotations

import argparse
import ast
import re
import sys
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PACKAGE = REPO / "src" / "kgspin_interface"
INIT = PACKAGE / "__init__.py"
MODELS_DOC = REPO / "docs" / "models.md"
README = REPO / "README.md"
#: The README is also the PyPI project page, where a repo-relative link resolves
#: against pypi.org and breaks. Its generated links are therefore absolute.
README_LINK_BASE = "https://github.com/kgspin/kgspin-interface/blob/main/"

_MARKER = re.compile(
    r"(<!-- BEGIN GENERATED: (?P<name>[\w-]+) \(scripts/gen_models_doc\.py\) -->\n)"
    r"(?P<body>.*?)"
    r"(<!-- END GENERATED: (?P=name) -->)",
    re.DOTALL,
)


def _read_surface() -> tuple[str, list[str], dict[str, str]]:
    """Return ``(version, __all__, name -> source module)`` from ``__init__.py``."""
    tree = ast.parse(INIT.read_text(encoding="utf-8"))
    version: str | None = None
    exported: list[str] | None = None
    source: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module:
            for alias in node.names:
                source[alias.asname or alias.name] = node.module
        elif isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id == "__version__":
                version = ast.literal_eval(node.value)
            elif isinstance(target, ast.Name) and target.id == "__all__":
                exported = ast.literal_eval(node.value)
    if version is None or exported is None:
        raise SystemExit(f"{INIT}: __version__ / __all__ not found")
    return version, exported, source


def _module_file(module: str) -> Path | None:
    """The source file of ``kgspin_interface.a.b`` (``a/b.py`` or ``a/b/__init__.py``)."""
    prefix = "kgspin_interface."
    if module == "kgspin_interface":
        return INIT
    if not module.startswith(prefix):
        return None
    base = PACKAGE.joinpath(*module[len(prefix):].split("."))
    for candidate in (base.with_suffix(".py"), base / "__init__.py"):
        if candidate.is_file():
            return candidate
    return None


def list_inputs() -> list[str]:
    """Repo-relative paths the generated regions derive from: ``__init__.py`` and every
    module it imports an exported name from (the same AST walk :func:`render` uses)."""
    _, exported, source = _read_surface()
    files = {INIT}
    for name in exported:
        module_file = _module_file(source.get(name, "kgspin_interface"))
        if module_file is not None:
            files.add(module_file)
    return sorted(str(f.relative_to(REPO)) for f in files)


def _module_rel(module: str) -> str:
    """``kgspin_interface.a.b`` -> ``a.b`` (the package itself -> ``kgspin_interface``)."""
    prefix = "kgspin_interface."
    return module[len(prefix):] if module.startswith(prefix) else module


def _module_link(module: str, base: str) -> str:
    rel = _module_rel(module).replace(".", "/")
    path = PACKAGE / rel
    target = f"{rel}/" if path.is_dir() else f"{rel}.py"
    return f"[`{_module_rel(module)}`]({base}src/kgspin_interface/{target})"


def _grouped(exported: list[str], source: dict[str, str]) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = defaultdict(list)
    for name in exported:
        groups[source.get(name, "kgspin_interface")].append(name)
    return {mod: sorted(groups[mod], key=str.lower) for mod in sorted(groups)}


def render(region: str) -> str:
    version, exported, source = _read_surface()
    groups = _grouped(exported, source)
    summary = (
        f"**{version}** — {len(exported)} names in `__all__`, "
        f"from {len(groups)} modules."
    )
    if region == "models-header":
        return f"Generated from `__all__` at {summary} Full index: [Export index](#export-index).\n"
    if region == "models-index":
        lines = [
            "| Module | Exported names |",
            "|---|---|",
        ]
        for mod, names in groups.items():
            cell = ", ".join(f"`{n}`" for n in names)
            lines.append(f"| {_module_link(mod, '../')} | {cell} |")
        return "\n".join(lines) + "\n"
    if region == "readme-version":
        return f"Version: `{version}`.\n"
    if region == "readme-surface":
        lines = [
            f"Public surface at {summary} Per-symbol index: "
            f"[docs/models.md]({README_LINK_BASE}docs/models.md#export-index).",
            "",
            "| Module | Names |",
            "|---|---:|",
        ]
        for mod, names in groups.items():
            lines.append(f"| {_module_link(mod, README_LINK_BASE)} | {len(names)} |")
        return "\n".join(lines) + "\n"
    raise SystemExit(f"unknown generated region {region!r}")


def regenerate(text: str, path: Path) -> str:
    seen = 0

    def _sub(match: re.Match[str]) -> str:
        nonlocal seen
        seen += 1
        return f"{match.group(1)}{render(match.group('name'))}{match.group(4)}"

    out = _MARKER.sub(_sub, text)
    if not seen:
        raise SystemExit(f"{path}: no GENERATED markers found")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 if out of sync")
    parser.add_argument("--list-inputs", action="store_true",
                        help="print the repo-relative input files, one per line, and exit")
    args = parser.parse_args(argv)
    if args.list_inputs:
        print("\n".join(list_inputs()))
        return 0
    stale = []
    for path in (MODELS_DOC, README):
        current = path.read_text(encoding="utf-8")
        fresh = regenerate(current, path)
        if fresh != current:
            stale.append(path)
            if not args.check:
                path.write_text(fresh, encoding="utf-8")
    if args.check and stale:
        names = ", ".join(str(p.relative_to(REPO)) for p in stale)
        print(f"out of sync with __all__: {names} — run scripts/gen_models_doc.py")
        return 1
    if not args.check:
        for path in stale:
            print(f"regenerated {path.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
