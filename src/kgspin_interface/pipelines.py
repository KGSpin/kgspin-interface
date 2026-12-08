"""Pipeline config contract — runtime-loadable extractor specifications.

A pipeline YAML parses into one of eight frozen pydantic subclasses, each
keyed by the top-level ``extractor`` discriminator field:

    extractor: "discovery_rapid"      → DiscoveryRapidExtractorConfig
    extractor: "discovery_balanced"   → DiscoveryBalancedExtractorConfig
    extractor: "discovery_deep"       → DiscoveryDeepExtractorConfig
    extractor: "fan_out_rapid"        → FanOutRapidExtractorConfig
    extractor: "fan_out_balanced"     → FanOutBalancedExtractorConfig
    extractor: "fan_out_deep"         → FanOutDeepExtractorConfig
    extractor: "agentic_flash"        → AgenticFlashExtractorConfig
    extractor: "agentic_analyst"      → AgenticAnalystExtractorConfig

The extractor names follow ONE canonical convention: ``<mode>_<tier>``
(noun_adjective). The earlier names (``fan_out``, ``discovery_rapid`` as
the old balanced tier) and the adjective_noun names
(``rapid_discovery``, ``rapid_fan_out``, ``deep_fan_out``) were
collapsed into the 6-cell canonical matrix below.

Since 0.19.0 retired names have back-compat aliases: an alias-less
rename breaks downstream consumers that hold the old pipeline refs. The
vocabulary is now owned by :mod:`kgspin_interface.extractor_tags`
(enumerated ``ExtractorTag`` + versioned constant set), retired tags
resolve through ``EXTRACTOR_TAG_ALIASES`` for one deprecation window
(``load_pipeline_config`` applies the map, with a DeprecationWarning),
and renames follow the ownership contract in
``docs/architecture/extractor-tag-vocabulary.md``. Each Literal below
still accepts exactly one canonical value — aliasing happens at the
loader, never inside the union.

|                | rapid              | balanced              | deep              |
|----------------|--------------------|-----------------------|-------------------|
| discovery mode | discovery_rapid    | discovery_balanced    | discovery_deep    |
| fan_out mode   | fan_out_rapid      | fan_out_balanced      | fan_out_deep      |

The
``fan_out_trained`` family + ``discovery_*_trained`` variants and their
``PipelineFeatures.entity_recognition_*`` toggles were retired (kgspin-
interface 0.13.0). The vanilla balanced-fan-out extractor with the
corrected GLiNER label seam is the production NER path. Bundles that
previously populated ``entity_recognition_model`` may keep the field
set as a future GLiNER fine-tune hook; nothing in kgspin-core 0.x
reads it for now.

``PipelineConfig`` is a :class:`pydantic.TypeAdapter`-addressable
discriminated union over those eight subclasses. Consumers load via::

    from kgspin_interface import PipelineConfig, load_pipeline_config

    cfg = load_pipeline_config(raw_dict)  # returns the concrete subclass
    match cfg:
        case FanOutBalancedExtractorConfig(): ...
        case AgenticFlashExtractorConfig():   ...

The YAML is the sole authority for extraction logic: which extractor
class core instantiates, and the per-extractor parameters that class
consumes. No strategy-string dispatch, no overlay-into-bundle merge,
no caller-side ``execution_strategy`` monkey-patching. Core's
``run_pipeline(pipeline_config_ref=...)`` is the only dispatch path.

Schema version 2. Schema 1
(stages-based shape) is retired with no backwards-compatibility shim.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from kgspin_interface.extractor_tags import (
    EXTRACTOR_TAG_ALIASES,
    resolve_extractor_tag,
)

# ---------------------------------------------------------------------------
# Shared building blocks
# ---------------------------------------------------------------------------


class PreprocessorSpec(BaseModel):
    """One preprocessor entry in the pre/post chain.

    Name is a plugin identifier core resolves against its preprocessor
    registry. ``file_types`` restricts the entry to documents whose
    source extension matches; an empty list means "any".
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    phase: Literal["pre", "post"]
    description: str | None = None
    file_types: list[str] = Field(default_factory=list)


