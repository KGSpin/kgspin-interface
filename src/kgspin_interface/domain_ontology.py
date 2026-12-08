"""The ``domain_ontology`` carriage — typed, section by section.

## What this is

kgspin-core evacuated one consumer's **type system** out of its ``src/`` and
into the bundle: which types exist, which is a child of which, which one a
lexical cue votes for, which two a rule relates, which count as person-like.
It carries them in ONE declared bundle field, ``domain_ontology``, a mapping of
section name to section config, and reads every section through a single seam
(``kgspin_core.execution.domain_ontology``).

Core types that field as ``Dict[str, Any]`` on purpose: core
rejects compile-time shape validation, because the error belongs at the
seam that needed the value, not in a second copy of the knowledge that goes
stale. That decision is about **core**. It leaves the *shape* of each section
undeclared anywhere in the fleet, and this repo is where cross-repo shapes are
declared. This module declares them.

## What this is NOT

**No domain content lives here, ever**: an entity type "is a domain VALUE,
never an enum". Every model below is a *shape*. Every default is empty. No type
name, no vocabulary, no promotion table, no prior, and no negative sentence
appears in this file — not
as a default, not as an example, and not in a field description. The
``test_domain_ontology_contract`` gate enforces that mechanically by scanning
this module for type-shaped literals.

The keys ARE declared, because keys are the contract: ``person_like`` is a seam
name kgspin-core owns, ``COMPANY`` is a value one consumer owns.

## The three-axis census

``DOMAIN_ONTOLOGY_SECTIONS`` records, per section, what each side of the
contract actually does with it — read by core, indexed in core's ``SECTIONS``
docstring, emitted by kgspin-blueprint's schema-completion bundles. Those three
axes disagreed in four places when this module was written, and were
reconciled here. The census is not decoration: the
reader-census contract test walks core's seam call sites and fails when a
section here claims a reader core does not have, or core grows a reader this
model does not declare.

## Dispositions

Mirrors core's section dispositions, plus two statuses that exist only because
the census found them:

* ``REQUIRED`` — core raises ``DomainOntologyMissing`` when the bundle
  switched the feature on and omitted the section.
* ``REQUIRED_IF_SUPPLIED`` — inert on absence, but raises when the bundle
  supplied the companion vocabulary and no target for it.
* ``INERT`` — absent means the gate does not fire; core warns once.
* ``COMPILE`` — read at compile time, not at extraction time.
* ``DECLARED_UNWIRED`` — the consuming seam exists in core and takes the value
  as a constructor argument or config field, but **nothing reads it from the
  bundle**; a bundle that declares it changes no behaviour today.
* ``RESERVED`` — indexed in core's ``SECTIONS`` docstring with no reader
  anywhere. Typed here so a bundle following core's published index validates,
  and marked so no one mistakes it for a live lever.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from enum import StrEnum
from typing import Any

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

#: The declared ``Bundle`` field these models sit under. Named once, here, so
#: the census, the Bundle field and every consumer agree on the spelling.
#: Mirrors ``kgspin_core.execution.domain_ontology.DOMAIN_ONTOLOGY_FIELD``.
DOMAIN_ONTOLOGY_FIELD = "domain_ontology"


class SectionDisposition(StrEnum):
    """What kgspin-core does when a section is absent. See module docstring."""

    REQUIRED = "required"
    REQUIRED_IF_SUPPLIED = "required_if_supplied"
    INERT = "inert"
    COMPILE = "compile"
    DECLARED_UNWIRED = "declared_unwired"
    RESERVED = "reserved"


class SectionSpec(BaseModel):
    """One row of the three-axis census — see the module docstring.

    ``core_reader_sites`` are the kgspin-core call sites that read the section
    from a bundle, as symbols rather than line numbers (line numbers rot; the
    reader-census test resolves symbols). Empty means no reader exists, which
    is the whole point of the ``DECLARED_UNWIRED`` and ``RESERVED``
    dispositions.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    disposition: SectionDisposition
    core_reader_sites: tuple[str, ...] = ()
    indexed_in_core_sections: bool = True
    emitted_by_blueprint: bool = True
    note: str = ""


# ---------------------------------------------------------------------------
# Section models
#
# Ordering follows core's SECTIONS index, with the two sections core reads but
# does not index appended.
# ---------------------------------------------------------------------------


