"""Contract tests for the ``domain_ontology`` carriage.

0.34.0.

Three things are proven here, none of which needs a sibling checkout:

1. **Shape** — every section core reads is declared, defaults empty, and a
   bundle that declares nothing is unchanged by the field's existence.
2. **Domain-freedom** — this repo carries no domain CONTENT.
   Enforced by scanning the module for type-shaped literals rather than by
   maintaining a denylist of forbidden type names, because a denylist of
   forbidden type names IS a domain vocabulary.
3. **Refusals** — the half-declared shapes kgspin-core raises on are refused
   at load time, where the error can name the bundle rather than the sentence
   being extracted when it blew up.

The cross-repo halves live in ``test_domain_ontology_core_reader_census.py``
(forward: core's readers) and ``test_domain_ontology_blueprint_conformance.py``
(backward: blueprint's emitted bundles).
"""

from __future__ import annotations

import ast
import inspect
import re
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from kgspin_interface import domain_ontology as mod
from kgspin_interface.bundle import Bundle, EntityConstraints
from kgspin_interface.domain_ontology import (
    DOMAIN_ONTOLOGY_FIELD,
    DOMAIN_ONTOLOGY_SECTIONS,
    FOUR_SECTION_MISMATCH,
    SECTIONS_WITH_CORE_READER,
    DomainOntology,
    MainEntityDeclarationSubtype,
    OffersRule,
    SectionDisposition,
    SubtypeRefinement,
    TypePromotionRule,
    validate_bundle_regex,
)
from kgspin_interface.version import SCHEMA_V2

# ===========================================================================
# 1. Shape
# ===========================================================================


def test_census_and_model_declare_the_same_sections() -> None:
    """The census table and the model cannot drift apart.

    They are two statements of the same fact — "these are the sections" — and
    a section present in one and absent from the other is exactly the defect
    found in kgspin-core's own SECTIONS index.
    """
    assert set(DomainOntology.model_fields) == set(DOMAIN_ONTOLOGY_SECTIONS), (
        "DomainOntology fields and DOMAIN_ONTOLOGY_SECTIONS disagree: "
        f"model-only={sorted(set(DomainOntology.model_fields) - set(DOMAIN_ONTOLOGY_SECTIONS))}, "
        f"census-only={sorted(set(DOMAIN_ONTOLOGY_SECTIONS) - set(DomainOntology.model_fields))}"
    )


def test_field_name_matches_core() -> None:
    assert DOMAIN_ONTOLOGY_FIELD == "domain_ontology"
    assert DOMAIN_ONTOLOGY_FIELD in Bundle.model_fields


def test_empty_ontology_is_valid_and_declares_nothing() -> None:
    """A domain-free bundle is a legitimate bundle, not a degraded one."""
    empty = DomainOntology()
    assert empty.declared_sections() == ()
    assert empty.model_dump(exclude_defaults=True) == {}


def test_bundle_without_ontology_is_unchanged() -> None:
    """Additive: the field's existence changes nothing for an existing bundle."""
    bundle = Bundle(bundle_schema_version=SCHEMA_V2, domain="d", version="v")
    assert bundle.domain_ontology == DomainOntology()
    assert bundle.domain_ontology.declared_sections() == ()
    assert "domain_ontology" not in bundle.model_dump(exclude_defaults=True)


def test_every_section_defaults_empty() -> None:
    """No section carries a value default — that is what 'types only' means.

    A default value here would be kgspin-interface choosing a domain, which is
    the exact defect the domain evacuation removed from kgspin-core.
    """
    empty = DomainOntology()
    for name in DomainOntology.model_fields:
        value = getattr(empty, name)
        if isinstance(value, BaseModel):
            for sub in type(value).model_fields:
                assert not getattr(value, sub), (
                    f"domain_ontology.{name}.{sub} has a non-empty default"
                )
        else:
            assert not value, f"domain_ontology.{name} has a non-empty default"