class PipelineFeatures(BaseModel):
    """Per-task feature flags for domain-model invocation.

    Layer 1 of the three-tier domain-model resolution
    (see :mod:`kgspin_interface.models`):

    1. **PIPELINE YAML** (these flags) — operator's "do I want models
       on at all?" switch.
    2. Bundle dependencies declare what model is needed.
    3. Installation pins (optional) override bundle's spec per
       deployment.

    All flags default ``False`` so existing pipeline YAMLs without a
    ``features`` block keep their pre-models behavior verbatim. Flipping
    a flag to ``True`` means: "for the matching task, attempt to invoke
    a registered domain model; fall back gracefully (logged warning,
    NOT extraction failure) if the bundle declares no dependency or
    admin's registry has no matching version."

    The five flags map 1-to-1 onto the five ``ModelTask`` literals; only
    ``use_entity_recognition_model`` has an implementation in
    core. The other four flags exist on the contract surface so a
    future task implementation lands into a contract slot rather than
    expanding the surface incrementally.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    use_entity_recognition_model: bool = Field(
        default=False,
        description=(
            "Enable invocation of the registered ``entity-recognition`` "
            "domain model for the active bundle's domain. Only "
            "this flag has a core-side implementation."
        ),
    )
    use_relation_extraction_model: bool = Field(
        default=False,
        description=(
            "Enable invocation of the registered ``relation-extraction`` "
            "domain model. *Stub flag — not implemented yet.*"
        ),
    )
    use_type_classification_model: bool = Field(
        default=False,
        description=(
            "Enable invocation of the registered "
            "``type-classification`` domain model. *Stub flag — not "
            "implemented yet.*"
        ),
    )
    use_coreference_resolution_model: bool = Field(
        default=False,
        description=(
            "Enable invocation of the registered "
            "``coreference-resolution`` domain model. *Stub flag — not "
            "implemented yet.*"
        ),
    )
    use_span_segmentation_model: bool = Field(
        default=False,
        description=(
            "Enable invocation of the registered ``span-segmentation`` "
            "domain model. *Stub flag — not implemented yet.*"
        ),
    )



class ExtractorConfigBase(BaseModel):
    """Envelope shared by every extractor's config.

    Concrete subclasses add their own ``extractor`` literal discriminator
    plus strategy-specific fields. Admin's
    ``PipelineConfigMetadata.name`` / ``version`` mirror the ``name`` and
    ``version`` here; the pair forms admin's resource identity
    ``pipeline_config:<name>:<version>``.

    ``features`` (added in 0.9.0)
    carries per-task domain-model feature flags. Default is the
    all-False ``PipelineFeatures()`` — existing pipeline YAMLs without
    a ``features`` block validate unchanged.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    schema_version: int = 2
    name: str
    version: str
    description: str
    preprocessors: list[PreprocessorSpec] = Field(default_factory=list)
    diagnostics: dict[str, Any] = Field(default_factory=dict)
    features: PipelineFeatures = Field(
        default_factory=PipelineFeatures,
        description=(
            "Per-task domain-model feature flags. See "
            ":class:`PipelineFeatures` and the three-tier resolution in "
            ":mod:`kgspin_interface.models`."
        ),
    )


# ---------------------------------------------------------------------------
# Zero-LLM extractors — 6 canonical pipelines (2×3 S/M/L matrix)
# ---------------------------------------------------------------------------


