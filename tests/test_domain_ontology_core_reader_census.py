"""Forward contract — the interface model against kgspin-core's READER census.

0.34.0.

## Why the readers and not the index

kgspin-core publishes ``execution.domain_ontology.SECTIONS``, a documented
index of the sections its seam serves. The index is the obvious thing to check
a contract against, and checking against it would be wrong: at
``core-stable-20260813.3`` the index disagrees with core's own accessor call
sites in four places, and a downstream lane that trusted the index built a
lever roster with two live sections marked unread and two unread sections
marked live.

So this test derives the census from the **call sites** — which sections are
actually passed to the seam's accessors, from which symbols — and checks the
index as a separate, third axis. When the two disagree, the disagreement is
data, not a failure: the census records it and a human decides on it.

## What makes it fail

* kgspin-core grows a reader for a section this model does not declare.
* A section this model claims kgspin-core reads loses its last reader.
* A ``type_families`` / ``sieve_role_types`` sub-path moves.
* The four-section mismatch changes shape — either because core fixed its
  index, or because it drifted further.

Any of those is a real contract event and wants a human. SKIPPED, not passed,
when the sibling checkout is absent (the established pattern in
``test_bundle_schema_recon.py``).

.. warning::

   **RED HERE MEANS kgspin-core MOVED — not that this repo broke.** This module
   is a cross-repo contract TRIPWIRE, not a unit test: every assertion is
   measured against a sibling checkout's source. The correct response to a
   failure is to read what changed in kgspin-core and decide whether this
   contract follows it, whether kgspin-core should revert, or whether
   the census decision needs re-taking. It is never "fix the test".

   Isolated in its own module for exactly that reason.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from kgspin_interface.domain_ontology import (
    DOMAIN_ONTOLOGY_SECTIONS,
    FOUR_SECTION_MISMATCH,
    DomainOntology,
    SieveRoleTypes,
    TypeFamilies,
)

#: The seam's accessor functions. A call to one of these with a section name is
#: what "kgspin-core reads this section" means, operationally.
_ACCESSORS = frozenset(
    {
        "optional_types",
        "optional_mapping",
        "optional_str",
        "optional_str_list",
        "require_mapping",
        "require_float_mapping",
        "require_str",
        "require_str_list",
    }
)

#: Sections kgspin-core reads WITHOUT the seam, because they are consumed
#: before an ``ExtractionBundle`` exists. ``pattern_negatives`` is read off the
#: raw YAML patterns dict at compile time (``cli/commands.py`` hands it to the
#: pattern compiler; ``compile/negative_pole.py`` stamps provenance from it).
#: Detected by a separate raw-key scan below rather than by the accessor walk.
_COMPILE_TIME_SECTIONS = frozenset({"pattern_negatives"})


def _locate_core_src() -> Path | None:
    candidate = (
        Path(__file__).resolve().parent.parent.parent / "kgspin-core" / "src" / "kgspin_core"
    )
    return candidate if (candidate / "execution" / "domain_ontology.py").is_file() else None


_CORE_SRC = _locate_core_src()

_SKIP_REASON = (
    "SKIPPED: kgspin-core/src/kgspin_core/execution/domain_ontology.py not "
    "found. Run from a workspace where kgspin-interface and kgspin-core are "
    "sibling checkouts. This test derives kgspin-core's domain_ontology reader "
    "census from its call sites and fails when the two repos' contracts drift."
)

pytestmark = pytest.mark.skipif(_CORE_SRC is None, reason=_SKIP_REASON)


class _ReaderWalk(ast.NodeVisitor):
    """Collect ``(section, sub_path, enclosing_symbol)`` per accessor call."""

    def __init__(self, module_constants: dict[str, str]) -> None:
        self.constants = module_constants
        self.context: list[str] = []
        self.hits: list[tuple[str, tuple[str, ...], str]] = []

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self.context.append(node.name)
        self.generic_visit(node)
        self.context.pop()

    visit_AsyncFunctionDef = visit_FunctionDef  # type: ignore[assignment]

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self.context.append(node.name)
        self.generic_visit(node)
        self.context.pop()

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        name = (
            func.id
            if isinstance(func, ast.Name)
            else func.attr
            if isinstance(func, ast.Attribute)
            else None
        )
        if name in _ACCESSORS and len(node.args) >= 2:
            section = self._as_str(node.args[1])
            if section is not None:
                self.hits.append(
                    (section, self._path_kwarg(node), ".".join(self.context))
                )
        self.generic_visit(node)

    def _as_str(self, node: ast.expr) -> str | None:
        """A literal, or a module-level constant holding one.

        ``offers_rule.py`` names its section in a module constant
        (``_ONTOLOGY_SECTION``) so the refusal message and the read agree;
        resolving constants is what keeps that idiom from reading as "no
        reader".
        """
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        if isinstance(node, ast.Name):
            return self.constants.get(node.id)
        return None

    def _path_kwarg(self, node: ast.Call) -> tuple[str, ...]:
        for kw in node.keywords:
            if kw.arg == "path" and isinstance(kw.value, (ast.Tuple, ast.List)):
                steps = [
                    element.value
                    for element in kw.value.elts
                    if isinstance(element, ast.Constant) and isinstance(element.value, str)
                ]
                return tuple(steps)
        return ()


def _module_string_constants(tree: ast.Module) -> dict[str, str]:
    out: dict[str, str] = {}
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    out[target.id] = node.value.value
    return out


def _core_reader_census() -> dict[str, set[tuple[tuple[str, ...], str]]]:
    """``{section: {(sub_path, "relative/path.py::Symbol"), ...}}`` from core."""
    assert _CORE_SRC is not None
    census: dict[str, set[tuple[tuple[str, ...], str]]] = {}
    for path in sorted(_CORE_SRC.rglob("*.py")):
        if path.name == "domain_ontology.py":
            continue  # the seam itself defines the accessors; it reads nothing
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError:  # pragma: no cover - core is expected to parse
            continue
        walk = _ReaderWalk(_module_string_constants(tree))
        walk.visit(tree)
        for section, sub_path, symbol in walk.hits:
            relative = path.relative_to(_CORE_SRC).as_posix()
            census.setdefault(section, set()).add((sub_path, f"{relative}::{symbol}"))
    return census


def _compile_time_readers() -> dict[str, set[str]]:
    """Raw-key readers: ``…["pattern_negatives"]`` / ``.get("pattern_negatives")``.

    These never see a bundle object, so the accessor walk cannot find them.
    Scanned by key literal against the raw source, which is coarse — it proves
    the key is referenced in an expression, not that the reference is live.
    That is enough for the claim being made here ("a compile-time reader
    exists"); liveness of the compile path is kgspin-core's own suite's job.
    """
    assert _CORE_SRC is not None
    found: dict[str, set[str]] = {}
    for section in _COMPILE_TIME_SECTIONS:
        needles = (f'"{section}"', f"'{section}'")
        for path in sorted(_CORE_SRC.rglob("*.py")):
            if path.name == "domain_ontology.py":
                continue
            text = path.read_text(encoding="utf-8")
            if any(needle in text for needle in needles):
                found.setdefault(section, set()).add(
                    path.relative_to(_CORE_SRC).as_posix()
                )
    return found


def _core_sections_index() -> set[str]:
    """The keys of kgspin-core's published ``SECTIONS`` dict, parsed not imported.

    Parsed because pyproject.toml forbids a kgspin-core dependency in this
    repo — the same "zero dep" rule the Bundle parity cross-walk follows.
    """
    assert _CORE_SRC is not None
    tree = ast.parse(
        (_CORE_SRC / "execution" / "domain_ontology.py").read_text(encoding="utf-8")
    )
    for node in tree.body:
        targets = (
            node.targets
            if isinstance(node, ast.Assign)
            else [node.target]
            if isinstance(node, ast.AnnAssign)
            else []
        )
        if any(isinstance(t, ast.Name) and t.id == "SECTIONS" for t in targets):
            value = node.value
            assert isinstance(value, ast.Dict)
            return {
                key.value
                for key in value.keys
                if isinstance(key, ast.Constant) and isinstance(key.value, str)
            }
    raise AssertionError(
        "Could not locate SECTIONS in kgspin-core execution/domain_ontology.py"
    )


# ===========================================================================
# Completeness — the model against the readers
# ===========================================================================


def test_every_core_reader_has_a_declared_section() -> None:
    """AC: model complete vs core's reader census.

    A section kgspin-core reads and this model does not declare is a bundle
    key that cannot be authored through the contract — the exact gap that left
    a downstream consumer's ``domain_ontology`` cells blocked on an interface
    schema gap.
    """
    read = set(_core_reader_census()) | set(_compile_time_readers())
    undeclared = sorted(read - set(DomainOntology.model_fields))
    assert not undeclared, (
        f"kgspin-core reads {len(undeclared)} domain_ontology section(s) this "
        f"contract does not declare: {undeclared}. Declare them in "
        f"kgspin_interface.domain_ontology (and in DOMAIN_ONTOLOGY_SECTIONS) "
        f"before a bundle can carry them."
    )


def test_census_reader_sites_match_core_exactly() -> None:
    """The census is measured, not asserted — and it is checked both ways."""
    derived = _core_reader_census()
    derived_symbols = {
        section: {symbol for _, symbol in entries} for section, entries in derived.items()
    }
    for section, spec in DOMAIN_ONTOLOGY_SECTIONS.items():
        if section in _COMPILE_TIME_SECTIONS:
            continue
        claimed = set(spec.core_reader_sites)
        actual = derived_symbols.get(section, set())
        assert claimed == actual, (
            f"domain_ontology.{section}: census claims readers {sorted(claimed)}, "
            f"kgspin-core has {sorted(actual)}. Update "
            f"DOMAIN_ONTOLOGY_SECTIONS[{section!r}].core_reader_sites — and if "
            f"the disposition changed with it, update that too."
        )


def test_compile_time_section_readers_exist() -> None:
    readers = _compile_time_readers()
    for section in _COMPILE_TIME_SECTIONS:
        assert readers.get(section), (
            f"domain_ontology.{section} is declared COMPILE-disposition but no "
            f"kgspin-core module references the key. Either core dropped the "
            f"compile-time reader or the key was renamed."
        )
        spec = DOMAIN_ONTOLOGY_SECTIONS[section]
        assert spec.core_reader_sites, (
            f"{section} claims no reader sites but a compile-time reader exists."
        )


def test_sub_paths_core_reads_are_declared_fields() -> None:
    """A ``path=(...)`` argument names a sub-model field, and must resolve."""
    sub_models = {
        "type_families": TypeFamilies,
        "sieve_role_types": SieveRoleTypes,
    }
    for section, entries in _core_reader_census().items():
        for sub_path, symbol in entries:
            if not sub_path:
                continue
            model = sub_models.get(section)
            assert model is not None, (
                f"kgspin-core reads a sub-path of domain_ontology.{section} "
                f"({'.'.join(sub_path)}, at {symbol}) but this contract types "
                f"that section as a flat value."
            )
            assert sub_path[0] in model.model_fields, (
                f"kgspin-core reads domain_ontology.{section}."
                f"{'.'.join(sub_path)} at {symbol}; "
                f"{model.__name__} declares no field {sub_path[0]!r}."
            )


def test_no_declared_reader_site_is_stale() -> None:
    """Every symbol the census names still exists in kgspin-core."""
    assert _CORE_SRC is not None
    for section, spec in DOMAIN_ONTOLOGY_SECTIONS.items():
        for site in spec.core_reader_sites:
            relative, _, symbol = site.partition("::")
            path = _CORE_SRC / relative
            assert path.is_file(), (
                f"census cites {site} for domain_ontology.{section}; "
                f"{relative} does not exist in kgspin-core."
            )
            if section in _COMPILE_TIME_SECTIONS:
                # Compile-time readers are cited at function granularity but
                # matched by key presence; the symbol check below still applies.
                pass
            leaf = symbol.rsplit(".", 1)[-1]
            assert f"def {leaf}" in path.read_text(encoding="utf-8"), (
                f"census cites {site}; kgspin-core's {relative} defines no "
                f"{leaf}."
            )


# ===========================================================================
# The third axis — core's published index, and the four-section mismatch
# ===========================================================================


def test_core_sections_index_matches_the_census_axis() -> None:
    """``indexed_in_core_sections`` is measured against core's actual index."""
    indexed = _core_sections_index()
    for section, spec in DOMAIN_ONTOLOGY_SECTIONS.items():
        assert spec.indexed_in_core_sections == (section in indexed), (
            f"domain_ontology.{section}: census says "
            f"indexed_in_core_sections={spec.indexed_in_core_sections}, "
            f"kgspin-core's SECTIONS index says {section in indexed}. If core "
            f"fixed its index, update the census and re-decide the split."
        )


def test_the_four_section_mismatch_still_holds() -> None:
    """Tripwire on the recorded reconciliation.

    Two sections kgspin-core READS but does not INDEX; two it INDEXES and does
    not read. If either half moves, the census decision needs re-taking
    — most happily because kgspin-core closed the gap, in which case this test
    is how the fleet finds out.
    """
    indexed = _core_sections_index()
    readers = set(_core_reader_census()) | set(_compile_time_readers())

    read_not_indexed = readers - indexed
    indexed_not_read = indexed - readers

    assert read_not_indexed == {"type_signature_targets", "common_noun_roles"}, (
        f"sections kgspin-core reads but does not index: {sorted(read_not_indexed)} "
        f"(expected type_signature_targets, common_noun_roles). The census "
        f"decision assumed exactly these two."
    )
    assert indexed_not_read == {
        "selectivity_types",
        "main_entity_header_patterns",
        "main_entity_prompt_types",
        "identifier_fields",
    }, (
        f"sections kgspin-core indexes but does not read: "
        f"{sorted(indexed_not_read)}. Two of these (selectivity_types, "
        f"main_entity_header_patterns) have a consuming seam awaiting wiring; "
        f"two have none at all. The census decides the split."
    )
    # The mismatch NAMED by the fleet is the index-vs-emitted difference: the
    # two sections above that blueprint does not emit, plus the two core does
    # not index. The other two index-not-read sections ARE emitted, so they do
    # not appear in that count.
    assert read_not_indexed | {
        "main_entity_prompt_types",
        "identifier_fields",
    } == FOUR_SECTION_MISMATCH


def test_core_index_and_this_contract_declare_the_same_count() -> None:
    """13 indexed by core + 2 read-but-unindexed = the 15 declared here."""
    indexed = _core_sections_index()
    assert len(indexed) == 13
    assert len(DomainOntology.model_fields) == 15
    assert indexed <= set(DomainOntology.model_fields), (
        f"kgspin-core indexes sections this contract does not declare: "
        f"{sorted(indexed - set(DomainOntology.model_fields))}"
    )