def test_sections_with_core_reader_is_derived_from_the_census() -> None:
    derived = {n for n, s in DOMAIN_ONTOLOGY_SECTIONS.items() if s.core_reader_sites}
    assert derived == SECTIONS_WITH_CORE_READER
    # Eleven live readers; four sections with none. If this number moves, the
    # census moved, and the reader-census test says whether core moved with it.
    assert len(SECTIONS_WITH_CORE_READER) == 11
    unread = set(DOMAIN_ONTOLOGY_SECTIONS) - SECTIONS_WITH_CORE_READER
    assert unread == {
        "selectivity_types",
        "main_entity_header_patterns",
        "main_entity_prompt_types",
        "identifier_fields",
    }


def test_reserved_sections_are_marked_not_emitted() -> None:
    """The two sections nothing reads are also the two blueprint omits.

    Declaring them is deliberate (core's published index advertises them, so a
    bundle author following that index must validate); pretending they are
    live is not.
    """
    for name in ("main_entity_prompt_types", "identifier_fields"):
        spec = DOMAIN_ONTOLOGY_SECTIONS[name]
        assert spec.disposition is SectionDisposition.RESERVED
        assert spec.core_reader_sites == ()
        assert spec.emitted_by_blueprint is False


def test_four_section_mismatch_is_exactly_the_reconciled_set() -> None:
    """The mismatch set is derived from the census, not asserted beside it."""
    read_but_unindexed = {
        n
        for n, s in DOMAIN_ONTOLOGY_SECTIONS.items()
        if s.core_reader_sites and not s.indexed_in_core_sections
    }
    indexed_but_unread_and_unemitted = {
        n
        for n, s in DOMAIN_ONTOLOGY_SECTIONS.items()
        if s.indexed_in_core_sections
        and not s.core_reader_sites
        and not s.emitted_by_blueprint
    }
    assert read_but_unindexed == {"type_signature_targets", "common_noun_roles"}
    assert indexed_but_unread_and_unemitted == {
        "main_entity_prompt_types",
        "identifier_fields",
    }
    assert read_but_unindexed | indexed_but_unread_and_unemitted == FOUR_SECTION_MISMATCH
    assert len(FOUR_SECTION_MISMATCH) == 4


def test_ontology_is_closed_against_unknown_sections() -> None:
    """A section kgspin-core grows lands here before a bundle can author it."""
    with pytest.raises(ValidationError) as exc:
        DomainOntology.model_validate({"a_section_nobody_declared": {}})
    assert "extra_forbidden" in str(exc.value)


def test_every_section_model_is_frozen_and_closed() -> None:
    for name, field in DomainOntology.model_fields.items():
        annotation = field.annotation
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            assert annotation.model_config.get("frozen") is True, name
            assert annotation.model_config.get("extra") == "forbid", name


def test_promotion_rule_round_trips_the_reserved_word_keys() -> None:
    """``from`` is a Python keyword; the wire key survives the detour."""
    rule = TypePromotionRule.model_validate(
        {"from": "A_TYPE", "to": "B_TYPE", "when_domain_type_in": ["signal"]}
    )
    assert rule.from_type == "A_TYPE"
    assert rule.to_type == "B_TYPE"
    dumped = rule.model_dump(by_alias=True)
    assert dumped["from"] == "A_TYPE"
    assert dumped["to"] == "B_TYPE"
    assert "from_type" not in dumped


def test_priors_reject_negative_and_non_numeric_weights() -> None:
    with pytest.raises(ValidationError, match="cannot be negative"):
        DomainOntology(main_entity_type_priors={"A_TYPE": -0.1})
    with pytest.raises(ValidationError):
        DomainOntology(main_entity_type_priors={"A_TYPE": "not-a-number"})


# ===========================================================================
# 2. Domain-freedom
# ===========================================================================

#: A type-shaped literal: UPPER_SNAKE, three or more characters. This is the
#: exact tell kgspin-core's wave-2 ratchet scans for
#: (``test_no_hardcoded_domain_ontology_20260815.py``): an ontology's fingerprint
#: is a single upper-case type name in a comparison, a dict key, a return value
#: or a default argument.
_TYPE_SHAPED = re.compile(r"^[A-Z][A-Z0-9_]{2,}$")