class _ZeroLLMExtractorBase(ExtractorConfigBase):
    """Common fields for the six zero-LLM extractors.

    Abstract in intent only — the concrete subclasses differ by their
    ``extractor`` discriminator literal and may add extractor-specific
    fields (peer promotion, resurrection thresholds, etc.).

    Uses ``extra="forbid"``: the previous ``extra="allow"`` was
    masking typos in pipeline YAMLs (e.g., ``confidence_threshhold``)
    and allowing zombie fields to persist without being consumed. New
    knobs now require an explicit schema update + version bump
    (cross-repo schema evolution).

    ``linguistic_schema`` is the canonical home for the pipeline's
    linguistic-schema selector. The bundle-side ``Bundle.linguistic_schema``
    is a deprecated read-only mirror retained for round-trip fidelity
    with on-disk SCHEMA_V2 bundles; consumers read it from here.

    ``confidence_threshold`` and ``q_head_threshold`` were removed;
    the canonical home is
    ``Bundle.confidence_threshold`` / ``Bundle.q_head_threshold``
    (DOMAIN, workflow-editable per domain). Their previous seam defaults of
    0.5 / 0.7 are obsoleted in favor of the bundle defaults of 0.70 / 0.85.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    linguistic_schema: str = "v7.1"


class DiscoveryRapidExtractorConfig(_ZeroLLMExtractorBase):
    """Rapid Discovery — spaCy producer only + 5-rule L-Module tail.

    The lightest discovery pipeline: phase-1 producer ``[spaCy]``,
    zero phase-2 enrichers, the 5 decomposed L-Module rules
    as collapse rules. No harvester, no GST.
    """

    extractor: Literal["discovery_rapid"]


class DiscoveryBalancedExtractorConfig(_ZeroLLMExtractorBase):
    """Balanced Discovery — spaCy NER + greedy harvester + GST.

    Mid-tier discovery: spaCy + GreedyHarvester + GST. No GLiREL /
    NLI / pairwise. The original ``discovery_rapid`` pipeline
    renamed to its strict S/M/L slot.
    """

    extractor: Literal["discovery_balanced"]


class DiscoveryDeepExtractorConfig(_ZeroLLMExtractorBase):
    """Deep Discovery — GLiNER + GLiREL + NLI + pairwise rescan, zero tokens.

    The full deterministic pipeline; slower than balanced, richer edge
    coverage. No LLM.
    """

    extractor: Literal["discovery_deep"]


class FanOutRapidExtractorConfig(_ZeroLLMExtractorBase):
    """Rapid Fan-out — spaCy producer only + anchor-aware rule.

    The fan-out variant of ``discovery_rapid``: phase-1 producer
    ``[spaCy]``, zero phase-2 enrichers, anchor-aware
    ``FanOutTypeResolutionRule`` collapse rule. No harvester.
    """

    extractor: Literal["fan_out_rapid"]


class FanOutBalancedExtractorConfig(_ZeroLLMExtractorBase):
    """Balanced Fan-out — greedy-slug deterministic extraction, zero tokens.

    spaCy NER + harvester-injected slugs + optional GLiREL head, no LLM.
    Highest-throughput discovery path for documents where coverage
    matters more than precision. The original ``fan_out``
    pipeline renamed to its strict S/M/L slot.
    """

    extractor: Literal["fan_out_balanced"]


class FanOutDeepExtractorConfig(_ZeroLLMExtractorBase):
    """Deep Fan-out — GLiNER producer + 3 enrichers + 5-rule L-Module.

    The fan-out variant of ``discovery_deep``: phase-1 producer
    ``[GLiNER]``, phase-2 enrichers ``[GLiREL, NLI, pairwise]``, plus
    the 5 decomposed L-Module rules + anchor binding. Exercises all 4
    adapter shells live (the producer/enricher protocol's true
    integration test).
    """

    extractor: Literal["fan_out_deep"]


# ---------------------------------------------------------------------------
# LLM-driven extractors
# ---------------------------------------------------------------------------


class AgenticFlashExtractorConfig(ExtractorConfigBase):
    """LLM Full Shot — single-prompt extraction over the whole document.

    Chunks into ``chunk_max_chars`` windows with ``chunk_overlap``
    fractional overlap when the document exceeds the prompt budget.
    Core's ``AgenticFlashExtractor`` consumes this config and the
    caller-supplied backend — no stages list, no fusion policy, just
    the fields below.

    ``max_tokens`` defaults to ``None`` — the backend falls through to
    the model's own default output budget (much larger than any hard
    cap we would set). Override only when the operator wants to cap
    cost / latency explicitly.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    extractor: Literal["agentic_flash"]
    prompt_template: str
    # Bounds (0.19.0) are UNIVERSAL
    # invariants only — what is true for
    # every conceivable config, not tenant defaults:
    # - max_tokens: a zero/negative output budget is meaningless.
    # - temperature: negative is undefined; no current vendor API
    #   accepts > 2.0 (2.0 is the loosest vendor max), so above that is
    #   unreachable, not exotic.
    # - chunk_max_chars: a zero/negative window breaks chunking
    #   arithmetic outright.
    # - chunk_overlap: negative disables overlap arithmetic silently;
    #   >= 1.0 makes the chunk window non-advancing (the sibling
    #   installation-layer field documents "overlap=1.0 would loop
    #   forever"). The installation layer's tighter le=0.5 is a
    #   deployment default, NOT universal — deliberately not copied.
    # - retry_on_parse_error: a negative retry count is meaningless.
    max_tokens: int | None = Field(default=None, ge=1)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    chunk_max_chars: int = Field(default=30000, ge=1)
    chunk_overlap: float = Field(default=0.10, ge=0.0, lt=1.0)
    retry_on_parse_error: int = Field(default=1, ge=0)