class _Section(BaseModel):
    """Base for every section model: frozen, closed, empty-by-default.

    ``extra="forbid"`` is the repo-wide posture (an unvalidated
    extra key changes a canonical hash without ever being checked). It also
    makes this repo the place a new section key lands FIRST, which is the
    coupling that the four-way census divergence exists for want of.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")


# ---------------------------------------------------------------------------
# Bundle-sourced regex validation — malformed patterns AND ReDoS
# ---------------------------------------------------------------------------
#
# Four bundle fields carry a regex the consumer compiles and runs over document
# text: ``subtype_refinement.surface_suffix_pattern``,
# ``subtype_refinement.anti_promotion_pattern``,
# ``main_entity_header_patterns[]`` and — outside this block, same problem —
# ``entity_constraints.surface_suffix_keep_pattern``.
#
# A bundle is authored by a domain team and EDITED BY A WORKFLOW, so these are
# a trust boundary, not a constant. Python's ``re`` is a backtracking engine
# with no match timeout: a pattern with a quantified group whose body can also
# repeat — ``(a+)+``, ``(a*)*``, ``(x|x)*`` — takes exponential time on an input
# that ALMOST matches. On a per-document, per-sentence pass that is not a slow
# extraction; it is an extraction that never returns, in a repo whose whole
# posture is "fail loud, never silently degrade".
#
# The check is STATIC and runs at bundle load. Not a timing probe: a probe
# would have to actually run the pathological match to observe it, would be
# machine-dependent, and would put a wall-clock measurement inside a validator.
# Structure is what makes a pattern catastrophic, so structure is what is
# checked.
#
# The rule is deliberately narrow — an unbounded quantifier applied to a GROUP
# whose body itself contains an unbounded quantifier or an alternation. It is
# the shape every catastrophic-backtracking case shares, and it does not flag
# ordinary patterns: every regex kgspin-blueprint emits today passes
# unmodified (asserted in test_domain_ontology_blueprint_conformance).

#: ``*``, ``+``, and ``{n,}`` — the quantifiers with no upper bound. ``?`` and
#: ``{n,m}`` are bounded and cannot produce exponential backtracking.
_UNBOUNDED_QUANTIFIER = re.compile(r"[*+]|\{\d+,\}")


def _scan(pattern: str) -> Iterator[tuple[int, str]]:
    """Yield ``(index, char)`` for characters that are regex SYNTAX.

    Skips escaped characters and character-class interiors, so a literal
    ``+`` in ``[+]`` or ``\\+`` is not mistaken for a quantifier — the false
    positive that makes naive ReDoS heuristics reject valid patterns.
    """
    index = 0
    length = len(pattern)
    in_class = False
    while index < length:
        char = pattern[index]
        if char == "\\":
            index += 2
            continue
        if in_class:
            if char == "]":
                in_class = False
            index += 1
            continue
        if char == "[":
            in_class = True
            index += 1
            continue
        yield index, char
        index += 1


def _group_spans(pattern: str) -> list[tuple[int, int]]:
    """``(open, close)`` index pairs for every group, capturing or not."""
    stack: list[int] = []
    spans: list[tuple[int, int]] = []
    for index, char in _scan(pattern):
        if char == "(":
            stack.append(index)
        elif char == ")" and stack:
            spans.append((stack.pop(), index))
    return spans


def _body_can_repeat(body: str) -> bool:
    """Does this group body itself repeat, or offer overlapping alternatives?

    Either shape gives the engine two ways to consume the same input, which is
    what turns an outer repetition into exponential backtracking.
    """
    for index, char in _scan(body):
        if char == "|":
            return True
        if char in "*+" or (char == "{" and _UNBOUNDED_QUANTIFIER.match(body, index)):
            return True
    return False


def _catastrophic_group(pattern: str) -> str | None:
    """The first nested-quantifier construct in ``pattern``, or ``None``."""
    for open_index, close_index in sorted(_group_spans(pattern)):
        suffix = pattern[close_index + 1 :]
        outer = _UNBOUNDED_QUANTIFIER.match(suffix)
        if outer is None or outer.start() != 0:
            continue
        body = pattern[open_index + 1 : close_index]
        # Strip a group-modifier prefix (?:, ?=, ?!, ?<=, ?P<name>, …) so the
        # modifier's own characters are not read as the body.
        if body.startswith("?"):
            closing = body.find(">")
            body = body[closing + 1 :] if body.startswith("?P<") and closing != -1 else body[2:]
        if _body_can_repeat(body):
            return pattern[open_index : close_index + 1 + outer.end()]
    return None


def validate_bundle_regex(value: str | None, field_name: str) -> str | None:
    """Reject a bundle-sourced regex that will not compile, or that can hang.

    Used by every bundle field carrying a pattern the consumer runs over
    document text — including ``entity_constraints.surface_suffix_keep_pattern``,
    which is not a ``domain_ontology`` section but has exactly the same trust
    boundary and is validated through the same function so the two cannot
    diverge.

    Both failures are raised at bundle LOAD, where the error can name the field
    and the bundle. kgspin-core supplies no fallback pattern, so the
    alternative to raising here is a pass that silently does not
    fire, or one that does not return.
    """
    if value is None or not value.strip():
        return value
    try:
        re.compile(value)
    except re.error as exc:
        raise ValueError(
            f"{field_name} is not a valid regular expression ({exc}). "
            f"kgspin-core supplies no fallback pattern, "
            f"so a malformed pattern silently disables the pass that reads it."
        ) from exc
    catastrophic = _catastrophic_group(value)
    if catastrophic is not None:
        raise ValueError(
            f"{field_name} contains a catastrophic-backtracking construct "
            f"{catastrophic!r}: an unbounded quantifier applied to a group that "
            f"can itself repeat. Python's re engine has no match timeout, and "
            f"this shape takes exponential time on input that almost matches — "
            f"on a per-sentence pass that is a hang, not a slowdown. Rewrite "
            f"with a bounded quantifier ({{n,m}}), a possessive-equivalent "
            f"atomic construct, or a single quantifier instead of nested ones."
        )
    return value


def _compilable(value: str | None, field_name: str) -> str | None:
    """``domain_ontology``-scoped wrapper: prefixes the section path."""
    validate_bundle_regex(value, f"domain_ontology.{field_name}")
    return value


class TypePromotionRule(_Section):
    """One base-type -> target-type promotion, gated on an extractor signal.

    ``from_type`` / ``to_type`` carry the wire keys ``from`` / ``to``:
    ``from`` is a Python keyword, so the field is named ``from_type`` and
    aliased. ``model_dump(by_alias=True)`` reproduces core's wire keys exactly.
    """

    from_type: str = Field(
        default="",
        validation_alias=AliasChoices("from", "from_type"),
        serialization_alias="from",
        description=(
            "Base type the promotion applies to. Matched against the type the "
            "extractor assigned. Bundle-declared; kgspin-interface declares no "
            "type names."
        ),
    )
    to_type: str = Field(
        default="",
        validation_alias=AliasChoices("to", "to_type"),
        serialization_alias="to",
        description=(
            "Target type the promotion produces. kgspin-core additionally "
            "requires the target to be a declared child of the base type "
            "(TypeRegistry check) — a promotion this contract "
            "accepts can still be refused at runtime as cross-family."
        ),
    )
    when_domain_type_in: tuple[str, ...] = Field(
        default=(),
        description=(
            "Extractor domain_type signals that trigger this rule, compared "
            "case-insensitively by the consumer. Empty means the rule can "
            "never fire."
        ),
    )

    @model_validator(mode="after")
    def _both_ends_or_neither(self) -> TypePromotionRule:
        if bool(self.from_type.strip()) != bool(self.to_type.strip()):
            raise ValueError(
                "domain_ontology.type_promotion.rules[]: 'from' and 'to' must "
                "both be declared. A half-declared rule is silently skipped by "
                "kgspin-core, which is a config defect wearing the shape of a "
                "feature."
            )
        return self


class KnownOrganizationsPromotion(_Section):
    """Promotion applied on membership of the generic ``known_organizations``
    bundle list.

    A *generic* bundle field (``known_organizations``) was once wired into a
    *hardcoded* consumer. The rule
    below is that wiring, made declarable: the bundle says which base type the
    membership promotes and to what.
    """

    from_type: str = Field(
        default="",
        validation_alias=AliasChoices("from", "from_type"),
        serialization_alias="from",
        description="Base type the membership promotion applies to.",
    )
    to_type: str = Field(
        default="",
        validation_alias=AliasChoices("to", "to_type"),
        serialization_alias="to",
        description="Target type a listed member is promoted to.",
    )

    @model_validator(mode="after")
    def _both_ends_or_neither(self) -> KnownOrganizationsPromotion:
        if bool(self.from_type.strip()) != bool(self.to_type.strip()):
            raise ValueError(
                "domain_ontology.type_promotion.known_organizations: 'from' "
                "and 'to' must both be declared; kgspin-core ignores the rule "
                "unless both are present."
            )
        return self


class TypePromotion(_Section):
    """Soft-type promotion table. INERT: absent means no type is promoted."""

    rules: tuple[TypePromotionRule, ...] = Field(
        default=(),
        description=(
            "Ordered promotion rules; the consumer takes the first match. "
            "Empty means extractor-assigned types are never promoted from a "
            "domain_type signal."
        ),
    )
    known_organizations: KnownOrganizationsPromotion | None = Field(
        default=None,
        description=(
            "Promotion applied when an entity's surface form matches the "
            "bundle's ``known_organizations`` list. None means membership "
            "promotes nothing."
        ),
    )


class TypeFamilies(_Section):
    """Type-membership gates, keyed by the seam that reads each family.

    The keys are kgspin-core's seam names; the values are the consumer's type
    names. A family left empty means the gate reading it never fires — which
    is a recall loss, never a corruption.

    Closed by design: a new family name is a new engine seam, and a new engine
    seam is a contract change that lands here before a bundle can author it.
    """

    person_like: tuple[str, ...] = Field(
        default=(),
        description=(
            "Types the surname-condensation merge treats as one family. Empty "
            "means the surname merge pass does not run."
        ),
    )
    organization_like: tuple[str, ...] = Field(
        default=(),
        description=(
            "Types the structural precision sieve is scoped to. Empty means "
            "the sieve is scoped to nothing and drops nothing."
        ),
    )
    actor: tuple[str, ...] = Field(
        default=(),
        description=(
            "Types admitted as actors by the strict-actor roster. Empty means "
            "the roster filters nothing."
        ),
    )
    honorific_anchor: tuple[str, ...] = Field(
        default=(),
        description=(
            "Types an honorific-prefixed span may anchor to. Empty means the "
            "honorific anchor sieve emits nothing."
        ),
    )
    title_anchor: tuple[str, ...] = Field(
        default=(),
        description=(
            "Types a role-title-prefixed span may anchor to. Empty means the "
            "title anchor sieve emits nothing."
        ),
    )
    fuzzy_snap: tuple[str, ...] = Field(
        default=(),
        description=(
            "Types eligible for the resolver's fuzzy surface-form snap. Empty "
            "means the snap gate does not fire."
        ),
    )


class SelectivityTypes(_Section):
    """Leaf-vs-parent split used by the coalescence selectivity term.

    DECLARED_UNWIRED: the consuming config fields exist in kgspin-core
    (``CoalescenceConfig.selectivity_{leaf,parent}_types``) but nothing reads
    this section from the bundle to populate them, so a bundle declaring it
    changes no behaviour today. Declared here because kgspin-blueprint emits
    it and core's index publishes it.
    """

    leaf: tuple[str, ...] = Field(
        default=(),
        description="Types treated as specific. Empty ⇒ selectivity term 0.",
    )
    parent: tuple[str, ...] = Field(
        default=(),
        description="Types treated as general. Empty ⇒ selectivity term 0.",
    )


class MainEntityDeclarationSubtype(_Section):
    """The (family, subtype) a main-entity declaration's aliases index under.

    Both halves are required together by the consumer: it layers aliases only
    when family AND subtype are non-empty.
    """

    family: str = Field(
        default="",
        description=(
            "Canonical family key the alias index is stored under. Empty ⇒ no "
            "aliases are layered."
        ),
    )
    subtype: str = Field(
        default="",
        description=(
            "Subtype the protagonist's aliases resolve to within that family."
        ),
    )

    @model_validator(mode="after")
    def _both_or_neither(self) -> MainEntityDeclarationSubtype:
        if bool(self.family.strip()) != bool(self.subtype.strip()):
            raise ValueError(
                "domain_ontology.main_entity_declaration_subtype: 'family' and "
                "'subtype' must both be declared. kgspin-core layers no "
                "aliases unless both are present, so a half-declared section "
                "is an inert config that looks live."
            )
        return self


class SubtypeRefinement(_Section):
    """Surface-form and context rules that refine a base type to a subtype."""

    target_subtype: str = Field(
        default="",
        description=(
            "Subtype the refinement promotes to. Empty ⇒ the refinement pass "
            "does not run, whatever else this section declares."
        ),
    )
    surface_suffix_pattern: str | None = Field(
        default=None,
        description=(
            "Regex whose match on an entity's surface form admits promotion. "
            "Compiled case-insensitively by the consumer."
        ),
    )
    anti_promotion_pattern: str | None = Field(
        default=None,
        description=(
            "Regex whose match VETOES promotion, applied after the suffix "
            "pattern. Compiled case-insensitively by the consumer."
        ),
    )
    context_keywords: tuple[str, ...] = Field(
        default=(),
        description=(
            "Cross-section context phrases that admit context-driven "
            "promotion. Lower-cased by the consumer before comparison."
        ),
    )

    @field_validator("surface_suffix_pattern")
    @classmethod
    def _suffix_compiles(cls, v: str | None) -> str | None:
        return _compilable(v, "subtype_refinement.surface_suffix_pattern")

    @field_validator("anti_promotion_pattern")
    @classmethod
    def _anti_compiles(cls, v: str | None) -> str | None:
        return _compilable(v, "subtype_refinement.anti_promotion_pattern")


class OffersRule(_Section):
    """Identity of the keyword-triggered subject->object discovery rule.

    All three fields or none: kgspin-core raises ``DomainOntologyMissing`` on a
    half-declared section rather than completing it from memory, and this
    contract refuses the same shape at load time.
    """

    predicate: str = Field(
        default="",
        description=(
            "Predicate the rule emits. A bundle-declared relationship name — "
            "never an enum member here."
        ),
    )
    subject_type: str = Field(
        default="", description="Type the rule requires in the subject slot."
    )
    object_type: str = Field(
        default="", description="Type the rule stamps on the emitted object."
    )

    @model_validator(mode="after")
    def _all_three_or_none(self) -> OffersRule:
        declared = [
            bool(self.predicate.strip()),
            bool(self.subject_type.strip()),
            bool(self.object_type.strip()),
        ]
        if any(declared) and not all(declared):
            raise ValueError(
                "domain_ontology.offers_rule: predicate, subject_type and "
                "object_type are required together. kgspin-core raises "
                "DomainOntologyMissing on a half-declared rule — "
                "'half-declared is not a licence to complete it from memory'."
            )
        return self


class SieveRoleSpec(_Section):
    """The two role type-sets one structural sieve looks a predicate up by.

    The MECHANISM each sieve implements is genre-structural and stays in the
    engine; WHICH types play the two roles is the consumer's, and is this.
    """

    source_types: tuple[str, ...] = Field(
        default=(),
        description="Types admitted in the source role. Empty ⇒ sieve emits nothing.",
    )
    target_types: tuple[str, ...] = Field(
        default=(),
        description="Types admitted in the target role. Empty ⇒ sieve emits nothing.",
    )
    subject_type: str = Field(
        default="",
        description=(
            "Type stamped on the emitted subject, where the sieve emits one. "
            "Empty ⇒ that sieve returns nothing."
        ),
    )
    object_type: str = Field(
        default="",
        description=(
            "Type stamped on the emitted object, where the sieve emits one. "
            "Empty ⇒ that sieve returns nothing."
        ),
    )
    section_keywords: tuple[str, ...] = Field(
        default=(),
        description=(
            "Document-section headings that scope the sieve, where it is "
            "section-scoped. Empty ⇒ a section-scoped sieve returns nothing."
        ),
    )


class SieveRoleTypes(_Section):
    """Role type-sets per structural sieve, keyed by the sieve's seam name."""

    signature_block: SieveRoleSpec | None = Field(
        default=None,
        description=(
            "Roles for the signature-block sieve (a signer named in a "
            "document's signature block, related to the protagonist)."
        ),
    )
    prose_peer: SieveRoleSpec | None = Field(
        default=None,
        description=(
            "Roles for the prose peer-mention sieve (a peer named alongside "
            "the protagonist inside a scoped section)."
        ),
    )