#: Structural constants that are type-shaped by coincidence of naming
#: convention and carry no ontology. Each would be an ENUM VALUE or a contract
#: identifier — not a consumer's type name. Empty today: the module's own
#: ``__all__`` self-references are excluded structurally instead (see
#: ``_module_level_names``), so nothing needs hand-waving through here. The
#: allowlist exists so that a future exception is a visible, reviewable act
#: rather than a quietly widened regex.
_STRUCTURAL_ALLOWLIST: frozenset[str] = frozenset()


def _module_level_names(tree: ast.AST) -> set[str]:
    """Names the module itself binds at top level.

    ``__all__`` lists them as string literals, and an UPPER_SNAKE constant name
    is type-SHAPED without being a type. Excluding them structurally — rather
    than naming four of them in an allowlist — keeps the gate honest: a
    consumer's type name is never also a symbol this module defines.
    """
    names: set[str] = set()
    for node in getattr(tree, "body", []):
        if isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            names.add(node.name)
    return names


def _string_literals(tree: ast.AST) -> list[str]:
    """Every string constant in the tree EXCEPT docstrings.

    Docstrings are excluded for the same reason kgspin-core's ratchet excludes
    them: prose that mentions a type name is documentation; a literal in an
    expression is behaviour. This module's docstrings deliberately mention one
    type name to make the rule concrete, and that mention must not fail the
    gate that the rule exists to enforce.
    """
    docstrings: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", None)
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                docstrings.add(id(body[0].value))
    return [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
    ]


def test_module_carries_no_type_shaped_literal() -> None:
    """Shapes here, values in the bundle.

    Deliberately NOT implemented as "does the module mention COMPANY" — a
    denylist of forbidden type names is itself a domain vocabulary, stored in
    the repo that is supposed to have none. The gate is structural instead: no
    type-SHAPED literal at all, whoever's ontology it would have come from.
    """
    source = Path(inspect.getfile(mod)).read_text(encoding="utf-8")
    tree = ast.parse(source)
    exempt = _STRUCTURAL_ALLOWLIST | _module_level_names(tree)
    offenders = sorted(
        {
            literal
            for literal in _string_literals(tree)
            if _TYPE_SHAPED.match(literal) and literal not in exempt
        }
    )
    assert not offenders, (
        f"kgspin_interface/domain_ontology.py carries {len(offenders)} "
        f"type-shaped literal(s): {offenders}. The "
        f"contract layer declares SHAPES; type names are the consumer's and "
        f"live in the bundle. If one of these is genuinely structural, add it "
        f"to _STRUCTURAL_ALLOWLIST with a comment saying why."
    )


def test_the_domain_freedom_gate_can_actually_fail() -> None:
    """Non-vacuity: drive the scanner over source that IS a violation.

    An empty offender list and a gate that cannot fail look identical from the
    outside. This is the difference between a proof and a tautology.
    """
    violating = 'X = {"EXECUTIVE": "PERSON"}\n'
    found = [
        lit
        for lit in _string_literals(ast.parse(violating))
        if _TYPE_SHAPED.match(lit)
    ]
    assert sorted(found) == ["EXECUTIVE", "PERSON"]

    # A docstring mention is documentation, not behaviour — and is not caught.
    documented = '"""Types like EXECUTIVE are the consumer\'s."""\nY = 1\n'
    assert not [
        lit
        for lit in _string_literals(ast.parse(documented))
        if _TYPE_SHAPED.match(lit)
    ]


def test_no_section_declares_an_enumerated_type_vocabulary() -> None:
    """No section field is a ``Literal[...]`` over type names.

    The 0.32.0 domain evacuation retired a 10-member
    predicate ``StrEnum`` from this repo for exactly this reason: a vocabulary
    that needs a release of the CONTRACT repo every time a BUNDLE adds a member
    is a vocabulary stored in the wrong repo.
    """
    for model in (DomainOntology, *_section_models()):
        for name, field in model.model_fields.items():
            rendered = str(field.annotation)
            assert "Literal" not in rendered, (
                f"{model.__name__}.{name} is annotated {rendered} — an "
                f"enumerated vocabulary in the contract layer."
            )


