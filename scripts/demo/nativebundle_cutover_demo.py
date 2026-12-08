#!/usr/bin/env python3
"""Demo — the plugin-facing tunables contract, end to end.

Four steps, each printed verbatim.

**The artifact path is INJECTED at run time**, from ``$KGSPIN_COMPILED_ARTIFACT``
or ``--artifact``. This package ships no artifact and names none: kgspin-
interface is domain-agnostic, so a default path here would be one
consumer's domain wired into the contract layer — and a committed fixture
pointing at one would be the same thing through a back door.
With no path supplied, step 3 runs against the SYNTHETIC artifact the committed
tests use, and says so.

Usage::

    KGSPIN_COMPILED_ARTIFACT=/path/to/bundle.json \\
        uv run python scripts/demo/nativebundle_cutover_demo.py
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO))

from kgspin_interface.bundle import (  # noqa: E402
    NATIVE_TUNABLES,
    CompiledArtifactReader,
    read_compiled_artifact,
)
from kgspin_interface.exceptions import UndeclaredContractFieldError  # noqa: E402
from kgspin_interface.plugin import (  # noqa: E402
    BasePlugin,
    DocumentMetadata,
    FlowIdentity,
    PluginContext,
    SievePlugin,
    assert_plugin_contract,
)
from kgspin_interface.schema_dictionary import domain_schema_version  # noqa: E402


def rule(title: str) -> None:
    print(f"\n{'=' * 78}\n{title}\n{'=' * 78}")


def _levers_per_predicate(artifact: CompiledArtifactReader) -> dict[str, int]:
    return {p: len(levers) for p, levers in artifact.relationship_precision.items()}


# --- step 1 ------------------------------------------------------------------


def ac1() -> None:
    rule("Step 1 — no engine internal is named anywhere in src/")
    pattern = r"ExtractionBundle\|execution\.extractor\|_bundle_types"
    result = subprocess.run(
        ["grep", "-rn", pattern, "src/"],
        cwd=REPO,
        capture_output=True,
        text=True,
    )
    hits = [line for line in result.stdout.splitlines() if line.strip()]
    print(f'$ grep -rn "{pattern}" src/')
    print(result.stdout or "(no output)")
    print(f"exit status: {result.returncode}   matches: {len(hits)}")
    print("RESULT: PASS" if not hits else f"RESULT: FAIL — {len(hits)} match(es)")


# --- step 2 ------------------------------------------------------------------


class _DeadFieldPlugin(BasePlugin):
    """A plugin written against the pre-cutover contract — the planted case."""

    name = "planted-legacy-plugin"
    version = "1.0.0"
    reads = ("entity_anchors", "gazetteer_source", "honorifics_extension")


def ac2() -> None:
    rule("Step 2 — the contract field list, and a planted dead field REFUSED")
    print(f"domain-bundle dictionary of record: v{domain_schema_version()}")
    print(f"tunables on the plugin-facing contract: {len(NATIVE_TUNABLES)}\n")
    width = max(len(t.name) for t in NATIVE_TUNABLES)
    for tunable in NATIVE_TUNABLES:
        print(f"  {tunable.name:<{width}}  <- {tunable.schema_paths[0]}")
        for extra in tunable.schema_paths[1:]:
            print(f"  {'':<{width}}     {extra}")

    print("\n-- planting a dead field on a plugin and loading it --")
    print(f"  plugin {_DeadFieldPlugin.name!r} declares "
          f"reads={_DeadFieldPlugin.reads}")
    try:
        assert_plugin_contract(_DeadFieldPlugin)
    except UndeclaredContractFieldError as error:
        print(f"\n  {type(error).__name__} raised at load:\n")
        print(f"    {error}\n")
        print(f"  fields named: {list(error.fields)}")
        print("RESULT: PASS — the load refused and named every dead field")
    else:
        print("RESULT: FAIL — the dead field loaded")


# --- step 3 ------------------------------------------------------------------


class GenericEndpointSieve(SievePlugin):
    """A sieve with no domain content: every value it acts on is the
    artifact's own declaration."""

    name = "generic-endpoint-sieve"
    version = "1.0.0"
    reads = ("relationship_precision", "predicate_exclusions")

    def filter_triple(
        self, subject: Any, predicate: str, obj: Any, context: PluginContext
    ) -> bool:
        levers = context.compiled_artifact.relationship_precision.get(predicate, {})
        sieve = levers.get("generic_endpoint_sieve") or {}
        if sieve.get("enabled") != "enabled":
            return True
        lexicon = {t.lower() for t in sieve.get("generic_noun_lexicon") or ()}
        return str(obj).lower() not in lexicon