class CommonNounRoles(_Section):
    """Vocabulary and scope for common-noun role resolution.

    Both halves are load-bearing: the consumer resolves nothing unless it has
    both the role words and the types the roles are scoped to.
    """

    keywords: tuple[str, ...] = Field(
        default=(),
        description=(
            "Common nouns that name a role in this consumer's documents. "
            "Lower-cased by the consumer before comparison."
        ),
    )
    scope_types: tuple[str, ...] = Field(
        default=(),
        description=(
            "Types a role is scoped to when merging it onto the proper noun "
            "the document defines it as."
        ),
    )


class PatternNegatives(_Section):
    """Bundle-level negative training sentences, by pattern type.

    Default negative-training sentences are behaviour, not
    documentation: they are compiled into a fingerprint's negative pole and
    move its decision boundary. kgspin-core ships none; a definition that
    under-supplies negatives and finds nothing here FAILS compilation.

    Keys are kgspin-core's two ``PatternDefinition.pattern_type`` values. A
    third pattern type is a contract change and lands here first.
    """

    entity: tuple[str, ...] = Field(
        default=(),
        description=(
            "Contrastive sentences for entity fingerprints whose definition "
            "under-supplies its own negatives."
        ),
    )
    relationship: tuple[str, ...] = Field(
        default=(),
        description=(
            "Contrastive sentences for relationship fingerprints whose "
            "definition under-supplies its own negatives."
        ),
    )


