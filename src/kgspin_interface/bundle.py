"""Bundle types — the canonical domain schema.

These types represent the DOMAIN content (the WHAT) — entity types,
relationship patterns, keywords, stoplists, examples — *and* the ~50
workflow-editable per-domain DOMAIN-classified runtime tunables.

The ~50 BUNDLE-classified fields carry typed range constraints. This makes
the BUNDLE configuration surface explicit, typed, and
bounded — reducing a class of "silent degradation" failures where invalid
tunings produced bad extractions without warning.

## Range-constraint rubric

| Field shape | Constraint | Why this bound |
|---|---|---|
| Threshold / probability / confidence | ``Field(ge=0.0, le=1.0)`` | All thresholds gate a probability or confidence score; values outside the unit interval are unrepresentable. |
| ``top_k`` bound | ``Field(ge=1, le=20)`` | ``top_k=0`` is meaningless; ``top_k>20`` has not been observed productive in tuning runs and risks runaway combinatorics. |
| ``min_entity_length`` | ``Field(ge=1, le=20)`` | ``min_entity_length=0`` admits empty strings; ``>20`` would prune most proper nouns. |
| Ratio / scaling factor (e.g., ``fan_out_type_compat_dominant_ratio``) | ``Field(ge=0.0)`` | Ratios above 1.0 are legitimate (a 2x dominance ratio makes sense); only a non-negative floor is meaningful. |
| Heuristic weight vectors | each entry ``[0.0, 1.0]`` via ``field_validator`` | Weights normalized to the unit interval by convention; out-of-range entries silently break the scorer. |
| Literal-bounded enum (``hybrid_search_mode``, ``fan_out_entity_mode``) | ``Literal[...]`` | Enum-shaped; Pydantic ``Literal`` rejects out-of-set values. |
| Free-form string (``linguistic_schema``) | no range | Validation enforced externally. |

Both the mechanical engine and any trainer sibling import Bundle from
this module. There is no parallel "engine bundle model" vs "trainer
bundle model."

The authoring-shape sub-models (``EntityType``, ``RelationshipPattern``,
etc.) and the Bundle root model use ``extra="forbid"`` to prevent
shadow-schema leakage into canonical hashes. The ~50 flat-field
tunables added here were derived, historically, from the engine's runtime
tunables dataclass — defaults kept verbatim so that "no YAML override → same
runtime behavior" held across the two type surfaces.

**That lineage is CLOSED (0.42.0).** The engine
dataclass is deleted, and the surface a PLUGIN reads its tunables from is no
longer any mirror of it: see "THE PLUGIN-FACING TUNABLES CONTRACT" at the foot
of this module, derived from the domain-bundle dictionary of record. Nineteen
fields left this model in that cutover — every one a mirrored tunable with no
home in any domain schema, which a plugin could read and always get back a
default the domain never chose. What remains here is the AUTHORING /
compile-time contract on its own archived-schema lineage: a different question,
about a different artifact, from what a plugin sees.
"""

from __future__ import annotations

import json
import warnings
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from kgspin_interface.domain_ontology import DomainOntology, validate_bundle_regex
from kgspin_interface.exceptions import MalformedArtifactError
from kgspin_interface.hashing import sha256_hex
from kgspin_interface.models import ModelTask
from kgspin_interface.provenance import ProvenanceTriple
from kgspin_interface.schema_dictionary import (
    declared_paths,
    domain_schema_version,
    path_value_type,
)


