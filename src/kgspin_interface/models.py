"""Domain-model contracts — public surface for closed-source domain models.

A "domain model" is a neural artifact trained per-domain to perform a
specific extraction task. The training pipeline lives outside this repo
(labeler, master-data reconciliation, base-model selection, etc.); this
module defines only the **public
contract** that consumers in the cluster marshal against:

- ``kgspin-core`` invokes models at extraction time.
- The registry service registers and resolves model versions.
- ``kgspin-blueprint`` bundles declare model dependencies.
- A separate training pipeline produces the artifacts (out of scope here).

## Tasks

Every domain model implements exactly one **task** — what the model does:

- ``entity-recognition`` — given a span (or raw text + tokenizer for
  Zero-Index Recovery), classify whether it is an entity and what type.
  This is the only task with an implementation today.
- ``relation-extraction`` — given a span pair plus context, classify the
  relation type. *Stub for future tasks.*
- ``type-classification`` — given a confirmed entity, refine its subtype.
  *Stub.*
- ``coreference-resolution`` — given a span and a candidate antecedent,
  decide whether they corefer. *Stub.*
- ``span-segmentation`` — given raw text, propose token spans for
  downstream classification. *Stub.*

Output Pydantic models exist for all five tasks even though only
``entity-recognition`` is implemented today — this keeps the
protocol surface complete so a downstream task implementation lands
into a contract slot rather than expanding the surface incrementally.

## URI scheme

``model://<domain>/<task>/<version>``

- ``domain`` — e.g. ``"financial"``, ``"clinical"`` — matches
  ``Bundle.domain``.
- ``task`` — one of the five ``ModelTask`` literals above.
- ``version`` — semver string (``v0.2.1``); admin's registry maps to
  the actual weight artifact.

Example: ``model://financial/entity-recognition/v0.2.1``.

## Three-tier resolution

Runtime resolution stitches three YAML layers:

1. **PIPELINE YAML** carries per-task feature flags (``PipelineFeatures``
   in :mod:`kgspin_interface.pipelines`) — the operator's "do I want
   models on at all?" switch.
2. **BUNDLE YAML / domain YAML** declares dependencies
   (``model_dependencies`` in :mod:`kgspin_interface.bundle`) where each
   entry's ``spec`` is a semver range, exact version, or ``"latest"``.
3. **INSTALLATION YAML** carries optional per-deployment pins
   (``model_pins`` in :mod:`kgspin_interface.installation`) that override
   bundle-spec resolution for that deployment.

Runtime: pipeline flag → bundle dep → installation pin (if any) → admin
registry resolves to a concrete URI → core invokes. **If the model does
not exist or is not registered, runtime falls back gracefully to
non-model behavior (logged warning, NOT extraction failure).**

The actually-invoked models for each extraction are recorded in
``ExtractionProvenance.resolved_models`` (see
:mod:`kgspin_interface.provenance`) via ``ResolvedModelRef`` instances
defined below.

## Cross-references

- :mod:`kgspin_interface.bundle` — ``ModelDependency``.
- :mod:`kgspin_interface.pipelines` — ``PipelineFeatures``.
- :mod:`kgspin_interface.installation` — ``ModelPin``.
- :mod:`kgspin_interface.provenance` — ``ResolvedModelRef`` consumption.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ModelTask = Literal[
    "entity-recognition",
    "relation-extraction",
    "type-classification",
    "coreference-resolution",
    "span-segmentation",
]
"""Task vocabulary for domain models.