class LexicalCueTargetTypes(_Section):
    """Which type each lexical cue vocabulary votes FOR.

    An earlier evacuation moved the *words* to the bundle and left the
    *targets* in the engine; this is the other half. Keys mirror the bundle's
    ``lexical_*`` cue fields.

    REQUIRED_IF_SUPPLIED: a bundle that ships cue words for a vocabulary and
    no target for it has authored a booster that can never fire, and
    kgspin-core raises rather than guessing. This contract cannot see the cue
    words (they are separate bundle fields), so it declares the shape and
    leaves the cross-field check where the words are.
    """

    country_names: str | None = Field(
        default=None,
        description=(
            "Type the country-name cue vocabulary votes for. None ⇒ the cue "
            "does not vote (and raises at the consumer if words are supplied)."
        ),
    )
    corporate_suffixes: str | None = Field(
        default=None,
        description=(
            "Type the legal-form-suffix cue vocabulary votes for. None ⇒ the "
            "cue does not vote."
        ),
    )
    given_names: str | tuple[str, ...] | None = Field(
        default=None,
        description=(
            "Type, or ordered preference ladder of types, the given-name cue "
            "vocabulary votes for. The consumer accepts a bare string or a "
            "ladder; None ⇒ the cue does not vote."
        ),
    )