def _section_models() -> list[type[BaseModel]]:
    return [
        obj
        for obj in vars(mod).values()
        if isinstance(obj, type)
        and issubclass(obj, BaseModel)
        and obj.__module__ == mod.__name__
        and obj is not DomainOntology
    ]


# ===========================================================================
# 3. Refusals — the half-declared shapes core raises on
# ===========================================================================


def test_offers_rule_refuses_half_declaration() -> None:
    """kgspin-core: "half-declared is not a licence to complete it from memory"."""
    with pytest.raises(ValidationError, match="required together"):
        OffersRule(predicate="p")
    with pytest.raises(ValidationError, match="required together"):
        OffersRule(predicate="p", subject_type="A_TYPE")
    # All three, or none, are both fine.
    OffersRule()
    OffersRule(predicate="p", subject_type="A_TYPE", object_type="B_TYPE")


def test_main_entity_declaration_subtype_refuses_half_declaration() -> None:
    with pytest.raises(ValidationError, match="both be declared"):
        MainEntityDeclarationSubtype(family="A_FAMILY")
    MainEntityDeclarationSubtype()
    MainEntityDeclarationSubtype(family="A_FAMILY", subtype="A_SUBTYPE")


def test_promotion_rule_refuses_half_declaration() -> None:
    with pytest.raises(ValidationError, match="both be declared"):
        TypePromotionRule.model_validate({"from": "A_TYPE"})


def test_malformed_regexes_are_refused_at_load_time() -> None:
    """A bad pattern fails the bundle, not the sentence being extracted."""
    with pytest.raises(ValidationError, match="not a valid regular expression"):
        SubtypeRefinement(target_subtype="A_TYPE", surface_suffix_pattern="(unclosed")
    with pytest.raises(ValidationError, match="not a valid regular expression"):
        SubtypeRefinement(target_subtype="A_TYPE", anti_promotion_pattern="[z-a]")
    with pytest.raises(ValidationError, match="not a valid regular expression"):
        DomainOntology(main_entity_header_patterns=("(unclosed",))
    with pytest.raises(ValidationError, match="not a valid regular expression"):
        EntityConstraints(surface_suffix_keep_pattern="(unclosed")


def test_valid_regexes_pass_through_unmodified() -> None:
    pattern = r"\b(Suffix)\b\.?$"
    refined = SubtypeRefinement(target_subtype="A_TYPE", surface_suffix_pattern=pattern)
    assert refined.surface_suffix_pattern == pattern
    assert EntityConstraints(surface_suffix_keep_pattern=pattern).surface_suffix_keep_pattern == pattern


def test_declared_sections_uses_the_consumers_emptiness_test() -> None:
    """Present-but-empty is absent, exactly as kgspin-core's seam reads it."""
    ontology = DomainOntology.model_validate(
        {
            "type_families": {"person_like": []},
            "offers_rule": {},
            "main_entity_type_priors": {"A_TYPE": 1.0},
        }
    )
    assert ontology.declared_sections() == ("main_entity_type_priors",)


def test_companion_fields_are_declared_on_bundle() -> None:
    """The other two halves of the same kgspin-core handoff artifact.

    Neither is a ``domain_ontology`` section — both ride on pre-existing
    carriage — but the evacuation removed core's in-code fallback for each, so
    a bundle must be able to declare them.
    """
    bundle = Bundle(bundle_schema_version=SCHEMA_V2, domain="d", version="v")
    assert bundle.spacy_type_rubric == {}
    assert bundle.entity_constraints.surface_suffix_keep_pattern == ""
    populated = Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain="d",
        version="v",
        spacy_type_rubric={"NER_LABEL": {"A_TYPE": 0.5}},
        entity_constraints={"surface_suffix_keep_pattern": r"\bSuffix\b"},
    )
    assert populated.spacy_type_rubric["NER_LABEL"]["A_TYPE"] == 0.5