The set is intentionally closed at five entries; adding a sixth task
requires a design decision and a coordinated rollout across core (which
adds the invocation site), admin (which adds the registry route), and
the training pipeline (which produces the
artifact).
"""


class DomainModelDescriptor(BaseModel):
    """Registration record for a domain model in the admin registry.

    Admin's ``register_domain_model`` endpoint validates against this
    model. The descriptor is stamped at registration time and persists
    for the lifetime of the version; the weight artifact at the URI
    must remain reachable as long as any pipeline references this
    descriptor.

    The ``base_protocol_version`` field pins the kgspin-interface semver
    the model was built against — admin's ``doctor`` check rejects
    invocation when the running interface is incompatible.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    domain: str = Field(
        description=(
            "Domain identifier matching ``Bundle.domain`` "
            "(e.g. ``\"financial\"``, ``\"clinical\"``)."
        ),
    )
    task: ModelTask = Field(
        description=(
            "Task this model performs. One of the five ``ModelTask`` "
            "literals; see module docstring."
        ),
    )
    version: str = Field(
        description=(
            "Semver version of the model (``v0.2.1``). Bumps follow "
            "standard semver: additive output fields → minor; breaking "
            "schema or accuracy regression → major."
        ),
    )
    uri: str = Field(
        description=(
            "Canonical URI ``model://<domain>/<task>/<version>``. Admin "
            "validates the URI parses and matches the descriptor's "
            "``domain``/``task``/``version`` fields."
        ),
    )
    input_span_max_tokens: int = Field(
        ge=64,
        le=8192,
        description=(
            "Maximum tokens the model accepts in a single input span. "
            "Floor 64 (anything below cannot represent a meaningful "
            "context window); ceiling 8192 (the largest base-model "
            "context observed productive in practice)."
        ),
    )
    base_protocol_version: str = Field(
        description=(
            "kgspin-interface semver this model was built against. "
            "Admin's ``doctor`` check rejects invocation when the "
            "running interface major-version mismatches."
        ),
    )
    weight_signature: str = Field(
        description=(
            "Cryptographic signature of the weight artifact at the URI. "
            "Verified at load time (signing). The "
            "``ResolvedModelRef.weight_hash`` recorded at extraction "
            "time is independently the sha256 of the loaded bytes; the "
            "two are distinct fields with distinct purposes (signing "
            "vs. provenance reproducibility)."
        ),
    )


class EntityRecognitionOutput(BaseModel):
    """Per-span output of an ``entity-recognition`` model invocation.

    The implemented task. The ``type_scores`` map is a probability distribution
    over the bundle's entity-type vocabulary (keys must be valid
    ``EntityType.name`` values from the active bundle). ``confidence``
    is the model's overall calibrated confidence in the span being an
    entity (independent from the per-type scores' top-k mass).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    span_text: str = Field(
        description=(
            "The literal span text passed to the model. Round-trip-"
            "preserving so consumers can match back to the source "
            "without offset arithmetic."
        ),
    )
    char_offset: int = Field(
        ge=0,
        description=(
            "Zero-indexed character offset of ``span_text`` in the "
            "source document."
        ),
    )
    char_len: int = Field(
        ge=1,
        description=(
            "Character length of the span. ``char_offset + char_len`` "
            "is the exclusive end offset."
        ),
    )
    type_scores: dict[str, float] = Field(
        description=(
            "Per-entity-type score distribution. Keys must match valid "
            "``EntityType.name`` values from the active bundle (this "
            "layer enumerates none of them); values "
            "are unit-interval probabilities. Example shape: "
            "``{\"<TYPE_A>\": 0.83, \"<TYPE_B>\": 0.04}``."
        ),
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description=(
            "Calibrated overall confidence the span is an entity at "
            "all (independent of per-type score distribution). The "
            "Bundle's ``entity_confidence_floor`` gates whether this "
            "span survives downstream."
        ),
    )


class SpanRef(BaseModel):
    """Reference to a span within the source document.

    Shared by ``relation-extraction`` and ``coreference-resolution``
    output shapes. Two ``SpanRef`` instances refer to the same span iff
    ``char_offset`` and ``char_len`` are equal; ``span_text`` is
    advisory (round-trip-preserving) but not part of identity.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    span_text: str
    char_offset: int = Field(ge=0)
    char_len: int = Field(ge=1)