class TypeSignatureTargets(_Section):
    """Which type each un-keyed type-SIGNATURE tier votes for.

    The keyed signature tiers name their target type as a bundle key and
    always did. Three tiers did not, and hardcoded one. Keys below are those
    three tiers' seam names.
    """

    trademark_markers: str | None = Field(
        default=None,
        description="Type the trademark-marker tier votes for. None ⇒ tier does not fire.",
    )
    regulator_acronyms: str | None = Field(
        default=None,
        description="Type the acronym tier votes for. None ⇒ tier does not fire.",
    )
    proper_noun_shape: str | None = Field(
        default=None,
        description=(
            "Type the camel-case / all-caps shape fallback votes for. None ⇒ "
            "the shape fallback does not fire."
        ),
    )


# ---------------------------------------------------------------------------
# The block
# ---------------------------------------------------------------------------


class DomainOntology(_Section):
    """The consumer's type system, as carried on the bundle.

    Every field defaults empty, so a domain-free bundle — the legitimate state
    of any engine test double and of any consumer that has not declared an
    ontology yet — validates unchanged. Nothing here has a value default, and
    the contract gate proves it.

    ``extra="forbid"``: a section kgspin-core grows lands in this model before
    a bundle can author it. That coupling is deliberate. Core's own SECTIONS
    docstring drifted four ways from its reader set precisely because nothing
    forced the declaration through one place.
    """

    # --- read at extraction time -------------------------------------------
    main_entity_type_priors: dict[str, float] = Field(
        default_factory=dict,
        description=(
            "Type distribution carried by an injected main-entity slug, as "
            "{type: weight}. REQUIRED by kgspin-core at the two main-entity "
            "injections and the self-reference emission: a bundle that "
            "switches those features on and declares no distribution raises "
            "DomainOntologyMissing. Open map — kgspin-interface declares no "
            "type names."
        ),
    )
    lexical_cue_target_types: LexicalCueTargetTypes = Field(
        default_factory=LexicalCueTargetTypes,
        description="Which type each lexical cue vocabulary votes for.",
    )
    type_families: TypeFamilies = Field(
        default_factory=TypeFamilies,
        description="Type-membership gates, keyed by the seam that reads each family.",
    )
    selectivity_types: SelectivityTypes = Field(
        default_factory=SelectivityTypes,
        description=(
            "Leaf-vs-parent split for the coalescence selectivity term. "
            "DECLARED_UNWIRED — no kgspin-core reader pulls this from the "
            "bundle today."
        ),
    )
    type_promotion: TypePromotion = Field(
        default_factory=TypePromotion,
        description="Soft-type promotion table.",
    )
    main_entity_declaration_subtype: MainEntityDeclarationSubtype = Field(
        default_factory=MainEntityDeclarationSubtype,
        description="The (family, subtype) a main-entity declaration's aliases index under.",
    )
    subtype_refinement: SubtypeRefinement = Field(
        default_factory=SubtypeRefinement,
        description="Surface-form and context rules refining a base type to a subtype.",
    )
    offers_rule: OffersRule = Field(
        default_factory=OffersRule,
        description=(
            "Identity of the keyword-triggered subject->object discovery "
            "rule: predicate plus its two types."
        ),
    )
    sieve_role_types: SieveRoleTypes = Field(
        default_factory=SieveRoleTypes,
        description="Role type-sets per structural sieve.",
    )
    type_signature_targets: TypeSignatureTargets = Field(
        default_factory=TypeSignatureTargets,
        description=(
            "Which type each un-keyed type-signature tier votes for. Read by "
            "kgspin-core; NOT in core's SECTIONS index."
        ),
    )
    common_noun_roles: CommonNounRoles = Field(
        default_factory=CommonNounRoles,
        description=(
            "Vocabulary and scope for common-noun role resolution. Read by "
            "kgspin-core; NOT in core's SECTIONS index."
        ),
    )

    # --- read at compile time ----------------------------------------------
    pattern_negatives: PatternNegatives = Field(
        default_factory=PatternNegatives,
        description=(
            "Bundle-level negative training sentences by pattern type. Read at "
            "COMPILE time; absent means an under-supplied definition fails "
            "compilation rather than being completed from another domain."
        ),
    )

    # --- declared, not yet wired -------------------------------------------
    main_entity_header_patterns: tuple[str, ...] = Field(
        default=(),
        description=(
            "Regexes that read a main entity out of a document header. "
            "DECLARED_UNWIRED — kgspin-core's resolver takes these as a "
            "constructor argument and nothing populates it from the bundle "
            "today."
        ),
    )

    # --- reserved: indexed by core, no reader anywhere ----------------------
    main_entity_prompt_types: tuple[str, ...] = Field(
        default=(),
        description=(
            "Entity-type vocabulary offered to the LLM in the main-entity "
            "prompt. RESERVED — published in kgspin-core's SECTIONS index, "
            "read by nothing in kgspin-core; callers build their own prompt "
            "template. Declaring it changes no behaviour."
        ),
    )
    identifier_fields: tuple[str, ...] = Field(
        default=(),
        description=(
            "Registry identifier scheme names carried per hub. RESERVED — "
            "published in kgspin-core's SECTIONS index, read by nothing; hub "
            "identifiers arrive from the admin wire row, not from this "
            "section."
        ),
    )

    @field_validator("main_entity_header_patterns")
    @classmethod
    def _header_patterns_compile(cls, v: tuple[str, ...]) -> tuple[str, ...]:
        for pattern in v:
            _compilable(pattern, "main_entity_header_patterns")
        return v

    @field_validator("main_entity_type_priors")
    @classmethod
    def _priors_are_finite(cls, v: dict[str, float]) -> dict[str, float]:
        for key, weight in v.items():
            if not isinstance(weight, (int, float)) or isinstance(weight, bool):
                raise ValueError(
                    f"domain_ontology.main_entity_type_priors[{key!r}] must be "
                    f"a number; got {type(weight).__name__}."
                )
            if weight < 0.0:
                raise ValueError(
                    f"domain_ontology.main_entity_type_priors[{key!r}] is "
                    f"{weight}; a type-distribution weight cannot be negative."
                )
        return v

    def declared_sections(self) -> tuple[str, ...]:
        """Section names this instance actually declares something under.

        "Declares something" is the consumer's own emptiness test: kgspin-core
        treats ``None``, ``{}``, ``[]`` and ``""`` as absent, so a section
        present-but-empty is not declared for any purpose that matters.
        """
        out: list[str] = []
        for name in type(self).model_fields:
            value: Any = getattr(self, name)
            if isinstance(value, BaseModel):
                if any(
                    bool(getattr(value, sub))
                    for sub in type(value).model_fields
                ):
                    out.append(name)
            elif value:
                out.append(name)
        return tuple(out)