def test_ontology_survives_a_bundle_round_trip() -> None:
    """Serialize → deserialize through Bundle without losing the wire keys."""
    payload: dict[str, Any] = {
        "type_promotion": {
            "rules": [{"from": "A_TYPE", "to": "B_TYPE", "when_domain_type_in": ["sig"]}],
            "known_organizations": {"from": "A_TYPE", "to": "B_TYPE"},
        },
        "pattern_negatives": {"entity": ["a sentence."], "relationship": ["another."]},
    }
    bundle = Bundle(bundle_schema_version=SCHEMA_V2, domain="d", version="v", domain_ontology=payload)
    dumped = bundle.model_dump(by_alias=True, exclude_defaults=True)["domain_ontology"]
    assert dumped["type_promotion"]["rules"][0]["from"] == "A_TYPE"
    reloaded = Bundle(bundle_schema_version=SCHEMA_V2, domain="d", version="v", domain_ontology=dumped)
    assert reloaded.domain_ontology == bundle.domain_ontology


# ===========================================================================
# 4. ReDoS — bundle-sourced regexes are a trust boundary
# ===========================================================================
#
# Four bundle fields carry a regex the consumer compiles and runs over document
# text, and a bundle is domain-team-authored AND tuner-mutable. Python's `re`
# is a backtracking engine with no match timeout, so a pattern whose group can
# repeat under an unbounded outer quantifier does not slow an extraction down —
# it stops it returning, once per sentence, with no error to report.

#: Every field that accepts a bundle-sourced pattern. Parametrized rather than
#: spot-checked so a fifth field cannot be added without a ReDoS decision.
_REGEX_BEARING_FIELDS: list[tuple[str, Any]] = [
    (
        "domain_ontology.subtype_refinement.surface_suffix_pattern",
        lambda p: SubtypeRefinement(target_subtype="A_TYPE", surface_suffix_pattern=p),
    ),
    (
        "domain_ontology.subtype_refinement.anti_promotion_pattern",
        lambda p: SubtypeRefinement(target_subtype="A_TYPE", anti_promotion_pattern=p),
    ),
    (
        "domain_ontology.main_entity_header_patterns[]",
        lambda p: DomainOntology(main_entity_header_patterns=(p,)),
    ),
    (
        "entity_constraints.surface_suffix_keep_pattern",
        lambda p: EntityConstraints(surface_suffix_keep_pattern=p),
    ),
]

#: The catastrophic-backtracking family, one shape per mechanism: nested
#: quantifier on a capturing group, on a starred group, on an overlapping
#: alternation, on a character class, on a non-capturing group, and via the
#: `{n,}` spelling of "unbounded".
_PATHOLOGICAL = [
    r"(a+)+$",
    r"(a*)*$",
    r"(x|x)*$",
    r"(\s+)+$",
    r"([a-z]+)*b",
    r"(?:ab+)+c",
    r"(a{1,})+",
]

#: Patterns that must NOT be refused. The first four are the exact regexes
#: kgspin-blueprint emits today; the rest are ordinary constructs a
#: naive nested-quantifier heuristic gets wrong — a literal quantifier inside
#: a character class, an escaped paren, and bounded repetition.
_MUST_BE_ACCEPTED = [
    r"\b(Inc\.?|Incorporated|Corp\.?|Corporation|LLC|Ltd\.?|Limited|Co\.?|Company)\s*$",
    r"\b(Internal|Department|Bureau|Commission|Administration|Service)\b",
    "^([A-Z][A-Z\\s&,\\.]+(?:INC|CORP|LLC|LTD|CO)\\.?)\\s*\\n",
    r"\b(Inc|LLC|PLC|Corp|Co|Ltd|GmbH|Oy|AG|NV|AB|Holdings|Company)\b\.?$",
    r"[+*]+",
    r"(ab){1,3}",
    r"(foo)?bar",
    r"\((a+)\)",
    r"\+\+",
]


