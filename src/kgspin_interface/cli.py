"""kgspin_interface.cli — the declared commands of kgspin-interface.

One command per job, declared in ``pyproject.toml [project.scripts]``; variants are
subcommands. This module only parses the command line and calls code that already
exists — the ``kgspin_interface.tools.*`` modules or the repo's ``scripts/`` files —
unchanged. Every argument after the subcommand is passed through untouched, so each
tool's own flags work exactly as they do under ``python -m …`` / ``python scripts/…``,
and those forms keep working too.

``kgspin-interface-generate`` and ``kgspin-interface-demo`` run files under the repo's
``scripts/`` tree, which is not shipped in the wheel: they work from a clone (the
editable install every sibling repo uses) and exit 2 with a one-line message elsewhere.

The :data:`COMMANDS` table is the single declaration: the parsers, the help text and
``docs/ENTRY-POINTS.md`` (``scripts/gen_entry_points_doc.py``) are all built from it.
"""

from __future__ import annotations

import argparse
import importlib
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

#: The repo root when this package is imported from a clone (``src/kgspin_interface/``).
REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Subcommand:
    """One variant of a job: what it does, what it reads, what it writes, and the
    existing code it calls (``module`` — a ``kgspin_interface`` module whose
    ``main(argv)`` is called — or ``script`` — a repo-relative ``scripts/`` file run
    with this interpreter, ``script_args`` prepended to the passed-through arguments)."""

    name: str
    job: str
    reads: str
    writes: str
    module: str | None = None
    script: str | None = None
    script_args: tuple[str, ...] = ()

    @property
    def target(self) -> str:
        """The existing entry point this subcommand calls, as a person would type it."""
        if self.module is not None:
            return f"python -m {self.module}"
        return " ".join(["python", str(self.script), *self.script_args])


@dataclass(frozen=True)
class Command:
    """One job: a console script declared in ``pyproject.toml [project.scripts]``."""

    name: str
    job: str
    subcommands: tuple[Subcommand, ...] = field(default_factory=tuple)
    clone_only: bool = False