# ---------------------------------------------------------------------------
# The census
# ---------------------------------------------------------------------------

#: Three-axis census, pinned against kgspin-core `core-stable-20260813.3`
#: (7f4c0e04) and kgspin-blueprint `0fe4ff4`
#: (`financial-v0.2.4-schema-completion.yaml`). The reader-census contract test
#: re-derives the ``core_reader_sites`` axis from core's source and fails on
#: drift, so this table cannot quietly go stale the way core's own SECTIONS
#: index did.
DOMAIN_ONTOLOGY_SECTIONS: dict[str, SectionSpec] = {
    "main_entity_type_priors": SectionSpec(
        disposition=SectionDisposition.REQUIRED,
        core_reader_sites=(
            "execution/slug_fan_out.py::_fan_out_slugs",
            "execution/fan_out_orchestrator.py::fan_out_pass",
        ),
    ),
    "lexical_cue_target_types": SectionSpec(
        disposition=SectionDisposition.REQUIRED_IF_SUPPLIED,
        core_reader_sites=(
            "execution/type_scorer.py::_build_lexical_cue_target_types",
        ),
    ),
    "type_families": SectionSpec(
        disposition=SectionDisposition.INERT,
        core_reader_sites=(
            "execution/fan_out_orchestrator.py::fan_out_pass",
            "execution/entity_filters.py::org_like_types_from_bundle",
            "execution/extractors/discovery_deep.py::_run_h_module_deep_loop",
            "execution/extractors/_post_dispatch.py::run_l_module_post_dispatch",
            "execution/resolution_engine.py::ResolutionEngine.snap_entity",
        ),
    ),
    "selectivity_types": SectionSpec(
        disposition=SectionDisposition.DECLARED_UNWIRED,
        core_reader_sites=(),
        note=(
            "CoalescenceConfig.selectivity_{leaf,parent}_types exist and "
            "default empty; no bundle-side wiring populates them."
        ),
    ),
    "type_promotion": SectionSpec(
        disposition=SectionDisposition.INERT,
        core_reader_sites=(
            "execution/resolution_engine.py::ResolutionEngine._promote_entity_type",
        ),
    ),
    "main_entity_declaration_subtype": SectionSpec(
        disposition=SectionDisposition.INERT,
        core_reader_sites=(
            "execution/kg_orchestrator.py::KnowledgeGraphExtractor.extract",
        ),
    ),
    "subtype_refinement": SectionSpec(
        disposition=SectionDisposition.INERT,
        core_reader_sites=(
            "execution/_subtype_refinement.py::SubtypeRefinementRules.from_bundle",
        ),
    ),
    "offers_rule": SectionSpec(
        disposition=SectionDisposition.INERT,
        core_reader_sites=(
            "execution/entity_detection/rules/discovery_l_module/offers_rule.py"
            "::resolve_offers_rule_spec",
        ),
        note="Raises DomainOntologyMissing when half-declared.",
    ),
    "sieve_role_types": SectionSpec(
        disposition=SectionDisposition.INERT,
        core_reader_sites=(
            "execution/discovery_rapid_patterns.py::signature_block_to_candidates",
            "execution/discovery_rapid_patterns.py::prose_competitor_to_candidates",
        ),
    ),
    "main_entity_header_patterns": SectionSpec(
        disposition=SectionDisposition.DECLARED_UNWIRED,
        core_reader_sites=(),
        note=(
            "h_module/resolver.py takes main_entity_header_patterns as a "
            "constructor kwarg defaulting to an empty tuple; no caller "
            "populates it from the bundle."
        ),
    ),
    "main_entity_prompt_types": SectionSpec(
        disposition=SectionDisposition.RESERVED,
        core_reader_sites=(),
        emitted_by_blueprint=False,
        note=(
            "Indexed in core's SECTIONS; no reader anywhere in kgspin-core. "
            "Callers pass a prebuilt main_entity_prompt_template instead."
        ),
    ),
    "identifier_fields": SectionSpec(
        disposition=SectionDisposition.RESERVED,
        core_reader_sites=(),
        emitted_by_blueprint=False,
        note=(
            "Indexed in core's SECTIONS; no reader anywhere. HubEntry."
            "identifiers is populated from the admin wire row by scheme."
        ),
    ),
    "pattern_negatives": SectionSpec(
        disposition=SectionDisposition.COMPILE,
        core_reader_sites=(
            "cli/commands.py::cmd_compile",
            "compile/negative_pole.py::negative_pole_is_explicit",
        ),
    ),
    "type_signature_targets": SectionSpec(
        disposition=SectionDisposition.INERT,
        core_reader_sites=("execution/type_scorer.py::_signature_targets",),
        indexed_in_core_sections=False,
        note="Read by core, absent from core's SECTIONS index — mismatch row.",
    ),
    "common_noun_roles": SectionSpec(
        disposition=SectionDisposition.INERT,
        core_reader_sites=(
            "execution/stitcher.py::Stitcher.resolve_common_noun_roles",
        ),
        indexed_in_core_sections=False,
        note="Read by core, absent from core's SECTIONS index — mismatch row.",
    ),
}