class Example(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    text: str
    is_positive: bool = True


class DependencyPattern(BaseModel):
    """A typed spaCy dependency pattern for subject/object extraction.

    Previously dict[str, Any]; typed so an unvalidated pattern cannot pass.
    """
    model_config = ConfigDict(frozen=True, extra="forbid")

    dep: str = ""
    prep_token: str = ""
    position: str = ""


class SemanticAnchor(BaseModel):
    """One affix that IMPLIES a type when it appears on a surface form.

    Matched as a literal, lower-cased substring by kgspin-core
    (``anchor_scanner.DeterministicAnchor``), not as a regex — so no pattern
    compilation is validated here.
    """
    model_config = ConfigDict(frozen=True, extra="forbid")

    pattern: str = Field(description="The affix text, e.g. 'Inc.' or 'Dr.'")
    strip: bool = Field(
        default=True,
        description=(
            "Whether the affix is removed from the surface form once it has "
            "been used as type evidence. Defaults True, matching kgspin-core's "
            "``entry.get('strip', True)``."
        ),
    )


class SemanticAnchors(BaseModel):
    """Affix evidence for a type, split by which end of the surface it sits on.

    MODELLED IN v5. Renamed from ``deterministic_anchors``: the 'deterministic'
    discriminator was retired, since everything on this
    path is deterministic and the word therefore distinguished nothing.

    Zero bundles author the old name, so there is no content migration — but the
    leaf must exist on the model for v5 to render, and ``extra="forbid"`` means
    a bundle authoring it before it is modelled is REJECTED rather than ignored.
    """
    model_config = ConfigDict(frozen=True, extra="forbid")

    prefix: tuple[SemanticAnchor, ...] = ()
    suffix: tuple[SemanticAnchor, ...] = ()


class EntitySubtype(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    semantic_definition: str = ""
    keywords: tuple[str, ...] = ()
    stoplist: tuple[str, ...] = ()
    blocklist: tuple[str, ...] = ()
    positive_examples: tuple[str, ...] = ()
    negative_examples: tuple[str, ...] = ()
    spacy_ner_map: dict[str, float] = Field(
        default_factory=dict,
        description=(
            "Maps spaCy NER labels to type prior probabilities, "
            "e.g. {'ORG': 0.3}"
        ),
    )
    require_proper_modifier: bool = False
    # v5: affix evidence for this subtype. kgspin-core's collector
    # (``anchor_scanner._collect_from_type``) RECURSES into subtypes, so this
    # leaf must exist at both levels — modelling it on the type alone would be
    # a half-migration of exactly that shape.
    semantic_anchors: SemanticAnchors | None = None
    # Per-entry entity-anchor master switch.
    # `True` → entry participates in the entity-anchor head; `False` →
    # entry is skipped at the head's enumeration phase before
    # entity_confidence_floor / similarity gates run. `None`/absent is
    # ALSO skipped: per-entry `enabled` is
    # strict-deny, so only an explicit `True` runs, and kgspin-core's
    # compiler now REFUSES a present anchor entry that omits it.
    enabled: bool | None = Field(
        default=None,
        description=(
            "Optional per-entry toggle for the entity-anchor head. "
            "True = active; False and None/absent are both skipped at "
            "enumeration (strict-deny: kgspin-core runs only an explicit "
            "True)."
        ),
    )


class EntityType(BaseModel):
    """A top-level entity type (e.g., ORG, PERSON, PRODUCT).

    spacy_ner_map at this level sets the parent type prior. Subtype-level
    spacy_ner_map entries override for finer classification. Precedence:
    subtype map takes priority; parent map provides fallback priors.
    """
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    semantic_definition: str = ""
    color: str = Field(
        default="#AAAAAA",
        description=(
            "Hex color for visualization. Presentational metadata "
            "carried in the bundle for demo UI convenience."
        ),
    )
    subtypes: tuple[EntitySubtype, ...] = ()
    spacy_ner_map: dict[str, float] = Field(default_factory=dict)
    # v5: affix evidence for this type. See EntitySubtype.semantic_anchors —
    # the collector reads the same leaf at both levels.
    semantic_anchors: SemanticAnchors | None = None


class AnchorKeywords(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    keywords: tuple[str, ...] = ()
    subject_patterns: tuple[DependencyPattern, ...] = ()
    object_patterns: tuple[DependencyPattern, ...] = ()
    # v5 naming wave. This is an ASSIGNED STRENGTH, not a bound.
    # The fleet-wide rule reserves ``confidence`` for ESTIMATES and
    # ``*_floor`` / ``min_*`` for BOUNDS. The old name was load-bearing in the
    # old anchor-head logic, which turned on this field being read as a
    # bound it never was — so the rename removes the invitation to misread it,
    # not just the word.
    signal_strength: float = Field(default=0.3, ge=0.0, le=1.0)
    # Per-entry relationship-anchor master switch.
    # `True` → entry participates in the relationship-anchor head;
    # `False` → entry is skipped at enumeration before the strength
    # gates run. `None`/absent is ALSO skipped: per-entry `enabled` is
    # strict-deny, so only an explicit `True`
    # runs. Prefer `enabled: false` over
    # `signal_strength: 0.0` to disable an entry: the strength is
    # author-declared data, not a disable channel.
    enabled: bool | None = Field(
        default=None,
        description=(
            "Optional per-entry toggle for the relationship-anchor "
            "head. True = active; False and None/absent are both "
            "skipped at enumeration (strict-deny: kgspin-core runs only "
            "an explicit True)."
        ),
    )


class ExtractionHints(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    object_coreference_to_main: bool = False
    subject_coreference: bool = False


# dep_anchor allowed-value vocabulary. Mirrors kgspin-core's
# compiled contract verbatim: the two bare dependency labels plus the
# ``prep:<token>`` family. SSOT lives in core's compile; this layer
# validates entry shape only.
_DEP_ANCHOR_BARE_VALUES: frozenset[str] = frozenset({"poss", "compound"})
_DEP_ANCHOR_PREP_PREFIX: str = "prep:"


class RelationshipPattern(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    semantic_definition: str = ""
    source_entity_types: tuple[str, ...] = ()
    target_entity_types: tuple[str, ...] = ()
    anchor_keywords: AnchorKeywords | None = None
    equivalents: tuple[str, ...] = ()
    positive_examples: tuple[str, ...] = ()
    negative_examples: tuple[str, ...] = ()
    extraction_hints: ExtractionHints | None = None
    # Declares that this relation ALSO fires keyword-free when a typed
    # syntactic dependency holds between a ``source_entity_types`` entity
    # (possessor / head) and a ``target_entity_types`` entity (possessed /
    # dependent). Possessor=source, possessed=target. Allowed entries:
    # ``"poss"``, ``"compound"``, or ``"prep:<token>"`` (e.g. ``"prep:on"``).
    #
    # **SSOT = kgspin-core's compiled contract** — this repo MIRRORS the
    # field name/shape verbatim and validates entry SHAPE only. The
    # ``(source_type, target_type, dep) → relation`` uniqueness invariant
    # is enforced in core's compile HALT, NOT here (avoiding a split
    # contract).
    #
    # **Additive / default-OFF:** absent (``()``) → behavior byte-identical
    # to today. Represented as ``tuple[str, ...]`` to match this frozen
    # authoring model's list-field idiom (cf. ``source_entity_types``,
    # ``equivalents``), which is the faithful interface-side mirror of
    # core's ``list[str]`` wire shape.
    dep_anchor: tuple[str, ...] = ()

    @field_validator("dep_anchor")
    @classmethod
    def _validate_dep_anchor(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        """Reject malformed ``dep_anchor`` entries with a clear message.

        Allowed: ``"poss"``, ``"compound"``, or ``"prep:<token>"`` where
        ``<token>`` is a non-empty preposition surface form. Validates
        SHAPE only — cross-relation uniqueness lives in core's compile
        HALT (no split SSOT)."""
        for index, entry in enumerate(value):
            if entry in _DEP_ANCHOR_BARE_VALUES:
                continue
            if entry.startswith(_DEP_ANCHOR_PREP_PREFIX):
                token = entry[len(_DEP_ANCHOR_PREP_PREFIX):]
                if token:
                    continue
            raise ValueError(
                "dep_anchor entries must be one of "
                f"{sorted(_DEP_ANCHOR_BARE_VALUES)} or "
                '"prep:<token>" with a non-empty token (e.g. "prep:on"); '
                f"got {entry!r} at index {index}"
            )
        return value


class MasterDataAdapter(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    storage: str = ""
    path: str = ""
    capabilities: tuple[str, ...] = ()


class MasterDataConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    adapters: dict[str, MasterDataAdapter] = Field(default_factory=dict)


class Preprocessor(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    version: str = ""  # PluginSpec version pin (e.g., "1.0.0"); blank = legacy bundles
    phase: str = "pre"
    file_types: tuple[str, ...] = ()


class ConnectivitySieveConfig(BaseModel):
    """Post-extraction precision sieve configuration."""
    model_config = ConfigDict(frozen=True, extra="forbid")

    enabled: bool = False
    max_seed_hops: int = Field(default=3, ge=1)
    max_hub_degree: int = Field(default=20, ge=1)
    hub_whitelist: tuple[str, ...] = ()
    min_reachability: float = Field(default=0.2, ge=0.0, le=1.0)
    additional_seeds: tuple[str, ...] = ()


class ModelDependency(BaseModel):
    """Bundle-declared dependency on a domain model.

    A bundle entry that says "this domain expects a model of this
    ``task`` to be available; resolve it at runtime against the spec
    below". Distinct from ``InstallationConfig.model_pins`` (per-
    deployment override) and from ``PipelineFeatures`` (operator on/off
    switch) — see :mod:`kgspin_interface.models` for the three-tier
    resolution discussion.

    ``spec`` is one of:

    - **semver range** — ``">=v0.2"``, ``"~v0.2"``, ``">=v0.2,<v0.3"``.
      Admin's registry resolves to the latest version satisfying the
      range. Range grammar follows PEP 440 / npm-semver hybrid as
      adopted by admin (out of this repo's scope to enforce).
    - **exact version** — ``"v0.2.1"`` — pins to exactly this version.
    - **``"latest"``** — admin resolves to the highest registered
      version for this ``(domain, task)`` pair. The bundle's ``domain``
      field implies the ``domain`` half of the resolution key.

    Range semantics are intentionally NOT enforced at the model layer:
    admin-side validation lives downstream. This contract layer
    only pins the field shape so that consumers don't see ``spec`` as
    arbitrary ``Any``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    task: ModelTask = Field(
        description=(
            "Task this dependency targets. One of the five "
            "``ModelTask`` literals from "
            ":mod:`kgspin_interface.models`."
        ),
    )
    spec: str = Field(
        default="latest",
        min_length=1,
        description=(
            "Version selector — semver range (``\">=v0.2\"``), exact "
            "version (``\"v0.2.1\"``), or the literal token "
            "``\"latest\"``. Admin's registry resolves at runtime; "
            "see ``ModelDependency`` docstring for grammar notes."
        ),
    )


class ModelReference(BaseModel):
    """Fully-resolved pointer to a domain model in admin's registry.

    Carried directly on a ``Bundle`` to declare "for this domain version,
    use exactly this trained-pipeline model for this purpose." Distinct
    from ``ModelDependency`` (range-spec pointer resolved at runtime by
    admin) and from ``ModelPin`` (per-deployment override layer) — see
    :mod:`kgspin_interface.models` for the three-tier resolution
    discussion.

    **The ``ref`` semantic — opaque admin resource path.** This contract
    layer enforces non-emptiness only. The illustrative shape
    ``"domain_models/<domain>/<task>/<version>"`` (e.g.
    ``"domain_models/financial/entity-recognition/v0.4.0"``) is **NOT
    enforced here** — format and grammar are admin's concern (parallels
    ``ModelDependency.spec``'s opaque-string posture). Consumers MUST NOT
    parse ``ref`` for routing decisions; they pass it through to admin's
    resolver. This is the **opaque-ref contract**: shape-policing in this
    layer would invert the dependency, since admin's resource grammar
    evolves on a separate cadence.

    **NOT a ``model://`` URI.** That scheme belongs to
    ``ResolvedModelRef.uri`` in :mod:`kgspin_interface.models` — a
    post-resolution provenance record emitted AFTER admin resolves a
    pointer. ``ModelReference.ref`` is the pre-resolution registry path
    that goes IN. Conflating the two is a known footgun.

    **Contrast with ``ModelDependency``** — ``ModelDependency.spec`` is
    a semver range or ``"latest"`` token that admin resolves at runtime
    against the registered version set; the resolution lifecycle differs
    from a fully-pinned ``ModelReference``. ``ModelDependency`` remains
    the right surface for callers who want range resolution; the new
    ``Bundle.entity_recognition_model`` etc. slots are for callers who
    want a fully-resolved trained-pipeline pointer locked into the
    bundle compile.

    **Invoker is a closed ``Literal``.** Today the only accepted invoker
    is ``"phi_adapter"``. Adding a new invoker name is an **additive
    contract change** (minor bump in this repo); removing one is
    breaking. Downstream repos pin to the interface version that
    introduced their invoker.

    **``frozen=True, extra="forbid"`` rationale.** Registry pointers are
    immutable once compiled; shadow-key leakage would silently change
    canonical bundle hashes and break the registry's content-addressing
    invariant.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    ref: str = Field(
        min_length=1,
        description=(
            "Admin resource path for the trained-pipeline model. "
            "Illustrative shape "
            "``\"domain_models/<domain>/<task>/<version>\"`` (e.g. "
            "``\"domain_models/financial/entity-recognition/v0.4.0\"``) "
            "— NOT enforced here; admin owns the grammar. Treat as "
            "opaque from this repo's perspective: pass through to "
            "admin's resolver, do not parse for routing."
        ),
    )
    invoker: Literal["phi_adapter"] = Field(
        description=(
            "Closed-set invoker discriminator. Only ``\"phi_adapter\"`` "
            "is recognized today. Adding a new invoker name is an "
            "additive minor bump in kgspin-interface; this Literal is "
            "the trip-wire that locks the closed set."
        ),
    )


_DEPRECATION_MESSAGE_LINGUISTIC_SCHEMA = (
    "Bundle.linguistic_schema is a deprecated PIPELINE-field mirror; the "
    "canonical home is _ZeroLLMExtractorBase.linguistic_schema "
    "(kgspin_interface.pipelines). Read the value from "
    "self.config.linguistic_schema in extractors. This mirror will be "
    "removed in a future release."
)

# drug_name_blocklist rejection.
_DRUG_NAME_BLOCKLIST_ERROR = (
    "drug_name_blocklist is DEPRECATED — domain leakage anti-pattern. "
    "Fix at the GLiNER classifier layer, not by re-introducing this field."
)


class SurfaceNormalization(BaseModel):
    """Surface-form normalization toggles applied during entity coalescence.

    Mirrors the YAML structure at
    ``entity_constraints.surface_normalization`` in financial-v0.2.1.yaml
    (see ``kgspin-blueprint/references/bundles/domains/financial/``).
    Consumed by ``kgspin_core.execution._variant_entity_coalescence`` at
    the post-coalescence seam in ``kg_orchestrator``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    enabled: bool = False
    ampersand_to_and: bool = False
    strip_suffix_punctuation: bool = False
    collapse_whitespace: bool = False
    unicode_nfkc: bool = False


class EntityConstraints(BaseModel):
    """Domain-author overrides on entity behavior.

    Mirrors the YAML structure at ``entity_constraints`` in the authored
    bundle. The runtime engine's ``entity_constraints``
    is an opaque ``Dict[str, Any]`` because the loader merges author
    overrides with loader-built keys (entity_stoplist, types_hierarchy,
    precision_pass, …) at compile time; this authoring schema captures
    ONLY the three author-declared override keys passed through the
    loader's listed-passthrough in
    ``kgspin-core/src/kgspin_core/cli/pattern_loaders.py:479-487``.

    ``drug_name_blocklist`` is REJECTED with a specific error (see
    ``_DRUG_NAME_BLOCKLIST_ERROR``). The field hard-coded brand-name
    pharmaceuticals at the bundle layer; the proper fix is at the
    GLiNER classifier layer.

    ``financial_company_context_keywords`` is preserved — the field is
    functionally active (consumed by
    ``kgspin-core/src/kgspin_core/execution/_subtype_refinement.py:315``
    in Path-3 Rule C context-promotion). The naming is misleading
    (no "financial_" specificity in the consumer logic).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    main_entity_default_subtype: str = Field(
        default="",
        description=(
            "Default subtype the document's main entity resolves to "
            "when neither its declared main_entity_type is already a "
            "known subtype nor its surface form carries a recognised "
            "suffix. Bundle-declared; empty default means 'no fallback "
            "subtype'. Consumed by kgspin-core "
            "_subtype_refinement.py:147."
        ),
    )
    financial_company_context_keywords: list[str] = Field(
        default_factory=list,
        description=(
            "Override for the core-default tuple of cross-section "
            "context phrases (e.g., 'subsidiaries', 'operates in') "
            "consumed by Path-3 Rule C in "
            "kgspin-core _subtype_refinement.py:315. The 'financial_' "
            "prefix is historical — the field is not domain-specific."
        ),
    )
    surface_normalization: SurfaceNormalization | None = Field(
        default=None,
        description=(
            "Surface-form normalization toggles for variant "
            "coalescence (kgspin-core _variant_entity_coalescence)."
        ),
    )
    # 0.34.0. Companion to the
    # domain_ontology block rather than a section of it: it rides on this
    # pre-existing carriage, and kgspin-core's in-code fallback
    # (``entity_filters._SURFACE_SUFFIX_KEEP``) was removed by the same
    # evacuation. kgspin-blueprint's schema-completion generator splices it
    # into ``entity_constraints`` on every bundle in the finance lineage, and
    # this sub-model's ``extra="forbid"`` rejected those bundles until now.
    surface_suffix_keep_pattern: str = Field(
        default="",
        description=(
            "Regex whose match on an entity's surface form overrides the "
            "structural sieve's SOFT drop (a legal-form suffix is evidence "
            "the span is a real named entity). Bundle-declared: the pattern "
            "encodes one legal tradition's naming conventions and kgspin-core "
            "carries none of its own. Empty ⇒ the KEEP "
            "override does not fire and SOFT drops apply unmodified."
        ),
    )

    @field_validator("surface_suffix_keep_pattern")
    @classmethod
    def _surface_suffix_pattern_is_safe(cls, v: str) -> str:
        """Same validator the ``domain_ontology`` patterns use.

        This field is not a ``domain_ontology`` section, but it is the same
        trust boundary — a bundle-authored, workflow-editable regex the consumer
        runs over document text — so it goes through the same function rather
        than a near-miss copy that drifts.
        """
        validate_bundle_regex(v, "entity_constraints.surface_suffix_keep_pattern")
        return v

    @model_validator(mode="before")
    @classmethod
    def _reject_drug_name_blocklist(cls, data: Any) -> Any:
        """Reject ``drug_name_blocklist`` with a specific error before
        extra="forbid" would emit a generic message."""
        if isinstance(data, dict) and "drug_name_blocklist" in data:
            raise ValueError(_DRUG_NAME_BLOCKLIST_ERROR)
        return data


class RelationshipDirectionMetadata(BaseModel):
    """Per-predicate direction-collapse metadata.

    Consumed by ``kgspin-core/src/kgspin_core/execution/
    cross_chunk_adjacency.py`` (permutation emission) and
    ``cleaning_sieve._apply_direction_collapse`` (the emit-then-collapse
    idiom).

    **Two optional keys.** ``direction: Literal["symmetric", "directional",
    "bidirectional"]`` is a symmetry flag; the financial bundle
    (``financial-v0.2.1.yaml``) instead uses
    ``registrant_role: "subject" | "object"`` — a hub-centric flag,
    not a symmetry flag. Both keys are modeled here as optional so
    the financial bundle validates AND ``direction`` can be populated
    later without contract churn.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    direction: Literal["symmetric", "directional", "bidirectional"] | None = Field(
        default=None,
        description=(
            "Symmetry / directionality classifier for the predicate. "
            "Cross-checked against ``Bundle.symmetric_predicates`` "
            "(if predicate is in symmetric_predicates AND direction "
            "is set, direction must equal 'symmetric')."
        ),
    )
    registrant_role: Literal["subject", "object"] | None = Field(
        default=None,
        description=(
            "Slot the registrant occupies for hub-centric predicates "
            "(subject vs object). Consumed by cross_chunk_adjacency "
            "for permutation emission. Mutually informative with "
            "``direction`` — a predicate is typically either "
            "symmetric (no slot pinning) OR has a registrant_role "
            "(hub-centric)."
        ),
    )

# Redundancy / dead-code warning text. Emitted as
# UserWarning (not error) so legacy bundles continue to validate.
_REDUNDANT_DISABLE_MESSAGE = (
    "Anchor entry declares both `enabled=False` and `confidence=0.0` — "
    "these are redundant signals. Prefer "
    "`enabled=False` alone; `confidence` is author-declared "
    "and not a disable channel."
)
_DEAD_ENTITY_ANCHORS_MESSAGE = (
    "Bundle ships entity-anchor entries (EntitySubtype with non-empty "
    "keywords) but `entity_anchor_head_enabled=False` — those entries "
    "are dead code at runtime. Either set "
    "`entity_anchor_head_enabled=True` or remove the entries."
)
_DEAD_RELATIONSHIP_ANCHORS_MESSAGE = (
    "Bundle ships relationship-anchor entries (RelationshipPattern with "
    "non-empty anchor_keywords) but "
    "`relationship_anchor_head_enabled=False` — those entries are dead "
    "code at runtime. Either set `relationship_anchor_head_enabled=True` "
    "or remove the entries."
)


# ============================================================================
# Credibility-weighting config
# ============================================================================
# Cross-repo contract. kgspin-core consumes this matrix to weight raw
# extractor confidence into a pooled *credibility* score for the
# multi-technique superposition; kgspin-blueprint
# declares the per-domain values. Motivation: raw model confidence was
# being ingested 1:1 as credibility weight
# (``W_signal = Score_raw``), structurally biasing entity resolution
# toward the loudest (most miscalibrated) technique. This config makes
# credibility weighting an explicit, typed, tunable contract.
#
# Design: a SPARSE-OVERRIDE matrix, NOT a dense
# technique×type enumeration. Each technique declares one ``base`` cell
# plus a sparse ``overrides`` map — a bundle author declares only the
# type cells that deviate from the base. Per-domain granularity is
# implicit (a bundle == a domain); there is NO domain axis here.


class CredibilityCell(BaseModel):
    """A single credibility cell — the ``{weight, floor}`` pair applied
    to one technique (optionally narrowed to one entity-/rel-type).

    ``weight`` and ``floor`` are both unit-interval (``ge=0.0, le=1.0``);
    the bound is enforced by this schema layer, not downstream.
    ``extra="forbid"`` makes a stray key (e.g. a
    typo'd ``flooor``) fail the bundle load loudly.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    weight: float = Field(
        ge=0.0,
        le=1.0,
        description=(
            "Credibility weight — the technique's reliability factor "
            "kgspin-core applies when scaling raw extractor confidence "
            "into a pooled credibility score. 1.0 = raw confidence "
            "trusted as-is; <1.0 discounts it (e.g. GLiNER's "
            "out-of-distribution overconfidence on coined tokens). Raw "
            "confidence is NEVER used 1:1 as the pool weight — that 1:1 "
            "ingestion is the defect this contract fixes."
        ),
    )
    floor: float = Field(
        ge=0.0,
        le=1.0,
        description=(
            "Technique-specific credibility floor. kgspin-core's "
            "superposition-restoration replaces the single GLOBAL "
            "`superposition_min_confidence` gate with these "
            "per-technique floors — so a low-raw-score but "
            "high-precision anchor/keyword signal is not silenced by a "
            "gate tuned to GLiNER's score distribution. A signal whose "
            "credibility falls below this floor is dropped from the "
            "superposition pool."
        ),
    )


class TechniqueCredibility(BaseModel):
    """Per-technique credibility — one ``base`` cell plus a sparse
    per-type ``overrides`` map.

    Sparse-override design (it must stay tunable without exploding):
    ``base`` is the fallback used for every
    entity-/rel-type this technique scores; ``overrides`` carries ONLY
    the type cells that deviate. The full technique×type matrix is never
    enumerated.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    base: CredibilityCell = Field(
        description=(
            "Base credibility cell for this technique — the fallback "
            "applied to any entity-/rel-type with no `overrides` entry."
        ),
    )
    overrides: dict[str, CredibilityCell] = Field(
        default_factory=dict,
        description=(
            "Sparse per-type credibility overrides. Keyed by a "
            "bundle-declared entity-type or relationship-type name; the "
            "key set is open because type names are domain-specific and "
            "this layer does not enumerate them. A type absent from "
            "this map uses `base`. "
            "Declare only the cells that deviate — do NOT enumerate "
            "every type."
        ),
    )


# --- Credibility default fallback — UNCALIBRATED PRIORS ---------------------
# The default fallback is
# modeled EXPLICITLY in the schema, and its values are tied to
# calibration evidence — NOT an arbitrary 0.5 / 1.0.
#
# kgspin-core's empirical Credibility Calibration Curve does NOT exist
# yet. These
# values are therefore UNCALIBRATED PRIORS. The original three
# (gliner / semantic_anchor / keyword) are derived from QUALITATIVE
# evidence that raw model confidence is a poor credibility weight; the
# three discovery-pipeline techniques (spacy / harvester / gst) are
# derived from a type-certainty taxonomy of the techniques:
#
#   - gliner    — model-NER, detection + type-prior. "Confidently
#     wrong" / miscalibrated-overconfident on out-of-distribution
#     tokens (0.92 on a coined proper noun it has never seen) → weight
#     DISCOUNTS raw confidence (0.70 < 1.0); floor stays at the legacy gate
#     (0.30) since GLiNER emits high raw scores anyway.
#   - spacy     — model-NER, detection + type-prior. The SAME signal
#     class as gliner and a CORRELATED signal source — GLiNER and spaCy
#     share training priors (do not treat them as independent votes). Given the same
#     uncalibrated prior as gliner (0.70 / 0.30): a coarse-label
#     general model, neither more trusted nor more precise than GLiNER.
#   - harvester — the Greedy Harvester, a PURE-detection technique: it
#     produces spans only, NO type evidence.
#     Its value is RECALL, not typing — so its credibility weight is a
#     floor-level type prior only (0.10), and its floor is 0.0 so a
#     detected span is never gated out of the pool (the
#     "Low-Recall Erasure" risk — resolution decides TYPE, it never
#     deletes a detected span).
#   - gst       — Global Symbol Table dep-parse definitions, a
#     TYPE-CERTAIN technique: the type is correct by construction
#     within the technique's firing scope →
#     the highest weight (0.95); a low floor (0.15) so its narrow but
#     certain signal is not gated.
#   - semantic_anchor + keyword "legitimately fire low-raw-score
#     (0.15-0.20) but high-precision" → high weight, and a LOW floor so
#     the per-technique gate does not silence them (the exact failure
#     mode the global min_confidence caused). keyword (exact lexical
#     match) is the most precise of the two.
#
# kgspin-blueprint declares the curve-derived authoritative values in
# the domain bundles once core's calibration curve lands; until then
# these are the documented placeholders. Re-derive the magnitudes from
# the calibration curve before the contract is locked.
_GLINER_DEFAULT_CELL = CredibilityCell(weight=0.70, floor=0.30)
_SPACY_DEFAULT_CELL = CredibilityCell(weight=0.70, floor=0.30)
_HARVESTER_DEFAULT_CELL = CredibilityCell(weight=0.10, floor=0.00)
_GST_DEFAULT_CELL = CredibilityCell(weight=0.95, floor=0.15)
_SEMANTIC_ANCHOR_DEFAULT_CELL = CredibilityCell(weight=0.85, floor=0.15)
_KEYWORD_DEFAULT_CELL = CredibilityCell(weight=0.90, floor=0.15)


class CredibilityWeights(BaseModel):
    """The credibility-weighting matrix — the closed set of
    per-implementation extraction techniques, each a
    :class:`TechniqueCredibility`.

    **Single source of truth.** The six ``TechniqueCredibility`` fields below are the
    ONE declaration of the closed technique set. Every consumer
    enumeration — the module-level :data:`CREDIBILITY_TECHNIQUES` tuple,
    kgspin-core's shared resolution-stage technique list — is DERIVED
    from ``CredibilityWeights.model_fields``; none is hand-maintained
    alongside this class. Adding a technique (e.g. a
    custom-trained model) is a one-line field addition here — the
    derived enumeration updates with it, so there is no multi-site edit
    and no drift surface.

    **Closed set, fail-fast.**
    ``extra="forbid"`` makes an unknown technique name — a typo'd
    ``gliner_v2``, an unregistered ``custom_ner`` — fail the bundle load
    loudly. The set is never an open string keyspace: a typed field per
    technique is the registration mechanism, and open strings would
    invite casing-typo cardinality pollution that breaks experiment
    tracking.

    **Uniform numeric constraints.** Every field is the
    SAME :class:`TechniqueCredibility` type, whose cells are
    :class:`CredibilityCell` — so the ``ge=0.0, le=1.0`` bound on
    ``weight``/``floor`` applies identically to all six techniques. No
    cell can drift to a wider bound; an unbounded weight would silently
    corrupt downstream aggregate credibility scores.

    Each technique field carries a per-technique default
    (``Field(default_factory=...)``) so a bundle may declare a subset of
    techniques and the rest fall back to the calibration prior — the
    same sparseness principle as :class:`TechniqueCredibility`'s
    ``overrides``. A bundle that omits ``credibility_weights`` entirely
    gets all six defaults; a bundle declaring only the original three
    techniques still loads (back-compat — the 3→6 extension is additive).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    gliner: TechniqueCredibility = Field(
        default_factory=lambda: TechniqueCredibility(base=_GLINER_DEFAULT_CELL),
        description=(
            "Credibility for the GLiNER extraction technique (model-NER, "
            "detection + type-prior). Default discounts raw confidence "
            "(weight 0.70) — GLiNER is miscalibrated-overconfident on "
            "OOD tokens."
        ),
    )
    spacy: TechniqueCredibility = Field(
        default_factory=lambda: TechniqueCredibility(base=_SPACY_DEFAULT_CELL),
        description=(
            "Credibility for the spaCy NER extraction technique "
            "(model-NER, detection + type-prior). Default mirrors GLiNER "
            "(weight 0.70, floor 0.30) — the same signal class and a "
            "correlated source."
        ),
    )
    harvester: TechniqueCredibility = Field(
        default_factory=lambda: TechniqueCredibility(base=_HARVESTER_DEFAULT_CELL),
        description=(
            "Credibility for the Greedy Harvester extraction technique "
            "(PURE-detection — spans only, no type evidence). Default "
            "weight 0.10 is a floor-level type prior only; floor 0.0 so "
            "a detected span is never gated out (the Low-Recall "
            "Erasure risk)."
        ),
    )
    gst: TechniqueCredibility = Field(
        default_factory=lambda: TechniqueCredibility(base=_GST_DEFAULT_CELL),
        description=(
            "Credibility for the GST (Global Symbol Table dep-parse "
            "definitions) extraction technique (TYPE-CERTAIN — type "
            "correct by construction within firing scope). Default: the "
            "highest weight (0.95), low floor (0.15)."
        ),
    )
    semantic_anchor: TechniqueCredibility = Field(
        default_factory=lambda: TechniqueCredibility(
            base=_SEMANTIC_ANCHOR_DEFAULT_CELL
        ),
        description=(
            "Credibility for the semantic-anchor extraction technique. "
            "Default: high weight (0.85), low floor (0.15) — fires "
            "low-raw-score but high-precision."
        ),
    )
    keyword: TechniqueCredibility = Field(
        default_factory=lambda: TechniqueCredibility(base=_KEYWORD_DEFAULT_CELL),
        description=(
            "Credibility for the keyword (exact lexical match) "
            "extraction technique. Default: weight 0.90, low floor "
            "(0.15) — the most precise of the low-raw-score signals."
        ),
    )


# The closed technique set — DERIVED from ``CredibilityWeights.model_fields``
# (single source of truth). kgspin-core's shared credibility-weighted resolution stage
# imports this tuple instead of hand-maintaining its own technique list;
# kgspin-blueprint declares per-domain weights against these keys.
# Declaration order matches the field order above:
# {gliner, spacy, harvester, gst, semantic_anchor, keyword}.
CREDIBILITY_TECHNIQUES: tuple[str, ...] = tuple(CredibilityWeights.model_fields)


# ============================================================================
# Documented default constants (0.19.0).
#
# Four of these are GONE with the nineteen fields they documented
# (0.42.0). A constant whose only reader was a
# deleted field is not a constant, it is a number in a file.
#
# No magic numbers: every non-trivial mirrored
# default maps to an explicit documented constant. The boolean lever fields
# omitted here all default ``False`` = "byte-for-byte legacy behavior" (their
# kgspin-core declarations say so verbatim); the container fields default
# empty = "feature not configured". Those are stated semantics, not magic
# numbers, so they carry no constant.
# ============================================================================

# Keyword-free possessive / typed-dependency relation arm.
# Default OFF (byte-identical legacy): a bundle activates it by serializing
# ``true`` AND declaring at least one relation ``dep_anchor``.
REL_DEP_ANCHOR_ARM_ENABLED_DEFAULT: bool = False

# Span-shape post-filter token
# floor. Ships conservative (12, NOT the literature's 6-10 — that range
# drops long legal names).
SPAN_SHAPE_FILTER_MIN_TOKENS_DEFAULT: int = 12

# Component reference grammar for typing_sources entries:
# '<component_id>@<version>' (e.g. 'morph-frozen-typer@0.1.0'). Mirrors
# ``typing_components._COMPONENT_REF_RE`` (kgspin-core SSOT).
TYPING_SOURCE_COMPONENT_REF_PATTERN: str = (
    r"^[a-z0-9][a-z0-9_-]*@[A-Za-z0-9][A-Za-z0-9._-]*$"
)


class TypingSource(BaseModel):
    """One per-type typing-source entry.

    An ordered fallback entry inside :attr:`Bundle.typing_sources` — which
    pinned component serves a type, in which mode, above which score.
    Which source serves which type + mode + order are STRUCTURAL;
    ``min_score`` is TUNABLE (pre-registered experiments only). Mirrors the
    normalized shape produced by kgspin-core
    ``execution.typing_components.normalize_typing_sources``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    source: str = Field(
        pattern=TYPING_SOURCE_COMPONENT_REF_PATTERN,
        description=(
            "Pinned component reference '<component_id>@<version>' "
            "(e.g. 'morph-frozen-typer@0.1.0'), resolved against the "
            "in-process typing-component registry at the read site."
        ),
    )
    mode: Literal["vote", "additive", "override"] = Field(
        description=(
            "Resolution mode: 'vote' joins the substrate vote pool; "
            "'additive' fills UNKNOWN gaps only; 'override' makes the "
            "source the authority for the type (its veto binds)."
        ),
    )
    min_score: float = Field(
        default=0.0,
        ge=0.0,
        le=1.0,
        description=(
            "Score floor below which this source's verdicts are ignored. "
            "The one TUNABLE knob in the entry (pre-registered "
            "experiments only)."
        ),
    )


class Bundle(BaseModel):
    """The canonical domain bundle schema.

    This is the cross-repo contract. Both the mechanical engine and the
    trainer deserialize bundles using this type. The YAML files in
    plugin repos are the source; this model is the canonical in-memory
    representation.

    This surface also carries the ~50 BUNDLE-classified
    runtime tunables. Defaults
    mirror the engine's then-current runtime tunables dataclass verbatim
    so that "no YAML override → same runtime behavior" holds across the
    two type surfaces.

    All sub-models use ``extra="forbid"`` to prevent shadow-schema leakage
    — arbitrary extra fields would change canonical hashes without being
    validated. Bundle itself uses
    ``extra="forbid"`` for the same reason: kgspin-core's
    Pydantic validator hook slices the loaded dict to the honored-field
    set before passing it through ``Bundle(**slice)``, so unknown keys
    never reach this constructor under the normal load path.
    """
    model_config = ConfigDict(frozen=True, extra="forbid")

    # -- Authoring schema (existing — preserved verbatim) ---------------------
    domain: str
    version: str
    name: str = ""
    description: str = ""

    # Entity type hierarchy
    types: tuple[EntityType, ...] = ()

    # Relationship patterns
    relationship_patterns: tuple[RelationshipPattern, ...] = ()

    # Coreference resolution
    self_reference_tokens: tuple[str, ...] = ()

    # Entity extraction config
    entity_confidence_floor: float = Field(default=0.5, ge=0.0, le=1.0)
    min_entity_length: int = Field(default=3, ge=1, le=20)
    table_to_sentences: bool = True

    # Master data
    master_data: MasterDataConfig | None = None

    # Document preprocessing
    preprocessors: tuple[Preprocessor, ...] = ()

    # Post-extraction precision sieve
    connectivity_sieve: ConnectivitySieveConfig | None = None

    # Stoplists
    entity_stoplist: tuple[str, ...] = ()

    # --- Domain-model dependencies (0.9.0) ---------------------------------
    # Optional bundle-side declaration of which domain models this domain
    # expects core to invoke. Default empty so existing bundles are
    # unchanged. The three-tier resolution stitches pipeline feature
    # flags (PipelineFeatures), bundle dependencies (here), and
    # installation pins (InstallationConfig.model_pins) — see
    # :mod:`kgspin_interface.models` for the full design.
    model_dependencies: tuple[ModelDependency, ...] = ()

    # --- Trained-pipeline domain-model references (0.10.0) -----------------
    #
    # Three optional, fully-resolved ``ModelReference`` slots — one per
    # trained-pipeline purpose. Naming describes WHAT the model does, NOT
    # its architecture: ``quality_assessment_model`` (NOT
    # ``quality_head_model``) drops the BIO-architectural "head" term.
    #
    # All three default to ``None``. Bundles authored before these fields
    # existed validate unchanged — back-compat invariant.
    #
    # ``relationship_extraction_model`` and ``quality_assessment_model``
    # are PLACEHOLDERS — no model exists today. Reserved
    # here so when those models land, they slot into an existing
    # contract rather than expanding the surface incrementally
    # (parallels the "stub output type" convention in
    # :mod:`kgspin_interface.models`).
    #
    # **Realization criterion:** a placeholder field moves from
    # "reserved" to "in use" when (a) a downstream repo compiles a
    # populated ``ModelReference`` for that slot in any domain version,
    # AND (b) a corresponding consumer ships in kgspin-core (e.g. a
    # ``relation_extraction_trained`` pipeline name).
    #
    # The pipeline name (e.g. ``fan_out_trained``) determines whether
    # a given pipeline run consults these fields — the field's
    # presence is necessary but not sufficient.
    entity_recognition_model: ModelReference | None = Field(
        default=None,
        description=(
            "Optional fully-resolved trained-pipeline entity-recognition "
            "model for this domain version. None means the bundle does "
            "not pin a trained ER model; pipelines fall back to their "
            "default behavior (e.g. zero-shot extraction)."
        ),
    )
    relationship_extraction_model: ModelReference | None = Field(
        default=None,
        description=(
            "Placeholder slot for a future trained relationship-extraction "
            "model. No consumer yet; populating these placeholder "
            "fields today has no runtime effect."
        ),
    )
    quality_assessment_model: ModelReference | None = Field(
        default=None,
        description=(
            "Placeholder slot for a future trained quality-assessment "
            "model. No consumer yet; populating these placeholder "
            "fields today has no runtime effect."
        ),
    )

    # ========================================================================
    # DOMAIN-classified runtime tunables, grouped by cluster so the
    # validator-hook honored set in kgspin-core can be reconciled by
    # cluster against this enumeration. Field defaults mirror the engine's
    # then-current runtime tunables dataclass verbatim.
    # ========================================================================

    # --- Cluster: Anchor heads -----------------------------------------------
    # Pipeline-level master switches for the entity-anchor and
    # relationship-anchor heads. Default `False`
    # (pipeline-level toggles use ``*_enabled: bool = False``).
    # When `False`, the head is skipped entirely regardless of per-entry
    # `enabled` flags on EntitySubtype / AnchorKeywords. Naming mirrors
    # the existing pipeline toggle convention
    # (``discovery_head_enabled``, ``glirel_head_enabled``, etc.) and
    # the anchor-head names in
    # ``kgspin-core@main:src/kgspin_core/execution/kg_orchestrator.py``'s
    # ENABLED/DISABLED log.
    entity_anchor_head_enabled: bool = False
    relationship_anchor_head_enabled: bool = False

    # --- Cluster: NLI rescore ------------------------------------------------
    nli_rescore_enabled: bool = False
    nli_rescore_threshold: float = Field(default=0.45, ge=0.0, le=1.0)
    nli_entailment_min: float = Field(default=0.50, ge=0.0, le=1.0)

    # --- Cluster: GLiREL head ------------------------------------------------
    glirel_head_enabled: bool = False
    glirel_threshold: float = Field(default=0.3, ge=0.0, le=1.0)
    glirel_top_k: int = Field(default=1, ge=1, le=20)

    # --- Cluster: Inference-first --------------------------------------------
    harvester_injection_enabled: bool = False
    late_binding_enabled: bool = False

    # --- Cluster: Pairwise head ----------------------------------------------
    pairwise_head_enabled: bool = False
    pairwise_threshold: float = Field(default=0.3, ge=0.0, le=1.0)
    pairwise_top_k: int = Field(default=1, ge=1, le=20)
    pairwise_jaccard_threshold: float = Field(default=0.5, ge=0.0, le=1.0)

    # --- Cluster: Hybrid search / Resolution ---------------------------------
    # rrf_k intentionally absent: promoted to module constant
    # ``kgspin_core.constants.RRF_K`` (a CONSTANT, not
    # editable by a workflow). Legacy YAML keys are stripped by the dataclass loader
    # back-compat shim with an info-level log.
    hybrid_search_enabled: bool = False
    hybrid_search_mode: Literal["hybrid", "lexical_only", "semantic_only"] = "hybrid"
    semantic_threshold: float = Field(default=0.3, ge=0.0, le=1.0)

    # --- Cluster: Discovery / Recall -----------------------------------------
    recall_superset: bool = False
    mid_sentence_promotion: bool = True
    peer_promotion_enabled: bool = True
    discovery_head_enabled: bool = False
    discovery_verb_threshold: float = Field(default=0.55, ge=0.0, le=1.0)
    discovery_nli_enabled: bool = False
    discovery_nli_types: tuple[str, ...] = ()
    discovery_entropy_min_confidence: float = Field(default=0.65, ge=0.0, le=1.0)
    fingerprint_singleton_min_confidence: float = Field(default=0.50, ge=0.0, le=1.0)
    discovery_nli_hypothesis_templates: dict[str, str] = Field(default_factory=dict)
    discovery_rapid_confidence_floor: float = Field(default=1.0, ge=0.0, le=1.0)

    # --- Cluster: Lexical / Heuristic ----------------------------------------
    heuristic_scorer_enabled: bool = True
    heuristic_distance_weights: tuple[float, ...] = Field(
        default=(1.0, 0.7, 0.4),
        description=(
            "Per-entry ge=0.0, le=1.0 enforced via field_validator — see "
            "_validate_unit_interval_weights below."
        ),
    )
    heuristic_scoring_weights: dict[str, float] = Field(
        default_factory=lambda: {
            "baseline": 0.5,
            "verb_pivot": 0.25,
            "jaccard": 0.25,
        },
    )

    # --- Cluster: Tuning knobs -----------------------------------------------
    # Bucket-2 canonical thresholds — the bundle copy is canonical; the
    # seam copy on _ZeroLLMExtractorBase is retired. Defaults match the
    # engine dataclass (0.70, 0.85), not
    # the retired seam (0.5, 0.7).
    confidence_threshold: float = Field(default=0.70, ge=0.0, le=1.0)
    q_head_threshold: float = Field(default=0.85, ge=0.0, le=1.0)
    quantum_unification: dict[str, Any] = Field(default_factory=dict)
    greedy_slug_mode: bool = False
    zero_determiner_sieve: bool = True

    # --- Cluster: Fan-out optionals ------------------------------------------
    # All Optional[...] because the compile
    # path emits ``None`` when the YAML key is absent — preserves the
    # "missing knob → strategy default" semantic.
    fan_out_top_k: int | None = Field(default=None, ge=1, le=20)
    fan_out_confidence_floor: float | None = Field(default=None, ge=0.0, le=1.0)
    fan_out_promotion_top_k: int | None = Field(default=None, ge=1, le=20)
    fan_out_promotion_min_prior: float | None = Field(default=None, ge=0.0, le=1.0)
    fan_out_type_compat_dominant_ratio: float | None = Field(default=None, ge=0.0)
    fan_out_max_candidates_per_role: int | None = Field(default=None, ge=1, le=20)
    # Orchestrator batch size for per-anchor windows.
    # Unlike the Optional[int] tunables above, this is a concrete int with
    # a default of 16 (mid-point of an 8–32 expected throughput
    # range).
    fan_out_anchor_batch_size: int = Field(default=16, ge=1, le=128)
    fan_out_entity_mode: Literal[
        "greedy",
        "gliner",
        "spacy",
        "greedy+gliner",
        "greedy+spacy",
        "gliner+spacy",
    ] = "greedy"

    # --- Cluster: Type-prior weights -----------------------------------------
    gliner_type_prior_weight: float = Field(default=0.7, ge=0.0, le=1.0)
    spacy_type_prior_weight: float = Field(default=0.6, ge=0.0, le=1.0)
    keyword_type_prior_weight: float = Field(default=0.4, ge=0.0, le=1.0)

    # --- Cluster: Other tunables ---------------------------------------------
    entity_index_enabled: bool = False
    entity_index_lists: dict[str, str] | None = None
    entity_index_threshold: float = Field(default=0.85, ge=0.0, le=1.0)
    sieve_registry: tuple[dict[str, Any], ...] = ()
    orchestration_model_mapping: dict[str, str] = Field(default_factory=dict)

    # --- Cluster: Linguistic schema mirror (deprecated) ----------------------
    # PIPELINE-field; the canonical home is
    # ``_ZeroLLMExtractorBase.linguistic_schema`` (pipelines.py). Mirrored
    # on Bundle as a deprecated read-only field for round-trip fidelity
    # with on-disk SCHEMA_V2 bundles. A future release
    # removes this mirror. The DeprecationWarning is emitted by the
    # ``_warn_on_deprecated_linguistic_schema`` model_validator below — once
    # per Bundle constructed with a non-default value. Intentionally NOT
    # using Pydantic's ``Field(deprecated=...)`` here: that mechanism warns
    # on every attribute access (including ``model_dump()``), which would
    # produce a warning storm in tests and round-trip code paths. The
    # validator lifts emission out of attribute lookup into post-init
    # validation, so this field uses a plain ``Field(default=...)``.
    linguistic_schema: str = Field(
        default="",
        description=(
            "DEPRECATED PIPELINE-field mirror. Canonical home is "
            "_ZeroLLMExtractorBase.linguistic_schema (kgspin_interface.pipelines). "
            "Will be removed in a future release."
        ),
    )

    # --- Extraction exclusion rules -----------------------------------------
    # Domain-side rule list consumed by a downstream reviewer.
    # Promoted to a first-class Bundle field — closes a contract divergence
    # surfaced by a schema-contract test (the wrapper's
    # ``propagate_extraction_exclusion_rules`` pass had been writing this
    # field to bundle.json, but the kgspin-interface
    # Pydantic contract did not recognize it — Bundle's ``extra="forbid"``
    # meant kgspin-core's load-time slicer stripped it before validation).
    #
    # **Shape:** list of ``{name, description, ...}`` dicts. Intentionally
    # untyped here: rule grammar is the consumer's concern, evolves on a
    # separate cadence, and the kgspin-core runtime dataclass
    # already carries the field as ``List[Dict[str, Any]]``. Mirrors the
    # ``quantum_unification: dict[str, Any]`` precedent for opaque pass-
    # through fields.
    #
    # **Additive change** — empty default preserves "no YAML override →
    # same runtime behavior" invariant. Pre-existing bundles authored
    # without the field validate unchanged.
    extraction_exclusion_rules: tuple[dict[str, Any], ...] = ()

    # --- Type-vote weights ---------------------------------------------------
    # Per-entity-type vote weights consumed by kgspin-core's type-consolidation
    # logic. Maps a bundle-declared entity-type name to a float weight. Higher
    # weights bias the type-vote winner toward that type when multiple types
    # accumulate votes for the same canonical entity.
    #
    # **Domain-coupled, NOT language-universal.** This field lives in each
    # domain bundle's YAML — every bundle carries weights shaped for its own
    # type hierarchy. The pattern is bundle-local; type-vote
    # weights MUST NOT be promoted to ``en-linguistic-v1.yaml`` (the inverse
    # anti-pattern).
    #
    # **Open dict — pattern not enumeration.** The schema accepts ANY
    # domain-author-declared type names. kgspin-interface does NOT hardcode
    # any bundle's type names. Domain authors add (and a fitting workflow edits)
    # type names that exist in their bundle's ``types`` hierarchy; unknown
    # type names are tolerated by kgspin-core's consumer (they simply have
    # no effect on entities of types not in the dict).
    #
    # **Empty default — fallback to core's built-in weights.** When this
    # field is empty, kgspin-core's type-consolidation falls back to its
    # built-in weight defaults. Preserves the
    # "no YAML override → same runtime behavior" invariant for bundles
    # authored without the field.
    #
    # **Background.** A leaf type was found out-weighting its
    # parent type for self-reference-painted slugs of the document's main
    # entity, skewing consolidation. Moving the weights to bundle config lets
    # each domain fit them and lets a fitting workflow edit them through the
    # sensitivity rubric.
    type_vote_weights: dict[str, float] = Field(
        default_factory=dict,
        description=(
            "Per-entity-type vote weights for the type-consolidation logic. "
            "Maps a bundle-declared entity-type name to a float weight. "
            "Higher weights bias the type-vote winner toward that type when "
            "multiple types accumulate votes for the same canonical entity. "
            "Domain-coupled (per-domain "
            "bundle), NOT language-universal (don't move to "
            "en-linguistic-v1.yaml). Defaults to empty dict, in "
            "which case kgspin-core's type-consolidation falls back to its "
            "built-in weight defaults."
        ),
    )

    # --- Provenance metadata -----------------------------------------------
    # Round-trip support for compiled bundle.json files that stamp a
    # ``_compiled_at`` ISO timestamp; the dataclass already round-trips
    # this, Bundle now does too so a parsed bundle.json fully type-validates.
    compiled_at: str | None = None
    # The typed slot for the
    # identity triple {code_sha, bundle_version, pipeline_version}
    # on the compiled bundle itself. Without it, compiled
    # bundles carried only `version` + `compiled_at` — no source hash,
    # no compiler SHA; a `provenance_id` declared in source YAML was
    # silently dropped. Optional during adoption: blueprint
    # stamps it at compile time; consumers gate
    # comparisons on it. Not mirrored on kgspin-core's runtime dataclass
    # yet.
    provenance_triple: ProvenanceTriple | None = Field(
        default=None,
        description=(
            "Fleet identity triple stamped by the compiler. code_sha = "
            "emitting repo git SHA / dist-<version>; bundle_version = "
            "content hash or registered version; pipeline_version = "
            "pipeline-config version. None = not yet stamped "
            "(pre-adoption artifact). Consumers MUST refuse "
            "comparisons across mismatched triples (fail-loud) unless "
            "explicitly overridden with a logged flag."
        ),
    )

    # ========================================================================
    # 15 schema-debt fields promoted
    # from "loader-only passthrough" to typed Bundle authoring fields.
    #
    # Defaults match the engine's then-current runtime tunables dataclass
    # verbatim so that "no YAML override → same runtime behavior" holds
    # across the two type surfaces (100% default-value parity with
    # kgspin-core).
    #
    # All mutable defaults use ``Field(default_factory=...)`` — bare
    # ``[]``/``{}`` defaults share references across instances
    # in Pydantic v2 when the field is mutated, causing silent cross-bundle
    # leakage when the editor agent mutates a bundle.
    # ========================================================================

    # --- Singleton / cross-chunk confidence floors -------------------------
    # Engine-dataclass defaults: both = 0.65.
    anchor_singleton_min_confidence: float = Field(
        default=0.65,
        ge=0.0,
        le=1.0,
        description=(
            "Min confidence for a single-anchor entity to survive the "
            "singleton sieve. Default 0.65 matches the engine dataclass."
        ),
    )
    cross_chunk_singleton_min_confidence: float = Field(
        default=0.65,
        ge=0.0,
        le=1.0,
        description=(
            "Min confidence for cross-chunk singleton survival. "
            "Default 0.65 matches the engine dataclass."
        ),
    )

    # --- Cross-chunk adjacency knobs ---------------------------------------
    # cross_chunk_adjacency_enabled defaults FALSE in the engine dataclass.
    cross_chunk_adjacency_enabled: bool = Field(
        default=False,
        description=(
            "Master switch for cross-chunk relationship adjacency. "
            "Default False matches the engine dataclass."
        ),
    )
    cross_chunk_adjacency_window: int = Field(
        default=2,
        ge=1,
        le=20,
        description=(
            "Adjacency window N (chunks ahead/behind) — validation "
            "showed N=2 optimal. Default 2 matches the engine dataclass. "
            "Upper bound (le=20) is an authoring-layer tightening of the "
            "runtime dataclass (unbounded) — N>20 produces runaway "
            "permutation emission."
        ),
    )
    cross_chunk_adjacency_pipelines: list[str] = Field(
        default_factory=list,
        description=(
            "Pipelines opted-in to cross-chunk adjacency. Empty list = "
            "no pipeline runs cross-chunk adjacency (even if "
            "cross_chunk_adjacency_enabled is True)."
        ),
    )
    cross_chunk_subject_blocklist: list[str] = Field(
        default_factory=list,
        description=(
            "Subjects excluded from cross-chunk adjacency emission "
            "(typically very-frequent coreference referents that would "
            "flood the cross-chunk index)."
        ),
    )

    # --- Direction-collapse + symmetry metadata ----------------------------
    # The engine dataclass stores symmetric_predicates as a set (loader does
    # `set(data.get("symmetric_predicates", []))`); the YAML and the
    # authoring schema use list. Parity check normalizes both to sorted
    # sequences for comparison.
    strict_source_target_match: bool = Field(
        default=False,
        description=(
            "Strictly match source/target entity types declared on a "
            "RelationshipPattern. Default False matches the engine dataclass."
        ),
    )
    symmetric_predicates: list[str] = Field(
        default_factory=list,
        description=(
            "Predicates whose orientation is semantically symmetric "
            "(e.g., 'competes_with'). Cross-checked against "
            "relationship_direction_metadata via a model-level validator."
        ),
    )
    relationship_direction_metadata: dict[str, RelationshipDirectionMetadata] = Field(
        default_factory=dict,
        description=(
            "Per-predicate direction-collapse metadata. Consumed by "
            "cross_chunk_adjacency permutation emission."
        ),
    )

    # --- Entity constraints (typed authoring surface) ----------------------
    entity_constraints: EntityConstraints = Field(
        default_factory=EntityConstraints,
        description=(
            "Domain-author overrides on entity behavior. Typed "
            "sub-model with extra='forbid'; drug_name_blocklist is "
            "rejected with a specific error."
        ),
    )

    # --- Extraction-start signal + linguistic-common reference -------------
    # extraction_start_signal: dataclass default is "" (NOT None).
    # kgspin-core's loader substitutes its own
    # genre-specific fallback marker only when the YAML key is absent — the
    # dataclass field default itself is "".
    extraction_start_signal: str = Field(
        default="",
        description=(
            "Bundle-declared section marker that signals 'extract from "
            "here forward' — the literal heading text at which the "
            "document body begins for this corpus genre. Default '' "
            "matches the engine dataclass; kgspin-core's "
            "loader substitutes its own fallback marker when the YAML "
            "key is absent."
        ),
    )
    # cross_hub_linking_prompt: MODELLED IN v5, having previously been
    # authored-but-unmodelled. It appeared in nine bundle
    # YAMLs while no interface model mentioned it and kgspin-core had no
    # compile reader, so the contract could not see a field the fleet was
    # actively authoring.
    #
    # Renaming it in nine YAMLs without modelling it here would have relocated
    # the invisibility rather than removed it: v5 would ship with a field nine
    # bundles author and the schema still cannot describe. Core reads it at
    # ``disjointness_gate.CROSS_HUB_LINKING_PROMPT_KEY`` (free text, scanned by
    # the examples-disjointness gate like the orchestration prompts).
    cross_hub_linking_prompt: str = Field(
        default="",
        description=(
            "Free-text prompt used when linking entities across hubs. "
            "Renamed from 'intel_linking_prompt' by the v5 naming wave "
            "('intel' named one deployment's vocabulary, not the "
            "mechanism). Scanned by the examples-disjointness gate "
            "alongside orchestration.prompts, so it is subject to the "
            "same eval-set leakage rules. Empty => no prompt declared."
        ),
    )
    # linguistic_common: the dataclass type hint says Dict[str, Any] but
    # the actual financial YAML uses a STRING reference to a linguistic-
    # common file (e.g., 'en-linguistic-v1'). The dataclass loader sets
    # the dict-typed field to a string at runtime; Python doesn't enforce
    # dataclass type hints, so this works at runtime but is a type-hint
    # bug in kgspin-core. The authoring schema accepts both shapes via
    # union; default '' is a string-typed empty marker.
    linguistic_common: str | dict[str, Any] = Field(
        default="",
        description=(
            "Reference to a linguistic-common file (string) OR an "
            "inline linguistic-common dict. Type-hint divergence with "
            "the engine dataclass (Dict[str, Any]) — actual YAML uses "
            "string; flagged for kgspin-core cleanup."
        ),
    )

    # --- Antonym pairs + class anchors -------------------------------------
    antonym_pairs: list[list[str]] = Field(
        default_factory=list,
        description=(
            "Antonym predicate pairs consumed by "
            "CleaningSieve._apply_antonym_pruner. Pair order is "
            "load-bearing — the predicate listed FIRST wins ties."
        ),
    )
    class_anchors: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Class-level anchor configuration (opaque pass-through; "
            "shape varies per pipeline)."
        ),
    )

    # --- Bundle schema version (string-typed, not float) -------------------
    # REQUIRED-EXPLICIT as of schema v4.
    # There is NO DEFAULT, deliberately: the previous default of "3.1"
    # is precisely why "3.1" ended up with no archived schema artifact at
    # all. Every bundle in this fleet's financial and clinical lineages
    # declares "3.1" — not one of them chose it; they inherited it from this
    # line. A defaulted contract version is a version nobody chose, and a
    # version nobody chose is a version nobody can be asked about.
    #
    # The value must also NAME AN ARCHIVED SCHEMA FILE. That half cannot be
    # enforced here — this package is the contract, not the archive, and
    # hard-coding a consumer's directory into it would make the contract
    # repo carry one consumer's layout. It is enforced by
    # `kgspin_interface.schema.assert_schema_version_archived`, which takes
    # the archive directory as an argument; kgspin-blueprint passes its own
    # `references/schemas/` at the compile pre-gate.
    bundle_schema_version: str = Field(
        ...,
        description=(
            "Bundle authoring schema version. REQUIRED — no default. "
            "Must name an archived schema artifact "
            "(references/schemas/v<value>.yaml in kgspin-blueprint). "
            "STRING-typed (not float) per cross-repo audit — kgspin-core "
            "consumers parse it as str (see kgspin-core "
            "compile/post_process.py:188, "
            "execution/_bundle_pydantic_validator.py:148, "
            "provenance/version_hashes.py:111). The CURRENT contract "
            "version is SCHEMA_V2 in kgspin_interface.version."
        ),
    )

    # ========================================================================
    # Credibility weighting + superposition thresholds.
    #
    # Cross-repo contract: kgspin-core consumes these for the
    # multi-technique superposition, kgspin-blueprint
    # declares the per-domain values. Motivation: the superposition was
    # configured but never actually executing;
    # raw GLiNER confidence pre-empted anchors/keywords. These fields
    # are the typed contract that lets core restore the convergence.
    # ========================================================================

    # --- Credibility-weighting matrix --------------------------------------
    # Sparse-override matrix — see CredibilityWeights / TechniqueCredibility /
    # CredibilityCell above. A bundle that omits this field gets the
    # explicit calibration-prior default fallback:
    # the default is NOT None — it is a fully-modeled CredibilityWeights so
    # the contract is concrete for the kgspin-core + kgspin-blueprint teams.
    credibility_weights: CredibilityWeights = Field(
        default_factory=CredibilityWeights,
        description=(
            "Per-technique × per-type credibility-weighting matrix for "
            "the multi-technique superposition. "
            "Sparse-override shape — per-technique base cell plus sparse "
            "per-type overrides. Omitted → the explicit calibration-"
            "prior default fallback. Malformed config (unknown "
            "technique, non-numeric or out-of-[0,1] weight/floor) fails "
            "the bundle load."
        ),
    )

    # --- Superposition thresholds (ghost fields → first-class) ---------------
    # These three were declared-but-ghost — referenced by kgspin-core's
    # superposition collapser via getattr(bundle, ...) but never real
    # schema. They are now first-class
    # typed contract fields. Defaults mirror kgspin-core's CURRENT
    # hardcoded values so the initial cross-repo deployment is
    # zero-regression.
    superposition_entropy_threshold: float = Field(
        default=1.5,
        ge=0.0,
        description=(
            "Shannon-entropy ceiling (in BITS — kgspin-core's "
            "compute_shannon_entropy uses log2) above which a "
            "superposition pool is too ambiguous to collapse. NOT a "
            "probability / confidence: it is an entropy, so it is "
            "bounded ge=0.0 ONLY and is deliberately NOT le=1.0 — the "
            "default 1.5 itself exceeds 1.0; the theoretical max is "
            "log2(superposition_pool_cap). Default 1.5 mirrors the "
            "current hardcoded kgspin-core value "
            "(superposition_collapse.py, superposition_scan.py) — "
            "zero-regression initial deployment."
        ),
    )
    superposition_pool_cap: int = Field(
        default=10,
        ge=1,
        le=100,
        description=(
            "Maximum number of candidates retained in a superposition "
            "pool. Default 10 mirrors kgspin-core's DEFAULT_POOL_CAP "
            "(superposition_scan.py). Upper bound le=100 is an "
            "authoring-layer sanity cap (the runtime parameter is an "
            "unbounded int) — a pool above 100 candidates indicates a "
            "misconfiguration, not a tuning."
        ),
    )
    superposition_min_confidence: float = Field(
        default=0.3,
        ge=0.0,
        le=1.0,
        description=(
            "GLOBAL minimum confidence for a candidate to enter the "
            "superposition collapse. Default 0.3 mirrors the current "
            "hardcoded kgspin-core value (superposition_collapse.py). "
            "NOTE: kgspin-core's superposition-restoration replaces this "
            "global gate with the technique-specific "
            "credibility_weights.<technique>.base.floor values; this "
            "field is retained as the typed contract for the collapser's "
            "back-compat / fallback path."
        ),
    )
    # Parity carry-forward. Blueprint emits these into the
    # compiled bundle; kgspin-core's runtime dataclass carries them; this
    # is the Pydantic contract mirror so Bundle.model_dump() → the engine
    # loader round-trips cleanly.
    superposition_provenance: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Blueprint-authored provenance block (status/source tags, "
            "hoist plan, expanded matrix). Opaque pass-"
            "through: core carries it for lineage but interprets none "
            "of it."
        ),
    )
    unknown_type_credibility_threshold: float = Field(
        default=0.40,
        ge=0.0,
        le=1.0,
        description=(
            "Bundle-tunable credibility threshold for the shared "
            "credibility type-resolution stage. "
            "When the top pooled credibility score for a "
            "token falls below this threshold — or no vote cleared its "
            "per-technique credibility floor — the entity_type "
            "collapses to UNKNOWN rather than silently defaulting. "
            "Default 0.40 mirrors kgspin-core's "
            "``type_dominance_threshold`` (zero-regression initial "
            "deployment). A stated prior, NOT tuned on any test "
            "holdout."
        ),
    )

    # ========================================================================
    # 0.42.0 — THE NINETEEN ARE GONE.
    #
    # What stood here was a mirror of nineteen fields on the engine's private
    # tunables dataclass, added in 0.19.0 to turn a
    # drift tripwire green. That tripwire compared this model against that
    # dataclass, and mirroring was the only way to satisfy it — so nineteen
    # fields entered the contract that no domain could author and no compiled
    # artifact would ever carry. Each got a documented default and a passing
    # round-trip test. A plugin reading one got the default back, silently, and
    # a plugin gated on that lever ran as a no-op indistinguishable from a
    # working plugin.
    #
    # REMOVED, with no rename table and no alias shim (no backwards
    # compatibility): canonical_acronyms,
    # discovery_singleton_min_confidence, entity_canonical_map,
    # entity_subtype_promotions, entity_typing_structural_sieve_audit,
    # entity_typing_structural_sieve_enabled, enumeration_fan_out_predicates,
    # gazetteer_confidence, gazetteer_enabled, gazetteer_force_types,
    # gazetteer_source, honorifics_extension, offers_enumeration_enabled,
    # offers_object_typing_by_role_enabled, relation_subject_coref_enabled,
    # relation_subject_gate_enabled, rel_appositive_subject_arm_enabled,
    # rel_appositive_title_arm_enabled, signature_to_sentences.
    #
    # A bundle still carrying one now fails ``extra="forbid"`` NAMING it. That
    # is the outcome the shim existed to prevent, and it is the better of the
    # two: an author told the field is gone can act; an author whose value was
    # silently ignored cannot.
    #
    # The drift tripwire is deleted with the dataclass it compared against. Its
    # successor is DERIVATION, not comparison — the plugin-facing contract at
    # the foot of this module, and tests/test_native_contract_derivation.py.
    # ========================================================================

    # --- Entity canonicalization (acronyms / variant folding / promotions) -

    # --- Discovery-tier singleton floor -------------------------------------

    # --- Entity-typing structural sieve --------------------------------------

    # --- Per-predicate enumeration fan-out -----------------------------------

    # --- Gazetteer lever ---------------------------------------------------

    # --- Honorifics extension -----------------------------------------------

    # --- Offers levers -------------------------------------------------------
    # --- Subject-side relation levers ----------------------------------------
    # None. `relation_subject_coref_enabled` and `relation_subject_gate_enabled`
    # (and their legacy ``offers_subject_*`` aliases) were removed in 0.42.0.

    # --- Appositive arms (v2 relationship dep-matcher) -----------------------
    rel_dep_anchor_arm_enabled: bool = Field(
        default=REL_DEP_ANCHOR_ARM_ENABLED_DEFAULT,
        description=(
            "Keyword-free possessive / typed-dependency "
            "relation arm for the v2 relationship dep-matcher. Default OFF "
            "(REL_DEP_ANCHOR_ARM_ENABLED_DEFAULT) — byte-identical legacy "
            "unless a bundle BOTH serializes ``true`` AND declares at least "
            "one relation ``dep_anchor``. Bundles opt IN by serializing "
            "``true``."
        ),
    )

    # --- Signature-block structural normalization ----------------------------

    # ------------------------------------------------------------------------
    # Parity promotion.
    # 11 engine-dataclass fields
    # promoted onto the wire contract; defaults mirror kgspin-core SSOT
    # verbatim (absent ⇒ byte-identical legacy behavior in every case).
    #
    # These ELEVEN are a different case from the nineteen removed above, and
    # the difference is that a producer emits them. Blueprint compiles them
    # into the artifact and consumers read them, so they are reachable — which
    # the nineteen never were. They are NOT on the v6.3 domain-bundle
    # dictionary either, so they are not on the plugin-facing tunables
    # contract; a plugin that wants one is reading the wire model, not the
    # compiled artifact.
    # ------------------------------------------------------------------------

    # --- Per-type typing sources ---------------------------------------------
    typing_sources: dict[str, tuple[TypingSource, ...]] = Field(
        default_factory=dict,
        description=(
            "Per-type typing sources: entity type → ORDERED "
            "fallback list of TypingSource entries, e.g. {'<TYPE_ID>': "
            "[{'source': 'morph-frozen-typer@0.1.0', 'mode': 'override', "
            "'min_score': 0.5}]}. Entry-list order is STRUCTURAL and "
            "preserved. Absent/empty ⇒ the typing seam is byte-identical "
            "today-behavior (the 11-doc golden gate applies)."
        ),
    )
    gliner_label_aliases: dict[str, tuple[str, ...]] = Field(
        default_factory=dict,
        description=(
            "GLiNER zero-shot label aliases: canonical TYPE_ID → "
            "natural-language label texts to query GLiNER with (e.g. "
            "{'<TYPE_ID>': ('<label text>', '<synonym>')}). Hits fold "
            "back to the canonical id (max-over-aliases) before any "
            "downstream consumer sees them. Empty ⇒ byte-identical to the "
            "legacy verbatim-type-id label list."
        ),
    )
    spacy_label_map: dict[str, str] = Field(
        default_factory=dict,
        description=(
            "spaCy raw label → canonical TYPE_ID map (e.g. {'ORG': "
            "'ORG', 'GPE': 'GPE'}), the explicit top-level override "
            "merged over the compile-time derivation from PARENT-level "
            "spacy_ner_map. A spaCy label absent from the merged map is "
            "dropped at discovery. Empty ⇒ derivation only."
        ),
    )
    # --- spaCy type rubric (0.34.0) ----------------------------------------
    # "Fallback rubrics" are one of the three
    # behaviour-bearing shapes a domain-agnostic engine must not
    # carry: kgspin-core's ``spacy_aligner._SPACY_TYPE_RUBRIC_DEFAULT`` held
    # one consumer's label→type priors behind a WARNING that read as advice.
    # It is removed there, so the rubric is the bundle's — and
    # kgspin-blueprint's schema-completion bundles emit it at top level, where
    # this repo's ``extra="forbid"`` rejected it until now.
    #
    # NOT part of the ``domain_ontology`` block: core reads it from its own
    # long-standing top-level bundle field, not through the ontology seam.
    # Mirrored here because the same handoff artifact carries it and a bundle
    # that declares it must validate. Open map both levels — the outer keys
    # are NER tooling labels, the inner keys are the consumer's type names,
    # and kgspin-interface enumerates neither.
    spacy_type_rubric: dict[str, dict[str, float]] = Field(
        default_factory=dict,
        description=(
            "Per-NER-label type priors: {ner_label: {type: prior}}. Boosts "
            "the type scorer toward the consumer's types for spans a NER "
            "model labelled generically. Empty ⇒ the booster is a no-op "
            "(kgspin-core ships no rubric of its own). "
            ""
        ),
    )

    # --- Domain ontology carriage --------------------------------------------
    # The consumer's type system, evacuated out of kgspin-core's ``src/`` and
    # into the bundle. Core types
    # the field ``Dict[str, Any]`` deliberately (no
    # compile-time shape check in core); the SHAPE of each section is declared
    # here, section by section, in ``kgspin_interface.domain_ontology``.
    #
    # Additive and empty by default: a bundle that declares no ontology
    # validates unchanged and behaves exactly as before this field existed.
    # What it does NOT do is make such a bundle *compile* at kgspin-core
    # ``core-stable-20260813.2`` or later — that is core's hard-require and it
    # is not this contract's to soften.
    domain_ontology: DomainOntology = Field(
        default_factory=DomainOntology,
        description=(
            "The consumer's type system: type families, promotion tables, "
            "type priors, sieve role types, pattern negatives and the rest of "
            "the sections enumerated in "
            "``kgspin_interface.domain_ontology.DOMAIN_ONTOLOGY_SECTIONS``. "
            "Every section defaults empty; kgspin-interface carries no domain "
            "content, only the shapes."
        ),
    )

    # --- Span-shape post-filter --------------------------------------------
    span_shape_filter_enabled: bool = Field(
        default=False,
        description=(
            "C1 master switch: citation/title span-shape post-filter at "
            "the span-proposal → typing/rollup seam. A span meeting "
            "``span_shape_filter_min_tokens`` AND ≥1 shape signal is "
            "rejected unless gazetteer/keyword/master-alias matched "
            "(keep-override); rejected spans are re-scanned so real inner "
            "entities survive. Default False = byte-for-byte legacy. "
            ""
        ),
    )
    span_shape_filter_min_tokens: int = Field(
        default=SPAN_SHAPE_FILTER_MIN_TOKENS_DEFAULT,
        ge=1,
        description=(
            "Token-length floor for the span-shape post-filter. Ships "
            "conservative (SPAN_SHAPE_FILTER_MIN_TOKENS_DEFAULT = 12, NOT "
            "the literature's 6-10 — that range drops long legal names); "
            "a per-bundle override per the layered-config checklist. "
            ""
        ),
    )
    span_shape_filter_boundary_trim_enabled: bool = Field(
        default=False,
        description=(
            "C2 boundary-modifier trim: leading lowercase non-proper "
            "modifier tokens not covered by a gazetteer/keyword match are "
            "trimmed from the entity SURFACE; the EVIDENCE span is left "
            "untouched so provenance still points at the full original "
            "span. Default False = byte-for-byte legacy."
        ),
    )

    # --- Calibrated per-predicate relationship floor (core 5fdb31c) ----------
    rel_predicate_calibrated_floor_enabled: bool = Field(
        default=False,
        description=(
            "Trust the ROC-calibrated per-predicate floor for "
            "relationship formation instead of silently re-flooring at "
            "the global constant (arm-asymmetry / double-floor). "
            "Default False = byte-identical "
            "legacy routing."
        ),
    )

    # --- Compile-provenance carriage -----------------------------------------
    provenance_id: str | None = Field(
        default=None,
        description=(
            "Blueprint-stamped provenance id from the source YAML. "
            "Opaque carriage: "
            "core carries it for lineage and interprets none of it. "
            ""
        ),
    )
    compile_provenance: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Blueprint-stamped compile-time provenance block: "
            "source/compiler identity + the provenance triple. Opaque "
            "passthrough, same carriage status as "
            "superposition_provenance."
        ),
    )

    # --- Key-value metadata → sentence normalization (clinical T2) -----------
    key_value_metadata_templates: dict[str, Any] = Field(
        default_factory=dict,
        description=(
            "Generic key-value metadata → sentence normalization: {KEY: "
            "{template, split}} declares which 'Key: Value' metadata "
            "lines synthesize a parseable sentence so the sentence-scoped "
            "fan-out reaches entities in structured metadata. DOMAIN-BLIND "
            "— the bundle owns the vocabulary AND the template. Empty ⇒ "
            "zero scans, byte-identical text."
        ),
    )

    # --- Derived-protagonist self-reference binding --------------------------
    protagonist_binding: dict[str, Any] | None = Field(
        default=None,
        description=(
            "Derived-protagonist self-reference binding "
            "block (sibling of self_reference_tokens). Opaque passthrough "
            "at the wire layer (the quantum_unification precedent): "
            "structure is validated by kgspin-core "
            "``protagonist_binding.normalize_protagonist_binding`` at "
            "compile AND deep-validated again at the read site. None ⇒ "
            "feature absent, byte-identical legacy; even a present block "
            "is inert unless enabled: true."
        ),
    )

    # ------------------------------------------------------------------------
    # Field validators
    # ------------------------------------------------------------------------

    @field_validator("typing_sources")
    @classmethod
    def _validate_typing_sources(
        cls, value: dict[str, tuple[TypingSource, ...]]
    ) -> dict[str, tuple[TypingSource, ...]]:
        """Mirror the structural checks of kgspin-core
        ``normalize_typing_sources`` that the field types alone can't
        express: non-empty type keys, and the
        rule that 'additive' and 'override' on ONE type is contradictory
        config (the override source's veto binds across modes, so an
        additive sibling can never fire); reject at validation, fail loud.
        """
        for type_name, entries in value.items():
            if not type_name.strip():
                raise ValueError(
                    "typing_sources entity-type keys must be non-empty strings"
                )
            modes_present = {entry.mode for entry in entries}
            if "additive" in modes_present and "override" in modes_present:
                raise ValueError(
                    f"typing_sources[{type_name!r}] declares both 'additive' "
                    "and 'override' entries — an override source is the "
                    "authority for the type and its veto binds across modes, "
                    "so an additive sibling can never fire; declare one "
                    "semantic per type"
                )
        return value

    @field_validator("heuristic_distance_weights")
    @classmethod
    def _validate_distance_weights(cls, value: tuple[float, ...]) -> tuple[float, ...]:
        for index, entry in enumerate(value):
            if not (0.0 <= entry <= 1.0):
                raise ValueError(
                    "heuristic_distance_weights entries must be in [0.0, 1.0]; "
                    f"got value {entry!r} at index {index}"
                )
        return value

    @field_validator("heuristic_scoring_weights")
    @classmethod
    def _validate_scoring_weights(cls, value: dict[str, float]) -> dict[str, float]:
        for key, entry in value.items():
            if not (0.0 <= entry <= 1.0):
                raise ValueError(
                    "heuristic_scoring_weights entries must be in [0.0, 1.0]; "
                    f"got value {entry!r} at key {key!r}"
                )
        return value

    # ------------------------------------------------------------------------
    # Deprecation hooks (prefer Pydantic-native)
    # ------------------------------------------------------------------------

    @model_validator(mode="after")
    def _warn_on_deprecated_linguistic_schema(self) -> Bundle:
        """Emit a DeprecationWarning when Bundle is constructed with a
        non-default ``linguistic_schema`` value. Lifts the warning out of
        attribute lookup (so ``model_dump()`` does not warn) and into
        post-init validation, where it fires once per instantiation that
        carries a non-default value."""
        if self.linguistic_schema:
            warnings.warn(
                _DEPRECATION_MESSAGE_LINGUISTIC_SCHEMA,
                DeprecationWarning,
                stacklevel=2,
            )
        return self

    # --- Redundancy / dead-code warnings ---------------------------------
    # Warnings (not errors). By design, the schema layer
    # does not enforce coupling between `enabled` and `confidence`, nor
    # between head-level toggles and entry presence — downstream heads
    # decide what to do at runtime. These warnings steer authors toward
    # the canonical posture.

    @model_validator(mode="after")
    def _warn_on_redundant_anchor_disable(self) -> Bundle:
        """Warn when any RelationshipPattern.anchor_keywords entry sets
        both ``enabled=False`` and ``confidence=0.0`` — these are
        redundant signals."""
        for pattern in self.relationship_patterns:
            anchor = pattern.anchor_keywords
            if anchor is None:
                continue
            if anchor.enabled is False and anchor.signal_strength == 0.0:
                warnings.warn(
                    _REDUNDANT_DISABLE_MESSAGE,
                    UserWarning,
                    stacklevel=2,
                )
                # One warning per Bundle is sufficient — bundle audit
                # owns deduping individual entries.
                break
        return self

    @model_validator(mode="after")
    def _validate_symmetric_predicates_direction(self) -> Bundle:
        """If a predicate appears in ``symmetric_predicates``, its entry
        in ``relationship_direction_metadata`` (when present and when
        ``direction`` is set) MUST have ``direction == "symmetric"``.

        Softened from a hard "must have entry" because the canonical
        usage in the current financial bundle is to list a predicate
        in ``symmetric_predicates`` and OMIT it from
        ``relationship_direction_metadata`` entirely (e.g.,
        ``competes_with`` is listed symmetric but has no metadata
        entry — symmetry implies no slot pinning). The validator
        catches the misconfiguration case where an author lists a
        predicate as symmetric AND assigns it a non-symmetric
        ``direction`` in metadata.
        """
        symmetric_set = set(self.symmetric_predicates)
        for predicate, meta in self.relationship_direction_metadata.items():
            if predicate not in symmetric_set:
                continue
            if meta.direction is None:
                continue
            if meta.direction != "symmetric":
                raise ValueError(
                    f"Predicate {predicate!r} is declared in "
                    f"symmetric_predicates but its "
                    f"relationship_direction_metadata entry has "
                    f"direction={meta.direction!r} — must be "
                    f"'symmetric' (or omitted)."
                )
        return self

    @model_validator(mode="after")
    def _warn_on_dead_anchor_entries(self) -> Bundle:
        """Warn when bundle-level head toggles are off but the bundle
        still ships anchor entries — those entries are dead code at
        runtime. Per-head warning so authors can distinguish entity
        vs. relationship cleanup."""
        if not self.entity_anchor_head_enabled:
            has_entity_anchor_entries = any(
                bool(subtype.keywords)
                for entity_type in self.types
                for subtype in entity_type.subtypes
            )
            if has_entity_anchor_entries:
                warnings.warn(
                    _DEAD_ENTITY_ANCHORS_MESSAGE,
                    UserWarning,
                    stacklevel=2,
                )
        if not self.relationship_anchor_head_enabled:
            has_relationship_anchor_entries = any(
                pattern.anchor_keywords is not None
                and bool(pattern.anchor_keywords.keywords)
                for pattern in self.relationship_patterns
            )
            if has_relationship_anchor_entries:
                warnings.warn(
                    _DEAD_RELATIONSHIP_ANCHORS_MESSAGE,
                    UserWarning,
                    stacklevel=2,
                )
        return self


# ============================================================================
# THE PLUGIN-FACING TUNABLES CONTRACT
# 0.42.0 — re-based on the v6.3 compiled artifact
# ============================================================================
#
# WHAT CHANGED, AND WHY IT HAD TO. Before 0.42.0 the surface a plugin read
# its tunables from was a hand-maintained MIRROR of one engine's private
# runtime tunables dataclass — a class since deleted from the engine.
# Two things were wrong with that and only the second one hurt:
#
#   1. It coupled the contract layer to an engine internal. Cosmetic.
#   2. A field could be in the mirror that no domain could author and no
#      compiled artifact would ever carry. Nineteen were: `gazetteer_source`,
#      `honorifics_extension`, `signature_to_sentences` and fifteen more, each
#      with a documented default and a passing round-trip test, each of them
#      unreachable. A plugin reading one got the default back — silently, with
#      no error anywhere — and a plugin gated on that lever ran as a no-op that
#      looked exactly like a working plugin.
#
# The contract is now DERIVED from the domain-bundle dictionary of record
# (:mod:`kgspin_interface.schema_dictionary`) and shaped by what the compiled
# artifact actually carries. Every tunable below names the dictionary path(s)
# it reads, and ``tests/test_native_contract_derivation.py`` fails if any of
# those paths is not declared. A nineteenth ghost field cannot re-enter: there
# is nowhere to put it.
#
# NO RENAME TABLE, NO SHIM (no backwards compatibility). A
# plugin written against a dead field fails to load with the field NAMED
# (:class:`~kgspin_interface.exceptions.UndeclaredContractFieldError`). A
# rename map would put the silent-wrong-default failure back, in a helpful
# voice.
#
# WHAT THIS IS NOT. It is not the whole ``Bundle`` wire model above, which is
# the authoring/compile-time contract on its own archived-schema lineage. It is
# the read surface a PLUGIN sees at extraction time, and it is deliberately the
# smaller of the two.


class NativeTunable(BaseModel):
    """One reading on the plugin-facing tunables contract.

    ``name`` is the accessor a plugin calls. ``schema_paths`` are the
    dictionary paths that accessor reads — the derivation claim, checked
    mechanically. A tunable with no declared path cannot exist.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(description="Accessor name on the compiled artifact.")
    schema_paths: tuple[str, ...] = Field(
        description=(
            "Domain-bundle dictionary paths this accessor reads, in the "
            "dictionary's own generic key-domain notation."
        ),
    )
    summary: str = Field(description="What the accessor answers, in one line.")


#: The contract, in reading order. Ordered by where the value lives in the
#: artifact — identity, then the type vocabulary, then the edge vocabulary,
#: then the protagonist, then the language pack, then the per-genre toggles.
#:
#: **Every entry's ``schema_paths`` is verified against the dictionary.** That
#: verification is the contract's whole enforcement mechanism, so read the list
#: as a set of claims that CI holds true, not as documentation beside the code.
NATIVE_TUNABLES: tuple[NativeTunable, ...] = (
    # -- the type vocabulary -------------------------------------------------
    NativeTunable(
        name="entity_anchors",
        schema_paths=(
            "ontology.<SPACY_TYPE>.<DOMAIN_TYPE>.keywords",
            "ontology.<SPACY_TYPE>.<DOMAIN_TYPE>.anchors",
            "ontology.<SPACY_TYPE>.<DOMAIN_TYPE>.stoplist",
            "ontology.<SPACY_TYPE>.<DOMAIN_TYPE>.negation",
        ),
        summary=(
            "Per-type token lists. `keywords` (capture) and `anchors` (assert) "
            "stay SEPARATE — flattening them manufactures type families."
        ),
    ),
    NativeTunable(
        name="children_by_parent",
        schema_paths=("ontology.<SPACY_TYPE>.<DOMAIN_TYPE>",),
        summary=(
            "The two-tier registry: which domain types hang under which spaCy "
            "parent. Parents are structural and never extracted."
        ),
    ),
    NativeTunable(
        name="spacy_label_map",
        schema_paths=("ontology.<SPACY_TYPE>.<DOMAIN_TYPE>",),
        summary=(
            "spaCy label -> domain type, PROJECTED through the shared parent. "
            "The artifact declares no map; an ambiguous parent drops."
        ),
    ),
    NativeTunable(
        name="evidence_weights",
        schema_paths=("ontology.<SPACY_TYPE>.<DOMAIN_TYPE>.evidence_weights",),
        summary=(
            "Per-type graded weight per evidence family, keyed by family "
            "directly — no six-technique credibility matrix in between."
        ),
    ),
    NativeTunable(
        name="type_span_completion_block",
        schema_paths=("ontology.<SPACY_TYPE>.<DOMAIN_TYPE>.span_completion",),
        summary=(
            "Per-type span completion as a block. Two legal spellings — the "
            "bare enum and the full block — normalised to one here."
        ),
    ),
    NativeTunable(
        name="type_span_completion",
        schema_paths=("ontology.<SPACY_TYPE>.<DOMAIN_TYPE>.span_completion",),
        summary=(
            "The arming bit alone. A type that declares nothing is ABSENT, "
            "not False: 'turned it off' and 'said nothing' differ."
        ),
    ),
    NativeTunable(
        name="type_confidence_floor",
        schema_paths=("ontology.<SPACY_TYPE>.<DOMAIN_TYPE>.confidence_floor",),
        summary="Per-type evidence floor — the domain's lever, not the flow's.",
    ),
    NativeTunable(
        name="suppress_anchors",
        schema_paths=("ontology.suppress",),
        summary=(
            "TYPE-LESS veto anchors: surfaces that are not an entity at all, "
            "as against a per-type stoplist's 'not an entity of THIS type'."
        ),
    ),
    # -- the edge vocabulary -------------------------------------------------
    NativeTunable(
        name="relationship_anchors",
        schema_paths=(
            "relationships.<REL_NAME>.anchors",
            "relationships.<REL_NAME>.signal_strength",
            "relationships.<REL_NAME>.subject_types",
            "relationships.<REL_NAME>.object_types",
            "relationships.<REL_NAME>.symmetric",
            "relationships.<REL_NAME>.protagonist_role",
            "relationships.<REL_NAME>.definition",
        ),
        summary="Per-predicate anchors with their endpoint types and direction.",
    ),
    NativeTunable(
        name="relationship_precision",
        schema_paths=(
            "relationships.<REL_NAME>.precision.generic_endpoint_sieve",
            "relationships.<REL_NAME>.precision.generic_endpoint_sieve.enabled",
            "relationships.<REL_NAME>.precision.generic_endpoint_sieve"
            ".generic_noun_lexicon",
            "relationships.<REL_NAME>.precision.licensing_cue.enabled",
            "relationships.<REL_NAME>.precision.licensing_cue.cue_window_tokens",
            "relationships.<REL_NAME>.precision.licensing_cue.inversion_cues",
            "relationships.<REL_NAME>.precision.citation_shape_sieve",
            "relationships.<REL_NAME>.precision.citation_shape_sieve.enabled",
            "relationships.<REL_NAME>.precision.citation_shape_sieve.reject_pattern",
        ),
        summary=(
            "Edge-side precision levers, PER PREDICATE. The same surface is a "
            "generic endpoint for one predicate and the point of another."
        ),
    ),
    NativeTunable(
        name="relationship_formation",
        schema_paths=(
            "relationships.<REL_NAME>.formation.enumeration",
            "relationships.<REL_NAME>.formation.subject_gate",
            "relationships.<REL_NAME>.formation.subject_coreference",
            "relationships.<REL_NAME>.formation.object_typing_by_role",
        ),
        summary=(
            "One formation policy block per predicate — four sub-features in "
            "one place, so coverage is an answerable question."
        ),
    ),
    NativeTunable(
        name="relationship_self_loop",
        schema_paths=("relationships.<REL_NAME>.self_loop",),
        summary=(
            "Whether a symmetric predicate may bind two surfaces of one "
            "entity to each other."
        ),
    ),
    NativeTunable(
        name="relation_kind",
        schema_paths=("relationships.<REL_NAME>.relation_kind",),
        summary="What kind of relation the predicate is; stamped on every edge.",
    ),
    NativeTunable(
        name="predicate_exclusions",
        schema_paths=("relationships.<REL_NAME>.excludes",),
        summary=(
            "Pairwise predicate exclusion. Block ORDER is part of the value — "
            "ties resolve first-listed-wins, so a caller must not sort it."
        ),
    ),
    NativeTunable(
        name="extraction_hints",
        schema_paths=("relationships.<REL_NAME>.extraction_hints",),
        summary=(
            "Per-predicate declared flags, PROVISIONAL until the capability "
            "registry lands."
        ),
    ),
    NativeTunable(
        name="negation_markers",
        schema_paths=("relationships.<REL_NAME>.negation",),
        summary="Every declared negation token, flattened and de-duplicated.",
    ),
    # -- the protagonist -----------------------------------------------------
    NativeTunable(
        name="protagonist_declaration",
        schema_paths=(
            "protagonist.declaration_type",
            "ontology.<SPACY_TYPE>.<DOMAIN_TYPE>",
        ),
        summary=(
            "The main entity's declared subtype with its family DERIVED from "
            "the registry, so the pair cannot disagree with the ontology."
        ),
    ),
    NativeTunable(
        name="self_reference_tokens",
        schema_paths=("protagonist.self_reference",),
        summary=(
            "Declared self-reference phrases. Deliberately NOT harvested from "
            "stoplists: a suppression entry is not a resolve source."
        ),
    ),
    # -- the language pack, inlined -----------------------------------------
    NativeTunable(
        name="pack_blocks",
        schema_paths=("identity.linguistic_pack",),
        summary="Which vocabulary blocks the artifact actually inlined.",
    ),
    NativeTunable(
        name="pack_vocabulary",
        schema_paths=("identity.linguistic_pack",),
        summary=(
            "One named block of the inlined pack. An undeclared block answers "
            "empty and the caller reports a no-op naming it."
        ),
    ),
    NativeTunable(
        name="protected_abbreviations",
        schema_paths=("identity.linguistic_pack",),
        summary="Dot-less abbreviations and honorifics, for the period mask.",
    ),
    NativeTunable(
        name="multi_dot_abbreviations",
        schema_paths=("identity.linguistic_pack",),
        summary="Dotted abbreviations from the same block.",
    ),
    # -- per-genre toggles and the agentic slots ----------------------------
    NativeTunable(
        name="sections",
        schema_paths=("sections.<SECTION_NAME>.features",),
        summary=(
            "Per-genre-section feature toggles. Absent = the empty mapping "
            "and no step is excluded anywhere."
        ),
    ),
    NativeTunable(
        name="agentic",
        schema_paths=(
            "agentic.pre_prompt",
            "agentic.post_prompt",
            "identity.description",
        ),
        summary=(
            "The domain's guardrail prose slots, and a persona defaulting to "
            "the domain's own description — no prompt text from the engine."
        ),
    ),
)

#: The contract's field list, as a plugin declares it in ``BasePlugin.reads``.
NATIVE_TUNABLE_NAMES: tuple[str, ...] = tuple(t.name for t in NATIVE_TUNABLES)

NATIVE_TUNABLES_BY_NAME: dict[str, NativeTunable] = {
    t.name: t for t in NATIVE_TUNABLES
}

#: The identity a plugin is handed alongside the artifact. Not tunables — a
#: plugin does not TUNE on these, it reports with them — so they are enumerated
#: separately and are not accepted in ``BasePlugin.reads``.
FLOW_IDENTITY_PATHS: tuple[str, ...] = (
    "identity.domain",
    "identity.domain_version",
    "identity.bundle_schema_version",
    "identity.linguistic_pack",
)


def undeclared_tunables(names: Sequence[str]) -> tuple[str, ...]:
    """Which of ``names`` the plugin-facing contract does not carry, in order.

    The load-time check behind
    :class:`~kgspin_interface.exceptions.UndeclaredContractFieldError`. Every
    offender is returned, not just the first: an author fixing a plugin should
    need one load-and-fix cycle, not one per dead field.
    """
    return tuple(n for n in names if n not in NATIVE_TUNABLES_BY_NAME)


# ---------------------------------------------------------------------------
# Reading the compiled artifact
# ---------------------------------------------------------------------------


def _declared_enum(path: str) -> tuple[str, ...]:
    """The closed vocabulary the dictionary declares at ``path``, or ``()``.

    DERIVED, not restated. The dictionary writes a closed value set as
    ``enum a | b | c``; parsing it here means the reader's accepted vocabulary
    and the dictionary's declared vocabulary are the same object, and a value
    added to the schema needs no edit in this file. A declaration that is not
    a plain enum (``enum auto | {none: reason}``) yields ``()`` and the reader
    does not gate on it — a half-understood vocabulary must not become a
    refusal.
    """
    declared = path_value_type(path)
    if not declared or not declared.startswith("enum "):
        return ()
    tokens = [t.strip() for t in declared[len("enum "):].split("|")]
    if any(not t or not t.replace("_", "").isalnum() for t in tokens):
        return ()
    return tuple(tokens)


#: Boolean spellings the artifact may use where the declared enum is the
#: arming pair. Accepted because compilers emit JSON booleans for a YAML
#: ``enabled``; NOT a general truthiness fallback — see ``_read_enum``.
_ARMING_SYNONYMS: dict[str, str] = {
    "true": "enabled", "on": "enabled",
    "false": "disabled", "off": "disabled",
}


def _read_enum(raw: Any, where: str, vocabulary: tuple[str, ...]) -> str:
    """Resolve ``raw`` to one word of ``vocabulary``, or REFUSE naming ``where``.

    Not ``bool(raw)``:
    ``bool("disabled")`` is ``True``, and these levers REMOVE things — a domain
    that wrote ``disabled`` and got the lever armed would see more removed and
    no way to find out, which reads as the engine working.
    """
    word = str(raw).strip().lower()
    if word in vocabulary:
        return word
    synonym = _ARMING_SYNONYMS.get(word)
    if synonym and synonym in vocabulary:
        return synonym
    raise MalformedArtifactError(where, raw, tuple(sorted(vocabulary)))


def _entry_tokens(entry: Any) -> list[str]:
    """The token(s) of one anchor-object entry.

    An entry is a bare string or an object with a ``tokens`` member; the
    object's other adornments (match, position, surface, case, use) are the
    caller's business and are not flattened away here.
    """
    if isinstance(entry, str):
        return [entry]
    if isinstance(entry, dict):
        tokens = entry.get("tokens")
        if isinstance(tokens, str):
            return [tokens]
        return [t for t in (tokens or ()) if isinstance(t, str)]
    return []


def _tokens(entries: Any) -> list[str]:
    out: list[str] = []
    for entry in entries or ():
        out.extend(_entry_tokens(entry))
    return out


@runtime_checkable
class CompiledArtifact(Protocol):
    """What a plugin is handed: the compiled artifact's declared read surface.

    A STRUCTURAL type. kgspin-core's own reader satisfies it without importing
    anything from here, and :class:`CompiledArtifactReader` below is this
    package's reference implementation for tools, tests and any consumer that
    needs to read an artifact without pulling in an engine.

    The member list is the contract: it is exactly
    :data:`NATIVE_TUNABLE_NAMES` plus the flow identity, and
    ``tests/test_native_contract_derivation.py`` pins that equality in both
    directions. Adding a member here without a dictionary path fails CI.
    """

    # -- flow identity -------------------------------------------------------
    @property
    def domain(self) -> str: ...
    @property
    def version(self) -> str: ...
    @property
    def schema_version(self) -> str: ...
    @property
    def digest(self) -> str: ...
    @property
    def linguistic_pack(self) -> dict[str, Any]: ...

    # -- the tunables --------------------------------------------------------
    @property
    def entity_anchors(self) -> dict[str, dict[str, Any]]: ...
    @property
    def children_by_parent(self) -> dict[str, tuple[str, ...]]: ...
    @property
    def spacy_label_map(self) -> dict[str, str]: ...
    @property
    def evidence_weights(self) -> dict[str, dict[str, float]]: ...
    @property
    def type_span_completion_block(self) -> dict[str, dict[str, Any]]: ...
    @property
    def type_span_completion(self) -> dict[str, bool]: ...
    @property
    def type_confidence_floor(self) -> dict[str, float]: ...
    @property
    def suppress_anchors(self) -> list[dict[str, Any]]: ...
    @property
    def relationship_anchors(self) -> dict[str, dict[str, Any]]: ...
    @property
    def relationship_precision(self) -> dict[str, dict[str, Any]]: ...
    @property
    def relationship_formation(self) -> dict[str, dict[str, Any]]: ...
    @property
    def relationship_self_loop(self) -> dict[str, str]: ...
    @property
    def relation_kind(self) -> dict[str, str]: ...
    @property
    def predicate_exclusions(self) -> dict[str, list[str]]: ...
    @property
    def extraction_hints(self) -> dict[str, dict[str, str]]: ...
    @property
    def negation_markers(self) -> list[str]: ...
    @property
    def protagonist_declaration(self) -> dict[str, str]: ...
    @property
    def self_reference_tokens(self) -> list[str]: ...
    @property
    def pack_blocks(self) -> list[str]: ...
    def pack_vocabulary(self, block: str) -> list[str]: ...
    @property
    def protected_abbreviations(self) -> frozenset[str]: ...
    @property
    def multi_dot_abbreviations(self) -> frozenset[str]: ...
    @property
    def sections(self) -> dict[str, Any]: ...
    @property
    def agentic(self) -> dict[str, str]: ...


class CompiledArtifactReader:
    """The contract layer's reference reader of a compiled artifact.

    Reads the surface :data:`NATIVE_TUNABLES` declares and NOTHING else. Two
    consequences worth stating, because both are choices:

    * **Absent is absent.** A type that declares no ``confidence_floor`` is
      missing from :attr:`type_confidence_floor`; it does not appear with a
      default. A default invented here is a value the domain never chose, and
      that is the exact defect the nineteen mirrored fields embodied.
    * **A bad enum refuses.** See :func:`_read_enum`.

    It is a READER, not the engine's loader: it does not validate anchor
    reachability, recompute the pack digest, or apply extraction policy. Those
    are the engine's, and duplicating them here would be the second
    implementation this cutover exists to remove.
    """

    def __init__(self, data: Mapping[str, Any], source: str | None = None) -> None:
        self._d: dict[str, Any] = dict(data)
        #: For ERROR MESSAGES ONLY. Nothing resolves against it — two loads of
        #: the same bytes from unrelated paths read identically.
        self.source = source
        self._identity: Mapping[str, Any] = self._d.get("identity") or {}
        self._ont: Mapping[str, Any] = self._d.get("ontology") or {}
        self._lists: Mapping[str, Any] = self._ont.get("effective_lists") or {}
        self._rels: Mapping[str, Any] = self._d.get("relationships") or {}
        pack = self._d.get("linguistic_pack")
        self._vocabulary: Mapping[str, Any] = (
            (pack.get("vocabulary") or {}) if isinstance(pack, Mapping) else {}
        )

    # -- flow identity -------------------------------------------------------

    @property
    def domain(self) -> str:
        return str(self._identity.get("domain", "") or "")

    @property
    def version(self) -> str:
        """The DOMAIN's revision (``identity.domain_version``)."""
        return str(self._identity.get("domain_version", "") or "")

    @property
    def schema_version(self) -> str:
        """Which SCHEMA the artifact conforms to — a different axis from
        :attr:`version`, which is the domain's own revision."""
        return str(self._identity.get("bundle_schema_version", "") or "")

    @property
    def digest(self) -> str:
        """sha256 over the WHOLE artifact's canonical JSON.

        Over the whole artifact, not a sub-block: a change to one stoplist
        entry is a change to the domain of record, and a digest covering only
        part of the file would report two different domains as one.

        The formula is :func:`kgspin_interface.hashing.sha256_hex`, which is
        byte-identical to the engine's ledger digest — pinned by
        ``tests/test_native_contract_reader.py`` so the two never drift into
        reporting different identities for one artifact.
        """
        return sha256_hex(self._d)

    @property
    def linguistic_pack(self) -> dict[str, Any]:
        """The pack's identity as the ledger records it — never a path.

        A format-2 artifact inlines its vocabulary and names no file, which is
        what makes two byte-identical artifacts read identically wherever they
        sit on disk.
        """
        pack = self._d.get("linguistic_pack")
        if not isinstance(pack, Mapping):
            return {}
        return {
            "name": str(pack.get("name") or ""),
            "version": str(pack.get("version") or ""),
            "vocabulary_digest": str(pack.get("vocabulary_digest") or ""),
            "included": [str(b) for b in (pack.get("included") or ())],
        }

    # -- the type vocabulary -------------------------------------------------

    def _type_block(self, type_name: str) -> Mapping[str, Any]:
        spec = self._lists.get(type_name)
        return spec if isinstance(spec, Mapping) else {}

    def _rel_block(self, predicate: str) -> Mapping[str, Any]:
        spec = self._rels.get(predicate)
        return spec if isinstance(spec, Mapping) else {}

    @property
    def entity_anchors(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for type_name, spec in self._lists.items():
            if not isinstance(spec, Mapping):
                continue
            out[str(type_name)] = {
                "keywords": _tokens(spec.get("keywords")),
                "anchors": list(spec.get("anchors") or ()),
                "stoplist": list(spec.get("stoplist") or ()),
                "negation": list(spec.get("negation") or ()),
            }
        return out

    @property
    def children_by_parent(self) -> dict[str, tuple[str, ...]]:
        raw = self._ont.get("children_by_parent") or {}
        return {str(p): tuple(str(c) for c in (kids or ())) for p, kids in raw.items()}

    @property
    def spacy_label_map(self) -> dict[str, str]:
        """spaCy label -> domain type, projected through the shared parent.

        The artifact declares no map. Parents are structural and never
        extracted, so a label reaches a type through its parent's children:
        one child means that child; many children with one sharing the
        parent's name means that one; many children and no match DROPS, and
        the caller can see that it dropped.
        """
        mapping: dict[str, str] = {}
        for parent, kids in self.children_by_parent.items():
            if len(kids) == 1:
                mapping[parent] = kids[0]
            elif parent in kids:
                mapping[parent] = parent
        return mapping

    @property
    def evidence_weights(self) -> dict[str, dict[str, float]]:
        raw = self._d.get("evidence_weights") or {}
        out: dict[str, dict[str, float]] = {}
        for type_name, weights in raw.items():
            if not isinstance(weights, Mapping):
                continue
            out[str(type_name)] = {
                str(family): float(value)
                for family, value in weights.items()
                if isinstance(value, (int, float)) and not isinstance(value, bool)
            }
        return out

    @property
    def type_span_completion_block(self) -> dict[str, dict[str, Any]]:
        vocabulary = _declared_enum(
            "ontology.<SPACY_TYPE>.<DOMAIN_TYPE>.span_completion"
        )
        out: dict[str, dict[str, Any]] = {}
        for type_name in self._lists:
            raw = self._type_block(type_name).get("span_completion")
            if raw is None:
                continue
            where = f"ontology.{type_name}.span_completion"
            if isinstance(raw, Mapping):
                block = dict(raw)
                block["enabled"] = (
                    _read_enum(block.get("enabled", "disabled"),
                               f"{where}.enabled", vocabulary) == "enabled"
                )
            else:
                block = {"enabled": _read_enum(raw, where, vocabulary) == "enabled"}
            out[str(type_name)] = block
        return out

    @property
    def type_span_completion(self) -> dict[str, bool]:
        return {
            t: bool(block.get("enabled", False))
            for t, block in self.type_span_completion_block.items()
        }

    @property
    def type_confidence_floor(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for type_name in self._lists:
            raw = self._type_block(type_name).get("confidence_floor")
            if raw is None:
                continue
            try:
                out[str(type_name)] = float(raw)
            except (TypeError, ValueError):
                raise MalformedArtifactError(
                    f"ontology.{type_name}.confidence_floor", raw, ("float 0-1",)
                ) from None
        return out

    @property
    def suppress_anchors(self) -> list[dict[str, Any]]:
        raw = self._ont.get("suppress")
        if raw is None:
            return []
        if not isinstance(raw, (list, tuple)):
            raise MalformedArtifactError("ontology.suppress", raw, ("entry list",))
        return [dict(entry) for entry in raw if isinstance(entry, Mapping)]

    # -- the edge vocabulary -------------------------------------------------

    @property
    def relationship_anchors(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for name, spec in self._rels.items():
            if not isinstance(spec, Mapping):
                continue
            tokens = _tokens(spec.get("anchors"))
            out[str(name)] = {
                "keywords": tokens,
                "signal_strength": float(spec.get("signal_strength", 0.0) or 0.0),
                "enabled": bool(tokens),
                "source": [str(t) for t in (spec.get("subject_types") or ())],
                "target": [str(t) for t in (spec.get("object_types") or ())],
                "symmetric": bool(spec.get("symmetric", False)),
                "protagonist_role": spec.get("protagonist_role"),
                "definition": str(spec.get("definition") or ""),
            }
        return out

    @property
    def relationship_precision(self) -> dict[str, dict[str, Any]]:
        """Edge-side precision levers, both legal spellings normalised to one.

        A lever authored as a bare enum and a lever authored as a block mean
        the same thing; normalising here is what keeps every consumer from
        learning that a schema field has two spellings.
        """
        out: dict[str, dict[str, Any]] = {}
        for name in self._rels:
            block = self._rel_block(name).get("precision")
            if not isinstance(block, Mapping):
                continue
            levers: dict[str, Any] = {}
            for lever, raw in block.items():
                where = f"relationships.{name}.precision.{lever}"
                vocabulary = _declared_enum(
                    f"relationships.<REL_NAME>.precision.{lever}.enabled"
                ) or _declared_enum(f"relationships.<REL_NAME>.precision.{lever}")
                if isinstance(raw, Mapping):
                    entry = dict(raw)
                    if "enabled" in entry and vocabulary:
                        entry["enabled"] = _read_enum(
                            entry["enabled"], f"{where}.enabled", vocabulary
                        )
                    levers[str(lever)] = entry
                else:
                    levers[str(lever)] = {
                        "enabled": _read_enum(raw, where, vocabulary)
                        if vocabulary
                        else raw
                    }
            out[str(name)] = levers
        return out

    @property
    def relationship_formation(self) -> dict[str, dict[str, Any]]:
        """One formation policy block per predicate, every value checked.

        The sub-feature NAMES are closed too: a misspelled ``enumeration``
        would otherwise parse, arm nothing, and never announce itself — the
        declared-and-inert class this cutover exists to remove. Both the names
        and their vocabularies come from the dictionary, so a schema addition
        needs no edit here.
        """
        features = {
            path.rsplit(".", 1)[1]: path
            for path in declared_paths()
            if path.startswith("relationships.<REL_NAME>.formation.")
        }
        out: dict[str, dict[str, Any]] = {}
        for name in self._rels:
            block = self._rel_block(name).get("formation")
            if not isinstance(block, Mapping):
                continue
            checked: dict[str, Any] = {}
            for feature, raw in block.items():
                where = f"relationships.{name}.formation.{feature}"
                path = features.get(str(feature))
                if path is None:
                    raise MalformedArtifactError(
                        where, feature, tuple(sorted(features))
                    )
                word = raw.get("enabled") if isinstance(raw, Mapping) else raw
                vocabulary = _declared_enum(path)
                if word is not None and vocabulary:
                    _read_enum(word, where, vocabulary)
                checked[str(feature)] = raw
            out[str(name)] = checked
        return out

    @property
    def relationship_self_loop(self) -> dict[str, str]:
        vocabulary = _declared_enum("relationships.<REL_NAME>.self_loop")
        out: dict[str, str] = {}
        for name in self._rels:
            raw = self._rel_block(name).get("self_loop")
            if raw is None:
                continue
            out[str(name)] = _read_enum(
                raw, f"relationships.{name}.self_loop", vocabulary
            )
        return out

    @property
    def relation_kind(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for name in self._rels:
            raw = self._rel_block(name).get("relation_kind")
            if raw is None:
                continue
            out[str(name)] = str(raw)
        return out

    @property
    def predicate_exclusions(self) -> dict[str, list[str]]:
        """``excludes`` per predicate, in the ARTIFACT's own block order.

        Order is part of the value — the schema resolves ties first-listed-
        wins — so every predicate is present including those declaring none,
        and a caller that sorts this mapping loses the tie-break.
        """
        return {
            str(name): [
                str(e) for e in ((spec or {}).get("excludes") or ())
            ]
            for name, spec in self._rels.items()
            if isinstance(spec, Mapping)
        }

    @property
    def extraction_hints(self) -> dict[str, dict[str, str]]:
        out: dict[str, dict[str, str]] = {}
        for name, spec in self._rels.items():
            if not isinstance(spec, Mapping):
                continue
            hints = spec.get("extraction_hints")
            if not isinstance(hints, Mapping):
                continue
            out[str(name)] = {str(k): str(v) for k, v in hints.items()}
        return out

    @property
    def negation_markers(self) -> list[str]:
        out: list[str] = []
        for spec in self._rels.values():
            if isinstance(spec, Mapping):
                out.extend(_tokens(spec.get("negation")))
        return sorted(set(out))

    # -- the protagonist -----------------------------------------------------

    @property
    def protagonist_declaration(self) -> dict[str, str]:
        """``{"family": …, "subtype": …}`` — the subtype DECLARED, the family DERIVED.

        The artifact declares only the subtype. Which parent it hangs under is
        the registry's own statement, so reading it from ``children_by_parent``
        means the pair can never disagree with the ontology the same artifact
        ships. A declaration the registry does not place answers ``{}`` and the
        caller no-ops, rather than a family being invented for it.
        """
        subtype = str(
            (self._d.get("protagonist") or {}).get("declaration_type", "") or ""
        ).strip()
        if not subtype:
            return {}
        for parent, kids in self.children_by_parent.items():
            if subtype in kids:
                return {"family": parent.upper(), "subtype": subtype.upper()}
        return {}

    @property
    def self_reference_tokens(self) -> list[str]:
        seen: dict[str, None] = {}
        for entry in (self._d.get("protagonist") or {}).get("self_reference") or ():
            for token in _entry_tokens(entry):
                seen.setdefault(token, None)
        return list(seen)

    # -- the language pack, inlined -----------------------------------------

    @property
    def pack_blocks(self) -> list[str]:
        return sorted(str(k) for k in self._vocabulary)

    def pack_vocabulary(self, block: str) -> list[str]:
        """One named block of the inlined pack; ``[]`` for a block not inlined.

        The caller reports the empty answer as a no-op naming the block, and
        that is deliberately not silent: a sieve that could not run and a sieve
        that ran and found nothing are different runs.
        """
        values = self._vocabulary.get(block)
        if not values:
            return []
        if isinstance(values, Mapping):
            values = values.get("values") or []
        if isinstance(values, str):
            values = [values]
        return [str(v) for v in values]

    @property
    def protected_abbreviations(self) -> frozenset[str]:
        values = self.pack_vocabulary("abbreviations") + self.pack_vocabulary(
            "honorifics"
        )
        return frozenset(
            v.rstrip(".") for v in values if "." not in v.rstrip(".")
        )

    @property
    def multi_dot_abbreviations(self) -> frozenset[str]:
        return frozenset(
            v.rstrip(".")
            for v in self.pack_vocabulary("abbreviations")
            if "." in v.rstrip(".")
        )

    # -- per-genre toggles and the agentic slots ----------------------------

    @property
    def sections(self) -> dict[str, Any]:
        raw = self._d.get("sections")
        return dict(raw) if isinstance(raw, Mapping) else {}

    @property
    def agentic(self) -> dict[str, str]:
        """The guardrail slots, with the persona defaulting to the domain's
        own description — so no prompt text originates in the engine."""
        raw = self._d.get("agentic")
        out = (
            {str(k): str(v) for k, v in raw.items()}
            if isinstance(raw, Mapping)
            else {}
        )
        out.setdefault("persona", str(self._identity.get("description", "") or ""))
        return out

    def __getattr__(self, name: str) -> Any:
        """Anything the contract does not declare is ABSENT, never fabricated.

        This is what makes a dead field's read fail rather than return a
        plausible default. ``BasePlugin`` catches it earlier, at load — this is
        the backstop for a read the declaration did not mention.
        """
        raise AttributeError(
            f"{name!r} is not on the plugin-facing tunables contract "
            f"(domain-bundle schema v{domain_schema_version()}). Declared: "
            f"{', '.join(NATIVE_TUNABLE_NAMES)}."
        )


def read_compiled_artifact(path: str | Path) -> CompiledArtifactReader:
    """Load a compiled artifact from ``path`` into a :class:`CompiledArtifactReader`.

    The path is the CALLER's to choose — injected from environment or config at
    run time. This package ships no artifact and names none: kgspin-interface
    is domain-agnostic, and a default path here would be one consumer's domain
    wired into the contract layer.
    """
    source = Path(path)
    return CompiledArtifactReader(
        json.loads(source.read_text(encoding="utf-8")), source=str(source)
    )