@pytest.mark.parametrize("pattern", _PATHOLOGICAL)
@pytest.mark.parametrize(
    ("field_name", "construct"), _REGEX_BEARING_FIELDS, ids=[f[0] for f in _REGEX_BEARING_FIELDS]
)
def test_pathological_pattern_is_refused_by_every_regex_field(
    field_name: str, construct: Any, pattern: str
) -> None:
    """All four fields refuse the whole catastrophic family, not just one.

    Parametrized across fields AND patterns because the defect this closes is
    exactly a validator applied to three of four sites.
    """
    with pytest.raises(ValidationError, match="catastrophic-backtracking"):
        construct(pattern)


@pytest.mark.parametrize("pattern", _MUST_BE_ACCEPTED)
@pytest.mark.parametrize(
    ("field_name", "construct"), _REGEX_BEARING_FIELDS, ids=[f[0] for f in _REGEX_BEARING_FIELDS]
)
def test_ordinary_pattern_is_accepted_by_every_regex_field(
    field_name: str, construct: Any, pattern: str
) -> None:
    """No false positives — including on every pattern kgspin-blueprint emits.

    A ReDoS guard that rejects valid bundles is worse than none: it converts a
    hypothetical hang into a certain outage, and the first response to it is to
    turn the guard off.
    """
    construct(pattern)


def test_the_refused_patterns_really_do_blow_up() -> None:
    """Non-vacuity: the guard refuses patterns that ARE pathological.

    Measures the backtracking directly rather than asserting it. ``(a+)+$``
    against a run of ``a`` ending in one non-matching character is the textbook
    case: each extra input character doubles the work. Growth is asserted as a
    RATIO between two input lengths, not against a wall-clock threshold, so the
    test says the same thing on a fast machine and a loaded CI box.

    Kept small deliberately — 18 and 22 characters, tens of milliseconds — so
    proving the hazard cannot itself become one.
    """
    import time

    compiled = re.compile(r"(a+)+$")

    def elapsed(n: int) -> float:
        text = "a" * n + "!"
        start = time.perf_counter()
        compiled.match(text)
        return time.perf_counter() - start

    short, long = elapsed(18), elapsed(22)
    # Four more characters ⇒ ~16x the work for a genuinely exponential pattern.
    # Asserting >4x leaves generous headroom for timer noise while still being
    # impossible for a linear-time match.
    assert long > short * 4, (
        f"expected exponential growth from the pathological pattern; got "
        f"{short:.6f}s at n=18 and {long:.6f}s at n=22. If this ratio has "
        f"collapsed, either the regex engine gained backtracking protection "
        f"(in which case the guard's rationale needs re-checking) or the "
        f"measurement is broken."
    )
    # And the guard refuses exactly this pattern.
    with pytest.raises(ValueError, match="catastrophic-backtracking"):
        validate_bundle_regex(r"(a+)+$", "test")


def test_redos_guard_names_the_offending_construct() -> None:
    """The error must be actionable: which construct, and what to do instead."""
    with pytest.raises(ValueError) as exc:
        validate_bundle_regex(r"^x([a-z]+)*y$", "domain_ontology.some_pattern")
    message = str(exc.value)
    assert "domain_ontology.some_pattern" in message
    assert "([a-z]+)*" in message  # the construct, not just the whole pattern
    assert "bounded quantifier" in message


def test_both_regex_failure_modes_are_distinguishable() -> None:
    """A malformed pattern and a hanging one need different fixes."""
    with pytest.raises(ValueError, match="not a valid regular expression"):
        validate_bundle_regex("(unclosed", "f")
    with pytest.raises(ValueError, match="catastrophic-backtracking"):
        validate_bundle_regex(r"(a+)+", "f")


def test_empty_and_absent_patterns_bypass_the_guard() -> None:
    """Empty means "this pass does not fire" and must stay cheap and legal."""
    assert validate_bundle_regex(None, "f") is None
    assert validate_bundle_regex("", "f") == ""
    assert validate_bundle_regex("   ", "f") == "   "