def ac3(artifact_path: Path | None, redact: bool = False) -> None:
    """Run the sieve against an artifact.

    ``redact`` suppresses every domain-bearing value — type names, predicate
    names, endpoint surfaces, the domain's own name — and records only the
    artifact's IDENTITY and the run's SHAPE. Use it for any live run whose
    output is kept: this repo is declared domain-agnostic, and keeping one
    consumer's vocabulary in a record imports that domain through a document
    instead of through code. What a live run needs to show is its digest, and
    the digest is not domain content.
    """
    rule(
        "Step 3 (LIVE, REDACTED) — one plugin, end to end, against an injected "
        "compiled artifact"
        if redact
        else "Step 3 — one plugin, end to end, against a compiled artifact"
    )

    if artifact_path is None:
        from tests.synthetic_artifact import synthetic_artifact

        print("artifact source: SYNTHETIC (no path injected)")
        print("  set $KGSPIN_COMPILED_ARTIFACT or pass --artifact to run")
        print("  against a live compiled artifact.")
        artifact = CompiledArtifactReader(synthetic_artifact())
    else:
        print("artifact source: INJECTED AT RUN TIME")
        print(f"  $KGSPIN_COMPILED_ARTIFACT = {artifact_path}")
        artifact = read_compiled_artifact(artifact_path)

    flow = FlowIdentity.of(artifact)
    plugin = GenericEndpointSieve()
    assert_plugin_contract(plugin)
    context = PluginContext(
        flow=flow,
        artifact=artifact,
        main_entity="ENTITY_ONE",
        source_document="document_one",
        document_metadata=DocumentMetadata(
            mime_type="text/plain", source_url="https://example.invalid/doc"
        ),
    )

    armed = [
        predicate
        for predicate, levers in artifact.relationship_precision.items()
        if (levers.get("generic_endpoint_sieve") or {}).get("enabled") == "enabled"
    ]

    verdicts: list[tuple[str, str, bool]] = []
    for predicate in sorted(artifact.relationship_anchors):
        levers = artifact.relationship_precision.get(predicate, {})
        lexicon = list(
            (levers.get("generic_endpoint_sieve") or {}).get("generic_noun_lexicon")
            or ()
        )
        probe = lexicon[0] if lexicon else "ENDPOINT_NOT_IN_ANY_LEXICON"
        verdicts.append(
            (predicate, probe, plugin.filter_triple("SUBJECT", predicate, probe, context))
        )

    if redact:
        print("\nDOMAIN CONTENT REDACTED — kgspin-interface is domain-agnostic")
        print("Of the live run this records the")
        print("artifact's IDENTITY and the run's SHAPE, and no declared value.")
        print("\n  artifact digest            "
              f"{artifact.digest}")
        print(f"  schema_version             {flow.schema_version}")
        print(f"  types declared             {len(artifact.entity_anchors)}")
        print(f"  predicates declared        {len(artifact.relationship_anchors)}")
        print(f"  span-completion armed      "
              f"{sum(1 for v in artifact.type_span_completion.values() if v)}"
              f" of {len(artifact.type_span_completion)} declaring types")
        print(f"  pack blocks inlined        {len(artifact.pack_blocks)}")
        print(f"  plugin loaded              {plugin.name} v{plugin.version} "
              f"reads={list(plugin.reads)}")
        print(f"  predicates arming the lever {len(armed)} of "
              f"{len(artifact.relationship_anchors)}")
        kept = sum(1 for *_, keep in verdicts if keep)
        print(f"  verdicts returned          {len(verdicts)}  "
              f"(kept {kept} / dropped {len(verdicts) - kept})")
        print("\nRESULT: PASS — the plugin loaded against the live artifact and")
        print("returned a verdict per declared predicate, driven entirely by the")
        print("artifact's own declarations.")
        print(f"ARTIFACT DIGEST: {artifact.digest}")
        return

    print("\nflow identity read off the artifact:")
    for field, value in flow.model_dump().items():
        print(f"  {field:<18} {value}")

    armed_types = sorted(
        k for k, v in artifact.type_span_completion.items() if v
    )
    print("\ntunables read off the artifact:")
    print(f"  types declared            {len(artifact.entity_anchors)}")
    print(f"  predicates declared       {len(artifact.relationship_anchors)}")
    print(f"  span-completion armed     {armed_types}")
    print(f"  precision levers per pred {_levers_per_predicate(artifact)}")
    print(f"  pack blocks inlined       {artifact.pack_blocks}")

    print(f"\nplugin {plugin.name!r} v{plugin.version} loaded "
          f"(reads={list(plugin.reads)})")
    print(f"\npredicates arming generic_endpoint_sieve: {armed or '(none)'}")
    for predicate, probe, keep in verdicts:
        print(f"  {predicate:<28} endpoint={probe!r:<34} keep={keep}")

    print(f"\nRESULT: PASS — plugin loaded and returned {len(verdicts)} verdict(s) "
          f"driven entirely by the artifact's declarations")
    print(f"ARTIFACT DIGEST: {artifact.digest}")


# --- step 4 ------------------------------------------------------------------


def ac4() -> None:
    rule("Step 4 — suite delta")
    print("Measured separately: run the test suite before and after the change")
    print("and compare the counts.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifact", type=Path, default=None)
    parser.add_argument(
        "--redact-domain",
        action="store_true",
        help=(
            "record only the artifact's identity and the run's shape, no "
            "declared values. Use for any live run whose output is committed."
        ),
    )
    parser.add_argument(
        "--only",
        choices=["ac1", "ac2", "ac3", "ac4"],
        default=None,
        help="run one acceptance step instead of all four.",
    )
    args = parser.parse_args()

    injected = args.artifact or (
        Path(os.environ["KGSPIN_COMPILED_ARTIFACT"])
        if os.environ.get("KGSPIN_COMPILED_ARTIFACT")
        else None
    )
    if injected is not None and not injected.is_file():
        print(f"error: injected artifact path does not exist: {injected}",
              file=sys.stderr)
        return 2

    steps = {
        "ac1": ac1,
        "ac2": ac2,
        "ac3": lambda: ac3(injected, redact=args.redact_domain),
        "ac4": ac4,
    }
    for name, step in steps.items():
        if args.only in (None, name):
            step()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