COMMANDS: tuple[Command, ...] = (
    Command(
        name="kgspin-interface-validate",
        job="Check an operator's on-disk config file against the typed contract before it is used.",
        subcommands=(
            Subcommand(
                name="bundle",
                job="Report out-of-range tunings in a bundle.json against the Bundle schema.",
                reads="a bundle.json file (path argument)",
                writes="a report on stdout; exit 0 valid, 1 out-of-range tunings, 2 unreadable",
                module="kgspin_interface.tools.audit_bundle",
            ),
            Subcommand(
                name="installation",
                job="Report out-of-range tunings in an installation config (YAML or JSON).",
                reads="an installation config file (YAML needs PyYAML)",
                writes="a report on stdout; exit 0 valid, 1 out-of-range tunings, 2 unreadable",
                module="kgspin_interface.tools.audit_installation",
            ),
            Subcommand(
                name="join-spec",
                job="Validate a join-spec lens YAML and explain any error in plain words.",
                reads="a lens YAML file",
                writes="a success summary on stdout or a localized error on stderr; exit 0/1/2",
                module="kgspin_interface.tools.validate_join_spec",
            ),
        ),
    ),
    Command(
        name="kgspin-interface-schema",
        job="Publish a contract model as a stable, diffable JSON Schema for non-Python consumers.",
        subcommands=(
            Subcommand(
                name="bundle",
                job="Export the Bundle JSON Schema (sorted keys, trailing newline).",
                reads="the installed kgspin_interface.bundle.Bundle model",
                writes="JSON Schema on stdout, or to the OUT path argument",
                module="kgspin_interface.tools.export_bundle_schema",
            ),
            Subcommand(
                name="join-spec",
                job="Export the JoinSpec JSON Schema (sorted keys, trailing newline).",
                reads="the installed kgspin_interface.join_spec.JoinSpec model",
                writes="JSON Schema on stdout, or to the OUT path argument",
                module="kgspin_interface.tools.export_join_spec_schema",
            ),
        ),
    ),
    Command(
        name="kgspin-interface-generate",
        job="Regenerate this repo's generated and derived artifacts from their generators.",
        clone_only=True,
        subcommands=(
            Subcommand(
                name="models-doc",
                job="Rewrite the generated export-index regions of docs/models.md and README.md.",
                reads="src/kgspin_interface/__init__.py (AST); --check / --list-inputs supported",
                writes="docs/models.md, README.md (generated regions only)",
                script="scripts/gen_models_doc.py",
            ),
            Subcommand(
                name="master-contract",
                job="Rewrite the master-contract field sets, digest and known-answer vectors.",
                reads="kgspin_interface.master_contract; --check / --list-inputs supported",
                writes="the master-contract-v1 vectors file in src/kgspin_interface/schemas/",
                script="scripts/gen_master_contract.py",
            ),
            Subcommand(
                name="relationship-fields",
                job="Rewrite the experimental relationship-fields JSON Schemas and vectors.",
                reads="kgspin_interface.relationship_fields; --check / --list-inputs supported",
                writes="the relationship-fields-v0 file in src/kgspin_interface/schemas/",
                script="scripts/gen_relationship_fields.py",
            ),
            Subcommand(
                name="domain-schema-keys",
                job="Re-vendor the domain-bundle dictionary's field paths and value types.",
                reads="the sibling kgspin-blueprint dictionary (--dictionary to override)",
                writes="src/kgspin_interface/schemas/domain-schema-keys.json (--out to override)",
                script="scripts/generators/generate_domain_schema_key_index.py",
            ),
            Subcommand(
                name="entry-points",
                job="Rewrite docs/ENTRY-POINTS.md from these commands and the SDK docs.",
                reads="kgspin_interface.cli.COMMANDS, kgspin_interface.sdk; --check supported",
                writes="docs/ENTRY-POINTS.md",
                script="scripts/gen_entry_points_doc.py",
            ),
            Subcommand(
                name="baseline-fixture",
                job="Rewrite the pre-batch serialization baseline the flag-OFF tests compare to.",
                reads="the maximal extraction-batch fixture payload (scripts/demo/payload.py)",
                writes="tests/fixtures/baseline-pre-batch.json and its .sha256",
                script="scripts/demo/serialize_maximal.py",
                script_args=("--emit-baseline",),
            ),
        ),
    ),
    Command(
        name="kgspin-interface-demo",
        job="Re-run a release's demo or experiment and print its evidence.",
        clone_only=True,
        subcommands=(
            Subcommand(
                name="serialize-maximal",
                job="Serialize the maximal extraction-batch payload at a flag state (--flags).",
                reads="the fixture payload (scripts/demo/payload.py)",
                writes="JSON on stdout",
                script="scripts/demo/serialize_maximal.py",
            ),
            Subcommand(
                name="ablation",
                job="Per-feature extraction-batch ablation counts (--feature, --flag).",
                reads="the fixture payload (scripts/demo/payload.py)",
                writes="a counts table on stdout",
                script="scripts/demo/ablation.py",
            ),
            Subcommand(
                name="ablation-wg9",
                job="The wg9 ablation (ablation pinned to --feature wg9).",
                reads="the fixture payload (scripts/demo/payload.py)",
                writes="a counts table on stdout",
                script="scripts/demo/ablation_wg9.py",
            ),
            Subcommand(
                name="evidence-status-046",
                job="0.46.0 demo: a 0.45-shaped and a 0.46 EvidenceProvenance payload.",
                reads="nothing (synthetic values)",
                writes="two JSON payloads on stdout",
                script="scripts/demo/evidence_status_046.py",
            ),
            Subcommand(
                name="ingest-read-back-057",
                job="0.57.0 demo: ingest-then-read cases against the in-memory fake.",
                reads="the in-memory fake",
                writes="evidence on stdout",
                script="scripts/demo/ingest_read_back_057.py",
            ),
            Subcommand(
                name="nativebundle-cutover",
                job="The plugin-facing tunables contract, end to end.",
                reads="$KGSPIN_COMPILED_ARTIFACT or --artifact (synthetic artifact when absent)",
                writes="evidence on stdout",
                script="scripts/demo/nativebundle_cutover_demo.py",
            ),
        ),
    ),
)