class AgenticAnalystExtractorConfig(ExtractorConfigBase):
    """LLM Multi-Stage — chunked H-module / L-module with carry-forward.

    H-module maintains a running entity map across chunks; L-module
    reconciles into the final entity+relationship set. Two separate
    prompt templates because the stages differ materially in their
    inputs.

    ``max_tokens`` defaults to ``None`` — the backend falls through to
    the model's own default output budget.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    extractor: Literal["agentic_analyst"]
    h_module_prompt_template: str
    l_module_prompt_template: str
    # Universal-invariant bounds — see the rationale comment on
    # AgenticFlashExtractorConfig (0.19.0).
    max_tokens: int | None = Field(default=None, ge=1)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    chunk_max_chars: int = Field(default=12000, ge=1)
    chunk_overlap: float = Field(default=0.05, ge=0.0, lt=1.0)
    retry_on_parse_error: int = Field(default=1, ge=0)


# ---------------------------------------------------------------------------
# Discriminated union — the canonical YAML type
# ---------------------------------------------------------------------------


PipelineConfig = Annotated[
    DiscoveryRapidExtractorConfig | DiscoveryBalancedExtractorConfig | DiscoveryDeepExtractorConfig | FanOutRapidExtractorConfig | FanOutBalancedExtractorConfig | FanOutDeepExtractorConfig | AgenticFlashExtractorConfig | AgenticAnalystExtractorConfig,
    Field(discriminator="extractor"),
]
"""Discriminated union over all extractor configs.

``TypeAdapter(PipelineConfig).validate_python(raw)`` selects the correct
concrete subclass based on the ``extractor`` field. ``load_pipeline_config``
below is the recommended entry point — it adds an actionable error
message when the discriminator is missing or unknown.
"""


_PIPELINE_CONFIG_ADAPTER: TypeAdapter[Any] = TypeAdapter(PipelineConfig)


class PipelineConfigError(ValueError):
    """Raised when a pipeline YAML cannot be parsed into one of the
    eight extractor configs."""


def load_pipeline_config(raw: dict[str, Any]) -> ExtractorConfigBase:
    """Parse ``raw`` into the concrete ``*ExtractorConfig`` subclass.

    Surfaces a focused error when the ``extractor`` discriminator is
    missing or not one of the registered literals, so operators see
    the mismatch against the authored YAML rather than a generic
    pydantic validation dump.

    Retired extractor tags (0.19.0):
    a discriminator found in ``EXTRACTOR_TAG_ALIASES`` (e.g. the retired
    ``fan_out``) is rewritten to its canonical successor before
    validation, with a ``DeprecationWarning`` — legacy YAML keeps
    loading for one deprecation window instead of hard-failing. The
    input mapping is not mutated.
    """
    if not isinstance(raw, dict):
        raise PipelineConfigError(
            f"pipeline YAML must parse to a mapping; got {type(raw).__name__}"
        )
    if "extractor" not in raw:
        raise PipelineConfigError(
            "pipeline YAML missing required 'extractor' discriminator "
            "field. Must be one of: discovery_rapid, discovery_balanced, "
            "discovery_deep, fan_out_rapid, fan_out_balanced, "
            "fan_out_deep, agentic_flash, agentic_analyst."
        )
    if raw["extractor"] in EXTRACTOR_TAG_ALIASES:
        # resolve_extractor_tag emits the DeprecationWarning.
        raw = {**raw, "extractor": resolve_extractor_tag(raw["extractor"]).value}
    try:
        return _PIPELINE_CONFIG_ADAPTER.validate_python(raw)
    except Exception as exc:
        raise PipelineConfigError(
            f"pipeline YAML validation failed for extractor="
            f"{raw.get('extractor')!r}: {exc}"
        ) from exc


__all__ = [
    "PreprocessorSpec",
    "PipelineFeatures",
    "ExtractorConfigBase",
    "DiscoveryRapidExtractorConfig",
    "DiscoveryBalancedExtractorConfig",
    "DiscoveryDeepExtractorConfig",
    "FanOutRapidExtractorConfig",
    "FanOutBalancedExtractorConfig",
    "FanOutDeepExtractorConfig",
    "AgenticFlashExtractorConfig",
    "AgenticAnalystExtractorConfig",
    "PipelineConfig",
    "PipelineConfigError",
    "load_pipeline_config",
]