#: Sections with a live kgspin-core reader — the census axis that decides
#: whether declaring a value can change behaviour.
SECTIONS_WITH_CORE_READER: frozenset[str] = frozenset(
    name for name, spec in DOMAIN_ONTOLOGY_SECTIONS.items() if spec.core_reader_sites
)

#: The four sections on which core's SECTIONS index and kgspin-blueprint's
#: emitted set disagree. Reconciled here; asserted by the contract
#: tests in both directions so the reconciliation cannot rot silently.
FOUR_SECTION_MISMATCH: frozenset[str] = frozenset(
    {
        "type_signature_targets",
        "common_noun_roles",
        "main_entity_prompt_types",
        "identifier_fields",
    }
)


__all__ = [
    "DOMAIN_ONTOLOGY_FIELD",
    "DOMAIN_ONTOLOGY_SECTIONS",
    "FOUR_SECTION_MISMATCH",
    "SECTIONS_WITH_CORE_READER",
    "CommonNounRoles",
    "DomainOntology",
    "KnownOrganizationsPromotion",
    "LexicalCueTargetTypes",
    "MainEntityDeclarationSubtype",
    "OffersRule",
    "PatternNegatives",
    "SectionDisposition",
    "SectionSpec",
    "SelectivityTypes",
    "SieveRoleSpec",
    "SieveRoleTypes",
    "SubtypeRefinement",
    "TypeFamilies",
    "TypePromotion",
    "TypePromotionRule",
    "TypeSignatureTargets",
    "validate_bundle_regex",
]
