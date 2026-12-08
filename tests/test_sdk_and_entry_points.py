"""Declared entry points and the SDK.

Fails when:

- a command in ``pyproject.toml [project.scripts]`` is not declared in
  ``kgspin_interface.cli.COMMANDS`` (or the reverse), or a command / subcommand has no
  job, reads or writes text, or calls code that does not exist;
- an SDK name has neither its own docstring nor a ``sdk.DOCS`` entry;
- a name of the public surface (``kgspin_interface.__all__``) or of the frozen
  cross-repo import census is missing from the SDK, or is a different object there;
- ``docs/ENTRY-POINTS.md`` differs from a fresh build.
"""

from __future__ import annotations

import importlib
import importlib.util
import json
import sys
import tomllib
from pathlib import Path

import pytest

import kgspin_interface
from kgspin_interface import cli, sdk

REPO = Path(__file__).resolve().parents[1]
CENSUS = json.loads(
    (REPO / "tests" / "fixtures" / "sdk-cross-repo-census-20261113.json").read_text("utf-8")
)

_SCRIPT = REPO / "scripts" / "gen_entry_points_doc.py"
_spec = importlib.util.spec_from_file_location("gen_entry_points_doc", _SCRIPT)
assert _spec is not None and _spec.loader is not None
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)


# --------------------------------------------------------------------------- commands


def test_project_scripts_match_declared_commands() -> None:
    pyproject = tomllib.loads((REPO / "pyproject.toml").read_text("utf-8"))
    scripts = pyproject["project"]["scripts"]
    assert set(scripts) == {c.name for c in cli.COMMANDS}
    for name, target in scripts.items():
        module, _, func = target.partition(":")
        assert module == "kgspin_interface.cli"
        assert callable(getattr(cli, func)), target
        # the function dispatches to the command it is declared as
        assert name in (getattr(cli, func).__doc__ or ""), target


def test_new_command_names_follow_the_fleet_pattern() -> None:
    # New commands are named kgspin-<repo>-<job>.
    for command in cli.COMMANDS:
        assert command.name.startswith("kgspin-interface-"), command.name


@pytest.mark.parametrize("command", cli.COMMANDS, ids=lambda c: c.name)
def test_every_command_and_subcommand_has_help(command: cli.Command) -> None:
    assert command.job.strip()
    assert command.subcommands
    names = [s.name for s in command.subcommands]
    assert len(names) == len(set(names))
    for sub in command.subcommands:
        assert sub.job.strip() and sub.reads.strip() and sub.writes.strip(), sub.name
        assert (sub.module is None) != (sub.script is None), sub.name
        if sub.module is not None:
            assert callable(importlib.import_module(sub.module).main), sub.module
        else:
            assert (REPO / str(sub.script)).is_file(), sub.script
    help_text = cli.build_parser(command).format_help()
    for sub in command.subcommands:
        assert sub.name in help_text


@pytest.mark.parametrize("command", cli.COMMANDS, ids=lambda c: c.name)
def test_command_help_exits_zero(command: cli.Command, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        cli.dispatch(command.name, ["--help"])
    assert exc.value.code == 0
    assert command.job in capsys.readouterr().out


def test_unknown_subcommand_is_a_usage_error() -> None:
    with pytest.raises(SystemExit) as exc:
        cli.dispatch("kgspin-interface-validate", ["no-such-job"])
    assert exc.value.code == 2


def test_arguments_pass_through_to_the_existing_tool(tmp_path: Path) -> None:
    out = tmp_path / "bundle-schema.json"
    assert cli.dispatch("kgspin-interface-schema", ["bundle", str(out)]) == 0
    from kgspin_interface.tools import export_bundle_schema

    direct = tmp_path / "direct.json"
    assert export_bundle_schema.main([str(direct)]) == 0
    assert out.read_bytes() == direct.read_bytes()


def test_existing_tool_exit_codes_are_preserved(tmp_path: Path) -> None:
    missing = tmp_path / "absent.json"
    assert cli.dispatch("kgspin-interface-validate", ["bundle", str(missing)]) == 2


# --------------------------------------------------------------------------- SDK


def test_every_sdk_name_is_documented() -> None:
    undocumented = []
    for name in sdk.__all__:
        try:
            assert sdk.describe(name).strip()
        except LookupError:
            undocumented.append(name)
    assert not undocumented, f"no docstring and no sdk.DOCS entry: {undocumented}"


def test_docs_table_names_only_exported_names() -> None:
    assert set(sdk.DOCS) <= set(sdk.__all__)


def test_sdk_exports_are_unique_and_resolve() -> None:
    assert len(sdk.__all__) == len(set(sdk.__all__))
    for name in sdk.__all__:
        assert hasattr(sdk, name), name


def test_sdk_covers_the_public_surface_with_the_same_objects() -> None:
    for name in kgspin_interface.__all__:
        assert name in sdk.__all__, name
        assert getattr(sdk, name) is getattr(kgspin_interface, name), name


def test_sdk_covers_every_cross_repo_import_of_the_census() -> None:
    missing = []
    for row in CENSUS["resolving"]:
        name, module = row["name"], row["module"]
        if name not in sdk.__all__:
            missing.append(f"{module}.{name}")
            continue
        mod = importlib.import_module(module)
        original = (
            getattr(mod, name)
            if hasattr(mod, name)
            else importlib.import_module(f"{module}.{name}")
        )
        assert getattr(sdk, name) is original, f"{module}.{name}"
    assert not missing, f"imported by a sibling repo but not in the SDK: {missing}"


def test_census_unresolved_names_are_still_absent() -> None:
    # These imported names no longer exist here. If one starts resolving, the
    # census must be re-taken.
    for row in CENSUS["unresolved"]:
        try:
            mod = importlib.import_module(row["module"])
        except ModuleNotFoundError:
            continue
        assert not hasattr(mod, row["name"]), row


def test_private_name_is_flagged_as_a_contract_gap() -> None:
    assert "_first_token" in sdk.__all__
    assert "CONTRACT GAP" in sdk.describe("_first_token")


# --------------------------------------------------------------------------- document


@pytest.mark.skipif(
    sys.version_info < (3, 12),
    reason="argparse lays out subcommand help differently before 3.12; the document is generated on 3.12+",
)
def test_entry_points_document_is_current() -> None:
    assert gen.OUT.read_text("utf-8") == gen.render(), (
        "docs/ENTRY-POINTS.md is stale: run `kgspin-interface-generate entry-points`"
    )


def test_entry_points_document_names_every_command_and_sdk_name() -> None:
    text = gen.render()
    for command in cli.COMMANDS:
        assert f"### `{command.name}`" in text
        for sub in command.subcommands:
            assert f"| `{sub.name}` |" in text
    for name in sdk.__all__:
        assert f"- `{name}` — " in text, name
