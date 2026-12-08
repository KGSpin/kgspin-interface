"""``docs/models.md`` and ``README.md`` stay in sync with ``__all__``.

0.46.0. The ``__all__``-derived regions
are rendered by ``scripts/gen_models_doc.py``; this runs its ``--check`` and
pins that every exported name appears in the models-doc export index.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import kgspin_interface

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "gen_models_doc.py"
_spec = importlib.util.spec_from_file_location("gen_models_doc", _SCRIPT)
assert _spec is not None and _spec.loader is not None
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)


def test_generated_regions_are_in_sync() -> None:
    assert gen.main(["--check"]) == 0, "run: uv run python scripts/gen_models_doc.py"


def test_every_export_is_in_the_index() -> None:
    index = gen.render("models-index")
    for name in kgspin_interface.__all__:
        assert f"`{name}`" in index, f"{name} missing from the export index"


def test_version_regions_track_the_package() -> None:
    version = kgspin_interface.__version__
    assert gen.render("readme-version") == f"Version: `{version}`.\n"
    assert f"**{version}**" in gen.render("models-header")
    assert f"Version: `{version}`." in gen.README.read_text(encoding="utf-8")


def test_every_export_resolves_to_its_source_module() -> None:
    # The AST attribution must not fall back for any name: each one is
    # imported from a named submodule.
    _, exported, source = gen._read_surface()
    assert set(exported) <= set(source)
    assert len(exported) == len(set(exported)), "duplicate name in __all__"