class RelationExtractionOutput(BaseModel):
    """Per-span-pair output of a ``relation-extraction`` model invocation.

    *Stub for the future task; not implemented yet.* The shape is
    pinned now so a future implementation lands into the contract
    rather than expanding the surface incrementally.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    subject_span: SpanRef = Field(
        description="Subject side of the candidate relation triple.",
    )
    object_span: SpanRef = Field(
        description="Object side of the candidate relation triple.",
    )
    relation_scores: dict[str, float] = Field(
        description=(
            "Per-relation-pattern score distribution. Keys must match "
            "valid ``RelationshipPattern.name`` values from the active "
            "bundle."
        ),
    )
    confidence: float = Field(
        ge=0.0,
        le=1.0,
        description=(
            "Calibrated overall confidence the pair forms a relation "
            "at all (independent of per-relation distribution)."
        ),
    )


class TypeClassificationOutput(BaseModel):
    """Per-entity output of a ``type-classification`` model invocation.

    *Stub for the future task; not implemented yet.* Refines a
    confirmed entity's subtype after entity-recognition has placed it
    in a parent ``EntityType``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    entity_span: SpanRef = Field(
        description="The confirmed entity span being subtyped.",
    )
    parent_type: str = Field(
        description=(
            "The parent ``EntityType.name`` already assigned. "
            "Subtype is selected from this parent's ``subtypes``."
        ),
    )
    subtype_scores: dict[str, float] = Field(
        description=(
            "Per-subtype score distribution. Keys must match valid "
            "``EntitySubtype.name`` values under ``parent_type`` from "
            "the active bundle."
        ),
    )
    confidence: float = Field(ge=0.0, le=1.0)


class CoreferenceResolutionOutput(BaseModel):
    """Per-mention-pair output of a ``coreference-resolution`` model
    invocation.

    *Stub for the future task; not implemented yet.* Decides
    whether two spans corefer (refer to the same underlying entity).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    mention_span: SpanRef = Field(
        description="The mention being resolved.",
    )
    antecedent_span: SpanRef | None = Field(
        default=None,
        description=(
            "The candidate antecedent. ``None`` when the model's "
            "verdict is 'no antecedent' (singleton mention)."
        ),
    )
    coreference_score: float = Field(
        ge=0.0,
        le=1.0,
        description=(
            "Calibrated probability that ``mention_span`` and "
            "``antecedent_span`` corefer. ``0.0`` when "
            "``antecedent_span`` is ``None``."
        ),
    )


class SpanSegmentationOutput(BaseModel):
    """Output of a ``span-segmentation`` model invocation over raw text.

    *Stub for the future task; not implemented yet.* Proposes
    candidate spans for downstream classification (Zero-Index Recovery
    extension of the entity-recognition contract).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    proposed_spans: tuple[SpanRef, ...] = Field(
        default=(),
        description=(
            "Ordered tuple of proposed spans. Empty tuple is valid "
            "(model abstained / found nothing)."
        ),
    )
    segmentation_score: float = Field(
        ge=0.0,
        le=1.0,
        description=(
            "Calibrated overall confidence in the proposed segmentation."
        ),
    )


class ResolvedModelRef(BaseModel):
    """Per-extraction provenance record for a model that was actually
    invoked.

    Captured into ``ExtractionProvenance.resolved_models`` (see
    :mod:`kgspin_interface.provenance`) for each model invocation that
    actually ran during an extraction. Distinct from
    ``DomainModelDescriptor`` (which is registry-side metadata at
    registration time) — ``ResolvedModelRef`` records what *actually*
    happened at extraction time.

    The ``training_manifest_uri`` points to the training-side
    reproducibility manifest produced by the closed training
    pipeline. Reproducing the model from training inputs is out of
    scope for this repo; recording the reference is in scope.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    task: ModelTask = Field(
        description=(
            "Task the resolved model performed. One of the five "
            "``ModelTask`` literals."
        ),
    )
    uri: str = Field(
        description=(
            "Concrete invoked URI ``model://<domain>/<task>/<version>``. "
            "After resolution from bundle spec / installation pin / "
            "admin registry — the ``latest`` and semver-range tokens are "
            "already collapsed to a concrete version here."
        ),
    )
    weight_hash: str = Field(
        description=(
            "sha256 hex of the loaded model weights. Captured at "
            "load time so reproducibility is verifiable independent of "
            "the registry pointer (which could be repointed)."
        ),
    )
    training_manifest_uri: str = Field(
        description=(
            "Reference to the training-side reproducibility "
            "manifest for this model version. Format depends on the "
            "producer's manifest scheme (out of scope here)."
        ),
    )


__all__ = [
    "ModelTask",
    "DomainModelDescriptor",
    "SpanRef",
    "EntityRecognitionOutput",
    "RelationExtractionOutput",
    "TypeClassificationOutput",
    "CoreferenceResolutionOutput",
    "SpanSegmentationOutput",
    "ResolvedModelRef",
]
