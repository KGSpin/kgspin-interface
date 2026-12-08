"""The plugin-facing tunables contract is DERIVED, and the lane holds.

0.42.0.

Two properties, and they are the successor to a deleted test. The
old drift tripwire compared this package's ``Bundle`` model against kgspin-
core's private tunables dataclass and demanded they agree; satisfying it is how
nineteen unreachable fields entered the contract. Comparison against another
repo's internals can only ever pull this package toward those internals. So:

1. **DERIVATION** — every tunable on the contract names dictionary paths, and
   every one of those paths is declared by the domain-bundle dictionary of
   record. A field absent from the dictionary cannot appear in the contract,
   because there is nothing to point it at.
2. **LANE ADHERENCE** — this package imports nothing from the engine's
   execution internals, by name, anywhere in ``src/``.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from kgspin_interface.bundle import (
    FLOW_IDENTITY_PATHS,
    NATIVE_TUNABLE_NAMES,
    NATIVE_TUNABLES,
    NATIVE_TUNABLES_BY_NAME,
    CompiledArtifact,
    undeclared_tunables,
)
from kgspin_interface.schema_dictionary import (
    declared_paths,
    domain_schema_version,
    is_declared_path,
    path_value_type,
    undeclared,
)
from tests.synthetic_artifact import SYNTHETIC_ARTIFACT_SCHEMA_PATHS

SRC = Path(__file__).resolve().parents[1] / "src" / "kgspin_interface"

#: The engine internals this package must never reach into. `extractor` and
#: the tunables dataclass module are engine private; the dataclass NAME is
#: listed too because a string reference in a docstring is a dangling pointer
#: the moment the engine deletes the class.
FORBIDDEN_ENGINE_SYMBOLS = (
    "kgspin_core.execution.extractor",
    "execution.extractor",
    "_bundle_types",
    "ExtractionBundle",
)


# --- property 1: derivation ------------------------------------------------


@pytest.mark.parametrize("tunable", NATIVE_TUNABLES, ids=lambda t: t.name)
def test_every_tunable_names_only_declared_schema_paths(tunable) -> None:
    """THE derivation gate. A tunable pointing at an undeclared path fails
    here, naming both the tunable and the path."""
    missing = undeclared(tunable.schema_paths)
    assert not missing, (
        f"NativeTunable {tunable.name!r} claims schema path(s) {list(missing)}, "
        f"which the domain-bundle dictionary v{domain_schema_version()} does "
        f"not declare. A tunable with no declared home is a field a plugin can "
        f"read and a domain can never author — the exact defect this contract "
        f"replaced. Either the path is a typo, or the dictionary moved and the "
        f"vendored key index needs regenerating "
        f"(scripts/generators/generate_domain_schema_key_index.py)."
    )


@pytest.mark.parametrize("tunable", NATIVE_TUNABLES, ids=lambda t: t.name)
def test_every_tunable_claims_at_least_one_path(tunable) -> None:
    """An empty claim would pass the gate above vacuously."""
    assert tunable.schema_paths, (
        f"NativeTunable {tunable.name!r} claims no schema path. An empty claim "
        f"satisfies the derivation gate without being derived from anything."
    )


def test_a_dead_field_cannot_be_declared() -> None:
    """The nineteen removed fields, by name, resolve to nothing.

    Named individually rather than asserted in bulk: a future change that
    re-adds one under a plausible-looking justification should have to delete a
    line that says what it is.
    """
    dead = (
        "canonical_acronyms",
        "discovery_singleton_min_confidence",
        "entity_canonical_map",
        "entity_subtype_promotions",
        "entity_typing_structural_sieve_audit",
        "entity_typing_structural_sieve_enabled",
        "enumeration_fan_out_predicates",
        "gazetteer_confidence",
        "gazetteer_enabled",
        "gazetteer_force_types",
        "gazetteer_source",
        "honorifics_extension",
        "offers_enumeration_enabled",
        "offers_object_typing_by_role_enabled",
        "relation_subject_coref_enabled",
        "relation_subject_gate_enabled",
        "rel_appositive_subject_arm_enabled",
        "rel_appositive_title_arm_enabled",
        "signature_to_sentences",
    )
    assert len(dead) == 19
    assert undeclared_tunables(dead) == dead, (
        "A field removed in the cutover is back on the plugin-facing contract."
    )
    for name in dead:
        assert not is_declared_path(name)


def test_flow_identity_paths_are_declared_and_are_not_tunables() -> None:
    """Identity is read, not tuned. Keeping the two sets disjoint is what
    stops ``reads = ('domain',)`` from looking like a tuning declaration."""
    assert not undeclared(FLOW_IDENTITY_PATHS)
    leaves = {p.rsplit(".", 1)[-1] for p in FLOW_IDENTITY_PATHS}
    assert not (leaves & set(NATIVE_TUNABLE_NAMES))


def test_tunable_names_are_unique() -> None:
    assert len(NATIVE_TUNABLE_NAMES) == len(set(NATIVE_TUNABLE_NAMES))
    assert set(NATIVE_TUNABLES_BY_NAME) == set(NATIVE_TUNABLE_NAMES)


def test_contract_protocol_members_match_the_declared_tunables() -> None:
    """The structural type and the tunable table are one contract.

    A member added to ``CompiledArtifact`` without a ``NativeTunable`` entry
    would be a read surface with no declared schema path — the derivation gate
    above would never see it.
    """
    members = {
        m
        for m in dir(CompiledArtifact)
        if not m.startswith("_")
    }
    identity = {"domain", "version", "schema_version", "digest", "linguistic_pack"}
    assert members == identity | set(NATIVE_TUNABLE_NAMES), (
        f"CompiledArtifact members and NATIVE_TUNABLES disagree. "
        f"Only on the Protocol: {sorted(members - identity - set(NATIVE_TUNABLE_NAMES))}. "
        f"Only in the table: {sorted(set(NATIVE_TUNABLE_NAMES) - members)}."
    )


def test_the_synthetic_fixture_uses_only_declared_keys() -> None:
    """The committed fixture is conformant, not merely plausible."""
    assert not undeclared(SYNTHETIC_ARTIFACT_SCHEMA_PATHS)


def test_vendored_index_declares_the_version_the_contract_claims() -> None:
    assert domain_schema_version() == "6.3.3"
    assert len(declared_paths()) > 50
    # Spot-check the shape rather than the count: the value-type of a closed
    # enum is what the reader derives its vocabulary from.
    assert path_value_type("relationships.<REL_NAME>.self_loop") == (
        "enum refuse | allow"
    )


# --- property 2: lane adherence --------------------------------------------


def _source_files() -> list[Path]:
    return sorted(SRC.rglob("*.py"))


@pytest.mark.parametrize("symbol", FORBIDDEN_ENGINE_SYMBOLS)
def test_no_source_file_mentions_an_engine_internal(symbol: str) -> None:
    """AC-1, as a test rather than a one-off grep.

    Mentions, not just imports. A docstring that says "mirrors
    ``ExtractionBundle.x``" is a pointer into a class that no longer exists,
    and a reader who follows it learns something false.
    """
    offenders = [
        f"{path.relative_to(SRC)}:{i}"
        for path in _source_files()
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if symbol in line
    ]
    assert not offenders, (
        f"{symbol!r} appears in src/ at: {offenders}. kgspin-interface is the "
        f"leaf contract repo and must not name the engine's execution "
        f"internals."
    )


def test_no_source_file_imports_kgspin_core() -> None:
    """Structural check, not textual: a real import statement anywhere in the
    package. The contract layer has no engine dependency at all."""
    offenders: list[str] = []
    for path in _source_files():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            for name in names:
                if name.split(".")[0] == "kgspin_core":
                    offenders.append(
                        f"{path.relative_to(SRC)}:{node.lineno} imports {name}"
                    )
    assert not offenders, offenders


def test_the_vendored_key_index_carries_no_prose() -> None:
    """The generator drops ``description:`` and ``example:``; this is the
    assertion that it stays dropped.

    The dictionary's examples are one consumer's domain vocabulary, and
    vendoring them would import that domain into a repo declared
    domain-agnostic — through a generated file, where nobody would look for it.
    """
    index = (
        SRC / "schemas" / "domain-schema-keys.json"
    ).read_text(encoding="utf-8")
    for banned in ('"description"', '"example"', '"example_key"'):
        assert banned not in index, (
            f"{banned} leaked into the vendored key index. The generator drops "
            f"dictionary prose on purpose — see its module docstring."
        )
    # Declared value-types are type language, never instance values. A path
    # segment is either a plain identifier or the dictionary's own generic
    # key-domain marker.
    import json as _json

    for path in _json.loads(index)["paths"]:
        for segment in path.split("."):
            assert re.fullmatch(r"<[A-Z_]+>|[a-z][a-z0-9_]*", segment), (
                f"path segment {segment!r} in {path!r} is neither a generic "
                f"key-domain marker nor a lower-case field name — an instance "
                f"identifier may have leaked into the index."
            )