COMMANDS_BY_NAME: dict[str, Command] = {c.name: c for c in COMMANDS}


def subcommand_help(sub: Subcommand) -> str:
    """The help text of one subcommand: the job, what it reads, what it writes, and the
    existing entry point it calls."""
    return f"{sub.job}\n\nreads:  {sub.reads}\nwrites: {sub.writes}\ncalls:  {sub.target} [ARGS...]"


def build_parser(command: Command) -> argparse.ArgumentParser:
    """The argument parser of one declared command (one sub-parser per subcommand; the
    sub-parsers take no options of their own and pass every remaining argument on)."""
    clone = (
        "\n\nRuns files under the repo's scripts/ tree: works from a clone (editable "
        "install), not from a wheel."
        if command.clone_only
        else ""
    )
    parser = argparse.ArgumentParser(
        prog=command.name,
        description=command.job + clone,
        epilog="Run '%(prog)s SUBCOMMAND --help' for a subcommand's reads/writes and the "
        "tool's own options.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subs = parser.add_subparsers(dest="subcommand", metavar="SUBCOMMAND", required=True)
    for sub in command.subcommands:
        p = subs.add_parser(
            sub.name,
            help=sub.job,
            description=subcommand_help(sub),
            formatter_class=argparse.RawDescriptionHelpFormatter,
            add_help=False,
        )
        p.add_argument("args", nargs=argparse.REMAINDER, help="passed to the tool unchanged")
    return parser


def _run(sub: Subcommand, args: list[str]) -> int:
    if sub.module is not None:
        main: Callable[[list[str] | None], int] = importlib.import_module(sub.module).main
        try:
            return int(main(args) or 0)
        except SystemExit as exc:  # argparse --help / usage errors inside the tool
            return exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
    assert sub.script is not None
    path = REPO_ROOT / sub.script
    if not path.is_file():
        print(
            f"{sub.name}: {sub.script} not found under {REPO_ROOT} — this command needs a "
            "kgspin-interface clone (scripts/ is not shipped in the wheel)",
            file=sys.stderr,
        )
        return 2
    return subprocess.run([sys.executable, str(path), *sub.script_args, *args]).returncode


def dispatch(command_name: str, argv: Sequence[str] | None = None) -> int:
    """Parse ``argv`` for the declared command ``command_name`` and run it."""
    command = COMMANDS_BY_NAME[command_name]
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser(command)
    # Only the subcommand is parsed here; everything after it belongs to the tool
    # (argparse's REMAINDER would stop at a leading ``--flag``).
    ns = parser.parse_args(argv[:1])
    sub = next(s for s in command.subcommands if s.name == ns.subcommand)
    rest = argv[1:]
    if rest and rest[0] in ("-h", "--help"):
        subparsers = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
        print(subparsers.choices[sub.name].format_help())
        print("--- the tool's own help ---", flush=True)
    return _run(sub, rest)


def validate(argv: Sequence[str] | None = None) -> int:
    """``kgspin-interface-validate``: check an operator's config file against the contract."""
    return dispatch("kgspin-interface-validate", argv)


def schema(argv: Sequence[str] | None = None) -> int:
    """``kgspin-interface-schema``: export a contract model's JSON Schema."""
    return dispatch("kgspin-interface-schema", argv)


def generate(argv: Sequence[str] | None = None) -> int:
    """``kgspin-interface-generate``: regenerate this repo's generated artifacts (clone only)."""
    return dispatch("kgspin-interface-generate", argv)


def demo(argv: Sequence[str] | None = None) -> int:
    """``kgspin-interface-demo``: re-run a release's demo (clone only)."""
    return dispatch("kgspin-interface-demo", argv)
