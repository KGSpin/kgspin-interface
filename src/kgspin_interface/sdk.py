"""kgspin_interface.sdk — the one public module other repos import from.

Every name another kgspin repo may import from kgspin-interface is re-exported here.
The set is the union of

* every name a sibling repo imports today (census of 2026-11-13 over each sibling's
  ``src/``, ``scripts/``, ``demos/`` and plugin ``src/`` trees), and
* the pinned public surface ``kgspin_interface.__all__`` (what this repo offers).

This module only re-exports: it defines no behaviour and changes no import path.
``from kgspin_interface import X`` and ``from kgspin_interface.<module> import X`` keep
working exactly as before; ``from kgspin_interface.sdk import X`` is the same object.

Every exported name has documentation: its own docstring, or — for constants, ``Literal``
and ``Annotated`` aliases and the few classes that carry none — a one-line entry in
:data:`DOCS`. :func:`describe` returns either. ``tests/test_sdk_and_entry_points.py``
fails on an exported name with neither, and ``docs/ENTRY-POINTS.md`` is generated from
them by ``scripts/gen_entry_points_doc.py``.

Importing this module also loads ``kgspin_interface.join_spec``, ``kgspin_interface.testing``
and ``kgspin_interface.text.normalize`` (``import kgspin_interface`` does not). None adds a
hard dependency: ``text.normalize`` imports BeautifulSoup lazily.
"""

from __future__ import annotations

import types as _types

from kgspin_interface import (  # noqa: F401
    ALIAS_GROW_OP,
    BINDING_BASES,
    BINDING_ROLES,
    BINDING_RULES,
    BINDING_STATES,
    CANDIDATE_ORIGINS,
    CHUNK_FORMAT_VERSION,
    COMPILED_LISTS_CONTRACT_DIGEST,
    COMPILED_LISTS_MODELS,
    DISCRIMINATOR_RULES,
    DOCUMENT_FETCHER_CONTRACT_VERSION,
    DOMAIN_ONTOLOGY_FIELD,
    DOMAIN_ONTOLOGY_SECTIONS,
    EVIDENCE_REASONS,
    EVIDENCE_SOURCES,
    EVIDENCE_STATUSES,
    EXTRACTION_FLAG_NAMES,
    EXTRACTION_FLAG_PREFIX,
    EXTRACTION_RECORD_FORMAT_VERSION,
    EXTRACTOR_TAG_ALIASES,
    EXTRACTOR_TAG_VOCABULARY_VERSION,
    FACT_CONTAINER_KEYS,
    FLOW_IDENTITY_PATHS,
    FOUR_SECTION_MISMATCH,
    GOLD_SCHEMA_CURRENT,
    GOLD_SCHEMA_VERSIONS,
    GROWN_ALIAS_KIND,
    GROWN_AUTHORITY,
    GROWTH_CANDIDATE_CEILING,
    GROWTH_EDIT_OPS,
    GROWTH_INPUT_FORMAT,
    GROWTH_LOG_OPS,
    GROWTH_MODES,
    GROWTH_OUTPUT_FORMAT,
    GROWTH_RANKINGS,
    GROWTH_REASONS,
    GROWTH_REFUSAL_REASONS,
    GROWTH_SETTINGS_FORMAT,
    GROWTH_STEP_OPS,
    GROWTH_STEP_RULES,
    GROWTH_STEPS,
    HOLD_MIN_RELATIONSHIPS,
    IDENTITY_STATUSES,
    INSTALLATION_CONFIG_SCHEMA,
    INSTALLATION_CONFIG_SCHEMA_V1,
    LINK_CLASSES,
    LIST_ENTRY_TYPES,
    LIST_FIELDS_KEY,
    MASTER_BINDING_FORMAT_VERSION,
    MASTER_BINDING_MECHANISM,
    MASTER_BINDING_STAGE,
    MASTER_CONTRACT_DIGEST,
    MASTER_CREATE_OP,
    MASTER_GROWTH_FORMAT_VERSION,
    MASTER_GROWTH_VALUES,
    MASTER_SNAPSHOT_FORMAT_VERSION,
    MASTER_VERSION_CURRENT_POINTER,
    MATCH_MARGIN_PPM,
    METADATA_BASES,
    NATIVE_TUNABLE_NAMES,
    NATIVE_TUNABLES,
    NATIVE_TUNABLES_BY_NAME,
    ORIGIN_INLINE,
    ORIGINS_REQUIRED_FROM_SCHEMA,
    ORIGINS_SUFFIX,
    PIPELINE_CONFIG_SCHEMA_VERSION,
    PPM,
    PROVENANCE_DIST_PREFIX,
    PROVENANCE_UNRESOLVABLE_PREFIX,
    PROVISIONAL_AUTHORITY,
    REMOVED_SUFFIX,
    SCHEMA_V2,
    SCOPE_KEY_LENGTH,
    SCORE_KINDS,
    SECTIONS_WITH_CORE_READER,
    SELF_REF_TYPE,
    SHORT_NAME_MAX_TOKENS,
    SOURCE_LINK_FORMAT_VERSION,
    SPAN_BASES,
    TARGET_KINDS,
    UNPLACED_ORDINAL,
    UNTYPED_COMPACT,
    AdmissionSettings,
    AdmissionTest,
    AffectedDocument,
    AgenticAnalystExtractorConfig,
    AgenticFlashExtractorConfig,
    Alias,
    AliasNotFoundError,
    AliasRegistryUnreachableError,
    AssertionModality,
    AssertionPolarity,
    AssertionQuantification,
    AssertionSemantics,
    BackendFactory,
    BackendResult,
    BasePlugin,
    BindingBasis,
    BindingCandidate,
    BindingEvidence,
    BindingExport,
    BindingRole,
    BindingRule,
    BindingState,
    BundleCompiledMetadata,
    BundleSourceYamlMetadata,
    CandidateLookup,
    CandidateOrigin,
    CandidateScore,
    CandidateSourceInfo,
    CandidateStore,
    Chunk,
    CommonNounRoles,
    CompiledArtifact,
    CompiledArtifactReader,
    CompiledField,
    CompiledListField,
    CompiledListsRecord,
    CompiledMapField,
    CompiledSingleField,
    CoreferenceResolutionOutput,
    CorpusDocumentMetadata,
    CorroborationStatus,
    CustomPointer,
    DeclaredAttribute,
    DeclaredFieldType,
    DiscoveryBalancedExtractorConfig,
    DiscoveryDeepExtractorConfig,
    DiscoveryRapidExtractorConfig,
    DiscriminatorRule,
    DocumentFetcher,
    DocumentMetadata,
    DocumentReferenceSet,
    DomainModelDescriptor,
    DomainOntology,
    EdgeDirection,
    Entity,
    EntityRecognitionOutput,
    EvidenceProvenance,
    EvidenceReason,
    EvidenceSource,
    EvidenceStatus,
    ExtractionFlags,
    ExtractionMethod,
    ExtractionProvenance,
    ExtractionRecord,
    ExtractionRecordFormatError,
    ExtractorConfigBase,
    ExtractorTag,
    FactAssertion,
    FanOutBalancedExtractorConfig,
    FanOutDeepExtractorConfig,
    FanOutRapidExtractorConfig,
    FetchConfig,
    FetcherContext,
    FetcherError,
    FetcherMetadata,
    FetcherNotFoundError,
    FetchError,
    FetchPermanentError,
    FetchResult,
    FetchTransientError,
    FieldKind,
    FilePointer,
    FlowIdentity,
    FrontierToken,
    GoldDataFetcher,
    GoldDataInline,
    GoldDataNone,
    GoldDataRegistered,
    GoldDoc,
    GoldFact,
    GoldMember,
    GoldSchemaError,
    GraphBackendAdapterError,
    GraphBackendMetadata,
    GraphBackendNotFoundError,
    GraphBackendRecord,
    GraphBackendRegistrar,
    GraphBackendRegistryUnreachableError,
    GraphCacheKey,
    GraphEdgeView,
    GraphNodeView,
    GraphQuery,
    GraphScope,
    GraphSource,
    GraphStore,
    GraphStoreResolver,
    GraphView,
    GraphWithProvenance,
    GroundTruthSet,
    GrowLiveSSEEvent,
    GrowStage,
    GrowthCandidate,
    GrowthCandidateSet,
    GrowthDecision,
    GrowthEditOp,
    GrowthInput,
    GrowthLogEntryRef,
    GrowthMode,
    GrowthOutput,
    GrowthRanking,
    GrowthReason,
    GrowthRefusalReason,
    GrowthRefused,
    GrowthStep,
    GrowthWrite,
    HeldEvidence,
    HeldRow,
    HierarchyDeclaration,
    HttpsPointer,
    IdentifierMatch,
    IdentityStatus,
    IncidenceStoreStats,
    InstallationConfig,
    InstallationConfigError,
    InstallationConfigMetadata,
    InstallationConfigVersion,
    InvocationSpec,
    JsonMetadataContainer,
    KGSpinInterfaceError,
    KnownOrganizationsPromotion,
    LanderResult,
    LegalFormEntry,
    LexicalCueTargetTypes,
    LinkClass,
    LinkDecision,
    LinkScope,
    ListEntry,
    ListEntryOrigin,
    ListEntryType,
    ListFileRead,
    ListReference,
    LLMAliasRecord,
    LLMAliasResolver,
    MainEntityDeclarationSubtype,
    MakerCount,
    MakerObservation,
    MalformedArtifactError,
    MasterAliasChange,
    MasterBinding,
    MasterCurrentPointer,
    MasterDiff,
    MasterDiffImpact,
    MasterGrowth,
    MasterGrowthSettings,
    MasterSetRef,
    MasterSnapshot,
    MasterSourceProgram,
    MasterSourceRef,
    MasterStateRef,
    MatchSettings,
    Mention,
    MentionIncidence,
    MentionOccurrence,
    MentionVoteProvenance,
    MetadataBasis,
    ModelBackend,
    ModelDependency,
    ModelPin,
    ModelReference,
    ModelTask,
    NativeTunable,
    NeedsFetchEvent,
    NeighborhoodQuery,
    NeighborhoodView,
    NewSourceGraphEvent,
    OffersRule,
    PatternEntry,
    PatternNegatives,
    PayloadRef,
    PipelineConfig,
    PipelineConfigError,
    PipelineConfigMetadata,
    PipelineFeatures,
    PluginContext,
    PluginMetadata,
    Pointer,
    PreprocessingError,
    PreprocessorSpec,
    ProgressEvent,
    PromotionApproval,
    PromotionFloorRow,
    PromotionReadoutRef,
    PromotionReceipt,
    PromptTemplateMetadata,
    ProtectedTargets,
    ProtocolMismatchError,
    Provenance,
    ProvenanceStamp,
    ProvenanceTriple,
    ProvisionalKey,
    RankingUsed,
    RawDocKey,
    ReadOnlyResourceRegistry,
    ReadWriteResourceRegistry,
    RecordStatus,
    RelationExtractionOutput,
    Relationship,
    RelationshipDetail,
    RemovedEntry,
    ReplaceDocumentResult,
    ReplaceRetryExhausted,
    ResolvedModelRef,
    ResolverStamp,
    Resource,
    ResourceKind,
    ResourceMetadataValidationError,
    ResourceRegistryClient,
    ResourceStatus,
    RuleProvenanceSummary,
    S3Pointer,
    ScoreKind,
    ScoreScale,
    SectionDisposition,
    SectionSpec,
    SelectivityTypes,
    SidecarCorrupt,
    SidecarMissing,
    SieveRoleSpec,
    SieveRoleTypes,
    SourceCapability,
    SourceDocumentMetadata,
    SourceInfo,
    SourceKind,
    SourceLink,
    SourceLinkStore,
    SourceSpan,
    SpanBasis,
    SpanRef,
    SpanSegmentationOutput,
    SpanStatus,
    SubtypeRefinement,
    TargetKind,
    TextMatchQuery,
    TextMatchView,
    Timestamp,
    TruePositive,
    TrustFilter,
    TuningRunGoldData,
    TuningRunInputs,
    TuningRunMetadata,
    TuningRunOutputs,
    TuningRunStatus,
    TypeClassificationOutput,
    TypeFamilies,
    TypeMetadataContainer,
    TypePromotion,
    TypePromotionRule,
    TypeSignatureTargets,
    UndeclaredContractFieldError,
    UnknownFormatVersion,
    UnknownSchemaVersionError,
    __version__,
    archived_schema_versions,
    assert_plugin_contract,
    assert_schema_compatible,
    assert_schema_version_archived,
    binding_state_summary,
    build_graph_store,
    bundle_compiled_id,
    bundle_source_id,
    cancelled_values,
    candidate_order_key,
    canonical_json_bytes,
    canonical_json_hash,
    check_impact_against_diff,
    check_promotion_chain,
    check_receipt_against_manifest,
    compiled_list_field_hash,
    compiled_lists_contract_digest,
    compiled_lists_field_sets,
    compiled_lists_payload,
    compiled_lists_record_of,
    compound_key,
    corpus_document_id,
    declared_field_types_from_schema,
    declared_list_fields_of_schema,
    declared_paths,
    derive_default_fetcher_pointer,
    describe_compiled_lists_drift,
    detect_schema,
    discriminator_digest,
    domain_schema_version,
    fetcher_id,
    graph_backend_id,
    grown_master_id,
    growth_decision_id,
    growth_decision_input_conflict,
    installation_config_id,
    is_binding_state_summary,
    is_declared_path,
    is_reference_content,
    landers,
    legal_form_key,
    load_pipeline_config,
    master_alias_change_id,
    master_binding_link_decision,
    master_contract_field_sets,
    master_diff_id,
    master_growth_settings_hash,
    master_set_export_hash,
    master_snapshot,
    master_snapshot_id,
    master_version_problem,
    migrate_v1_fact,
    normalise_fact,
    origins_required,
    parse_file_id,
    parse_list_reference,
    parse_provisional_id,
    path_value_type,
    pipeline_config_id,
    pipelines,
    plugin_id,
    promotion_receipt_id,
    prompt_template_id,
    provisional_id,
    provisional_local_id,
    rank_candidates,
    raw_name_of,
    read_bundle_compiled_lists,
    read_compiled_artifact,
    read_compiled_field,
    read_compiled_lists,
    read_gold,
    read_lists_mapping,
    resolve_extractor_tag,
    resolve_master_growth,
    scope_key,
    serialize_gated,
    sha256_file,
    sha256_hex,
    source_kind,
    source_score_ppm,
    tuning_run_id,
    type_family_of,
    typed_metadata,
    undeclared_tunables,
    validate_bundle_regex,
    validate_pipeline_bundle,
)

# Imported by sibling repos from the submodule (not in ``kgspin_interface.__all__``).
from kgspin_interface.bundle import (  # noqa: F401
    AnchorKeywords,
    Bundle,
    EntitySubtype,
    EntityType,
    RelationshipPattern,
)

# Imported by sibling repos from the submodule (not in ``kgspin_interface.__all__``).
from kgspin_interface.exceptions import (  # noqa: F401
    JoinSpecValidationError,
)

# Imported by sibling repos from the submodule (not in ``kgspin_interface.__all__``).
from kgspin_interface.gold import (  # noqa: F401
    _first_token,
)

# Imported by sibling repos from the submodule (not in ``kgspin_interface.__all__``).
from kgspin_interface.hashing import (  # noqa: F401
    canonical_bytes,
)

# Imported by sibling repos from the submodule (not in ``kgspin_interface.__all__``).
from kgspin_interface.ingest import (  # noqa: F401
    INGEST_CONTRACT_VERSION,
    INGEST_REFUSAL_REASONS,
    KIND_FIELD,
    BindingRecord,
    BindingUnresolvable,
    ChunkMap,
    DecisionRecord,
    ExtractDocument,
    IngestRefusalReason,
    IngestRefused,
    IngestRequest,
    IngestResult,
    KindEntry,
    MasterIngestResult,
    MasterSet,
    check_request,
    ingest_binding_conflict,
    is_protected,
    kind_of,
    load_extract_document,
    resolve_chunk_map,
    sidecar_kinds,
    text_digest,
)

# Imported by sibling repos from the submodule (not in ``kgspin_interface.__all__``).
from kgspin_interface.join_spec import (  # noqa: F401
    PRIMITIVE_CAPABILITY,
    AndPredicate,
    BackendCapabilities,
    Capability,
    ComparisonOperator,
    ComparisonPredicate,
    Guards,
    Hop,
    HopDirection,
    JoinPrimitive,
    JoinSpec,
    MatchMode,
    MatchPredicate,
    NotPredicate,
    OrPredicate,
    PathDefinition,
    Predicate,
    Resolution,
    SeedRetrieval,
    StructuralJoin,
    required_primitives,
    validate_join_spec_yaml,
)

# Imported by sibling repos from the submodule (not in ``kgspin_interface.__all__``).
from kgspin_interface.master_binding import (  # noqa: F401
    AMBIGUOUS,
    BOUND,
    NO_MATCH,
    OUT_OF_COVERAGE,
)

# Imported by sibling repos from the submodule (not in ``kgspin_interface.__all__``).
from kgspin_interface.master_diff import (  # noqa: F401
    ChangeKind,
)

# Imported by sibling repos from the submodule (not in ``kgspin_interface.__all__``).
from kgspin_interface.master_promotion import (  # noqa: F401
    FLOOR_METHOD_CLOPPER_PEARSON_ONE_SIDED,
)

# Imported by sibling repos from the submodule (not in ``kgspin_interface.__all__``).
from kgspin_interface.plugin import (  # noqa: F401
    DocumentPlugin,
    NormalizationPlugin,
    SievePlugin,
    SynthesisPlugin,
)

# Imported by sibling repos from the submodule (not in ``kgspin_interface.__all__``).
from kgspin_interface.relationship_fields import (  # noqa: F401
    FIELD_NAMES,
    FIELD_STATUSES,
    FIELD_VALUE_SHAPES,
    MAX_AMOUNT_DIGITS,
    MAX_AUXILIARIES,
    MAX_EDGE_IDS,
    MAX_EDGE_VERBS,
    MAX_ID_LENGTH,
    MAX_LABELS,
    MAX_MENTIONS,
    MENTIONS_SCHEMA_REF,
    REL_FIELDS_SCHEMA_REF,
    TENSES,
    AmountValue,
    AssertionFields,
    EdgeVerb,
    FactFieldsRollup,
    FieldName,
    FieldStatus,
    LabelledMention,
    MentionsRecord,
    RelationshipFieldEntry,
    RollupRow,
    Tense,
    TextPiece,
    WhenValue,
    assertion_fields,
    assertion_fields_container,
    build_fact_rollup,
    check_assertion_fields,
    check_declared_fields,
    check_fact_fields,
    check_mentions_text,
    check_rollup_container,
    load_mentions_record,
)
from kgspin_interface.serializers.defaults import (  # noqa: F401
    GATED_FIELDS,
)

# Imported by sibling repos from the submodule (not in ``kgspin_interface.__all__``).
from kgspin_interface.source_links import (  # noqa: F401
    present_fields,
)

# Imported by sibling repos from the submodule (not in ``kgspin_interface.__all__``).
from kgspin_interface.testing import (  # noqa: F401
    FIXTURE_MASTER_ID,
    FixtureChunker,
    assert_evidence_span,
    fixture_extract_document,
    fixture_ingest_request,
    fixture_master_set,
)

# Imported by sibling repos from the submodule (not in ``kgspin_interface.__all__``).
from kgspin_interface.text import (  # noqa: F401
    CLINICAL_NORMALIZATION_VERSION,
)

# Imported by sibling repos from the submodule (not in ``kgspin_interface.__all__``).
from kgspin_interface.text.normalize import (  # noqa: F401
    NORMALIZATION_VERSION,
    ChunkSpan,
    canonical_plaintext_from_clinical_json,
    canonical_plaintext_from_html,
    resolve_evidence_offsets,
)

#: One-line documentation for exported names that cannot carry their own docstring
#: (constants, ``Literal``/``Annotated`` aliases) or whose class declares none.
DOCS: dict[str, str] = {
    # -- compiled list fields and origins (0.59.0) ----------------------------
    "COMPILED_LISTS_CONTRACT_DIGEST": (
        "Digest of the compiled-list contract's field-set structure at this release (drift kit)."
    ),
    "COMPILED_LISTS_MODELS": "The wire models of the compiled-list contract, in the drift kit.",
    "LIST_ENTRY_TYPES": (
        "The entry types a declared list field may have: words, pattern, legal_form."
    ),
    "ORIGINS_REQUIRED_FROM_SCHEMA": (
        "Bundle schema version (6.3.47) from which every compiled list field carries its origins."
    ),
    "ORIGIN_INLINE": "The `ListEntryOrigin.source` of an entry the bundle wrote itself (`inline`).",
    "ORIGINS_SUFFIX": (
        "Key suffix of a field's parallel origins in `lists` (`__origins`)."
    ),
    "LIST_FIELDS_KEY": (
        "Key of a compiled bundle's lists, and of the rest of the record in `compile_provenance`"
        " (`list_fields`)."
    ),
    "REMOVED_SUFFIX": (
        "Key suffix of a field's removed entries in `lists` (`__removed`)."
    ),
    "CompiledField": "Union type: a compiled list, map or single field.",
    "FieldKind": "Literal type: the kind of a declared field (`list`, `map`, `single`).",
    "SourceKind": (
        "Literal type: where an origin source came from (`inline`, `reference`, `include`)."
    ),
    "ListEntry": (
        "Union type: one compiled list entry (a string, a `PatternEntry` or a `LegalFormEntry`)."
    ),
    "ListEntryType": (
        "Literal type: the entry type of a declared list field (`words`, `pattern`, `legal_form`)."
    ),
    # -- master growth at ingest (0.58.0; format 2 in 0.60.0) --------------
    'ALIAS_GROW_OP': (
        'The write op of an alias grown onto an existing master (`alias.grow`).'
    ),
    'MASTER_CREATE_OP': (
        'The write op of a new grown master (`master.create`).'
    ),
    'GROWTH_EDIT_OPS': (
        'The two write ops of a growth output block (`alias.grow`, `master.create`).'
    ),
    'GrowthEditOp': (
        'Literal type of the two growth write ops.'
    ),
    'GROWTH_LOG_OPS': (
        "The ops a candidate source's growth log appends (`alias.grow`, `master.create`, "
        "`held`, `maker.observe`) (0.60.0)."
    ),
    'GROWTH_MODES': (
        'The `GrowthMode` wire values (`grow`, `snap_only`, `off`) (0.60.0).'
    ),
    'GrowthMode': (
        "Literal type (0.60.0): a type's growth mode — `grow` binds and adds, `snap_only` binds "
        "to what exists, `off` runs no growth step."
    ),
    'GROWTH_RANKINGS': (
        'The `GrowthRanking` wire values (`core`, `source`, `blend`) (0.60.0).'
    ),
    'GrowthRanking': (
        "Literal type (0.60.0): which score the match threshold and margin compare — core's, "
        "the candidate source's, or a blend."
    ),
    'RankingUsed': (
        'Literal type (0.60.0): the ranking a decision used (`core`, `source`, `blend`, or '
        '`core_fallback` when a candidate had no source score).'
    ),
    'GROWTH_REASONS': (
        "The `GrowthReason` wire values: why a growth decision ended as it did (0.60.0)."
    ),
    'GrowthReason': (
        'Literal type (0.60.0): the closed vocabulary of growth decision reasons.'
    ),
    'GROWTH_REFUSAL_REASONS': (
        'The `GrowthRefusalReason` wire values (0.60.0).'
    ),
    'GrowthRefusalReason': (
        'Literal type (0.60.0): the named refusals of the growth step and of a candidate source.'
    ),
    'GROWN_AUTHORITY': (
        'The authority (id prefix) of every grown master, fixed per type (`grown`) (0.60.0).'
    ),
    'MATCH_MARGIN_PPM': (
        'The fixed fuzzy-match margin in ppm (100000 = 0.10): top minus second must reach it.'
    ),
    'SHORT_NAME_MAX_TOKENS': (
        'A name of at most this many tokens (1) binds only by an exact name (0.60.0).'
    ),
    'HOLD_MIN_RELATIONSHIPS': (
        'The fixed hold rule: a name with fewer relationships in its document (1) is not held.'
    ),
    'GROWTH_CANDIDATE_CEILING': (
        'The most candidates one set may hold (128); above it a source refuses '
        '`candidate_overflow`, never truncates (0.60.0).'
    ),
    'GROWTH_INPUT_FORMAT': (
        'The format string of a binder call\'s growth input (`kgspin-core-growth-input/1`).'
    ),
    'GROWTH_OUTPUT_FORMAT': (
        'The format string of a binder call\'s growth output block '
        '(`kgspin-core-growth-output/1`).'
    ),
    'GROWTH_SETTINGS_FORMAT': (
        'The format string of the interim growth settings file (`kgspin-growth-settings/1`).'
    ),
    'GROWTH_STEPS': (
        'The `GrowthStep` wire values in growth step order (exact_alias, fuzzy_alias, admitted, '
        'none).'
    ),
    'GrowthStep': (
        'Literal type: the growth step that decided an entity.'
    ),
    'GROWN_ALIAS_KIND': (
        'The alias kind (`grown`) of an alias added by `alias.grow`; never an identity kind.'
    ),
    'MasterGrowth': (
        'Literal type of `IngestRequest.master_growth` (`off`, `on`) (0.58.0).'
    ),
    'MASTER_GROWTH_VALUES': (
        'The `MasterGrowth` wire values (`off`, `on`).'
    ),
    'MASTER_GROWTH_FORMAT_VERSION': (
        'The `format_version` of the growth candidate set and decision (2); format 1 is refused.'
    ),
    'PPM': (
        'One whole in parts per million (1000000): every growth score and threshold is an integer '
        'in 0..PPM.'
    ),
    'CandidateOrigin': (
        'Literal type: where a growth candidate comes from — the base `snapshot`, `grown` by an '
        'earlier document, or (core only) admitted earlier in the same `document`.'
    ),
    'CANDIDATE_ORIGINS': (
        'The `CandidateOrigin` wire values (`snapshot`, `grown`, `document`).'
    ),
    'GROWTH_STEP_RULES': (
        'Growth step -> the `BindingRule` its binding records (exact_alias, fuzzy_alias, '
        'grown_entity).'
    ),
    'GROWTH_STEP_OPS': (
        'Growth step -> the write op it makes under `grow` (fuzzy_alias: alias.grow, admitted: '
        'master.create).'
    ),
    'SourceCapability': (
        'Literal type (0.60.0): what a candidate source can do — `lookup` (level 1) or '
        '`lookup_and_store` (level 2).'
    ),
    # -- relationship fields (0.60.0, experimental) -------------------------
    'REL_FIELDS_SCHEMA_REF': (
        'The schema_ref of a relationship-fields container, per sentence and roll-up '
        '(`kgspin.rel_fields.v0-experimental`; experimental, 0.60.0).'
    ),
    'MENTIONS_SCHEMA_REF': (
        'The schema_ref of a mentions record (`kgspin.mentions.v0-experimental`); never a graph '
        'shape (experimental, 0.60.0).'
    ),
    'FieldName': (
        'Literal type (0.60.0, experimental): a relationship field (when, tense, version, '
        'amount, title).'
    ),
    'FIELD_VALUE_SHAPES': (
        'Relationship field name -> the TypeAdapter its value must pass (experimental).'
    ),
    'MAX_AMOUNT_DIGITS': (
        'The longest amount value text, 40 characters (experimental, 0.60.0).'
    ),
    'MAX_AUXILIARIES': (
        'The most auxiliaries one mentions-record edge-verb line may hold (16).'
    ),
    'MAX_EDGE_IDS': (
        'The most edge ids one mentions-record edge-verb line may name (256).'
    ),
    'MAX_EDGE_VERBS': (
        'The most edge-verb lines one mentions record may hold (20000).'
    ),
    'MAX_ID_LENGTH': (
        'The longest doc_id or linked entity id in a mentions record (256).'
    ),
    'MAX_LABELS': (
        'The most detector labels one mentions record may keep (64).'
    ),
    'MAX_MENTIONS': (
        'The most labelled mentions one mentions record may hold (50000).'
    ),
    'FIELD_NAMES': (
        'The `FieldName` wire values in declared order (when, tense, version, amount, title).'
    ),
    'FieldStatus': (
        'Literal type (0.60.0, experimental): `parsed` (a normalised value) or `unparsed` (raw '
        'text only).'
    ),
    'FIELD_STATUSES': (
        'The `FieldStatus` wire values (`parsed`, `unparsed`).'
    ),
    'Tense': (
        'Literal type (0.60.0, experimental): a `tense` field value (past, present, future), '
        'relative to when the document was written.'
    ),
    'TENSES': (
        'The `Tense` wire values (`past`, `present`, `future`).'
    ),
    # -- master binding -----------------------------------------------------
    "AMBIGUOUS": "Binding state: more than one master matched the entity (`master_binding`).",
    "BOUND": "Binding state: the entity bound to exactly one master (`master_binding`).",
    "NO_MATCH": "Binding state `unmastered:no_match`: no master matched (`master_binding`).",
    "OUT_OF_COVERAGE": (
        "Binding state `unmastered:out_of_coverage`: the entity's kind is outside the master "
        "set's coverage."
    ),
    "BINDING_STATES": "The four `BindingState` wire values, in declaration order.",
    "BINDING_RULES": (
        "The `BindingRule` wire values (identity_key, exact_alias, normalized_name; 0.58.0: "
        "fuzzy_alias, grown_entity), in ladder order."
    ),
    "DISCRIMINATOR_RULES": "The `DiscriminatorRule` wire values, in precedence order.",
    "EVIDENCE_SOURCES": (
        "The `EvidenceSource` wire values (where a piece of binding evidence came from)."
    ),
    "IDENTITY_STATUSES": "The `IdentityStatus` wire values (`mastered`, `provisional`).",
    "BindingState": (
        "Literal type of the four binding states: bound, ambiguous, unmastered:no_match, "
        "unmastered:out_of_coverage."
    ),
    "BindingRule": (
        "Literal type of the ladder rung that decided a `bound` entity: identity key, exact "
        "alias, normalized name (0.58.0, grown types: fuzzy alias, grown entity)."
    ),
    "DiscriminatorRule": (
        "Literal type naming which rule produced a provisional key's discriminator."
    ),
    "EvidenceSource": (
        "Literal type: where a piece of binding evidence came from (structured field, text, "
        "protagonist, alias, normalized)."
    ),
    "IdentityStatus": (
        "Literal type: `provisional` for every binding state but `bound`; readers never present"
        " it as mastered."
    ),
    "MASTER_BINDING_FORMAT_VERSION": (
        "The highest `MasterBinding.format_version` this reader knows."
    ),
    "MASTER_BINDING_MECHANISM": (
        "The decision-sidecar mechanism name of a binding event (`master_binding`)."
    ),
    "MASTER_BINDING_STAGE": (
        "The stage that emits a binding event (`bind_master`); a post-extract stage, never a "
        "flow step."
    ),
    "PROVISIONAL_AUTHORITY": "The authority of every provisional node (`prov`).",
    "is_binding_state_summary": (
        "True when a string is a valid binding-state summary (a non-bound state, or "
        "`bound:<rule>`)."
    ),
    # -- ingest (0.56/0.57) ---------------------------------------------------
    "BINDING_BASES": "The `BindingBasis` wire values (none, extract, ingest).",
    "BINDING_ROLES": "The `BindingRole` wire values (linked, extract_binding).",
    "BindingBasis": (
        "Literal type (0.56.0): where an ingest's bindings of record came from — none, extract "
        "or ingest."
    ),
    "BindingRole": (
        "Literal type (0.56.0): the role of a binding counted in `IngestResult.bindings_by_state`."
    ),
    "INGEST_CONTRACT_VERSION": (
        "The highest `ExtractDocument.schema_version` / `MasterSet.schema_version` this reader "
        "knows."
    ),
    "INGEST_REFUSAL_REASONS": "The `IngestRefusalReason` wire values, in declaration order.",
    "KIND_FIELD": (
        "The column of a stored target that carries its kind (`master_type`)."
    ),
    # -- graph store evidence -----------------------------------------------
    "EVIDENCE_STATUSES": "The `EvidenceStatus` wire values, in declaration order.",
    "EVIDENCE_REASONS": "The `EvidenceReason` wire values, in declaration order.",
    "EvidenceStatus": (
        "Literal type: whether an edge's evidence was validated against its source text "
        "(verified / unverified)."
    ),
    "EvidenceReason": (
        "Literal type: why an edge's evidence is verified or unverified (exactly `located` "
        "means verified)."
    ),
    # -- source links (0.48.0) ----------------------------------------------
    "CHUNK_FORMAT_VERSION": "The highest `Chunk.format_version` this reader knows.",
    "SOURCE_LINK_FORMAT_VERSION": "The highest `SourceLink.format_version` this reader knows.",
    "SCOPE_KEY_LENGTH": "Number of hex characters `scope_key` keeps.",
    "UNPLACED_ORDINAL": "The `Chunk.ordinal` of a document's one unplaced chunk (-1).",
    "TARGET_KINDS": "The `TargetKind` wire values (entity, relationship).",
    "SPAN_BASES": "The `SpanBasis` wire values, in declaration order.",
    "LINK_CLASSES": "The `LinkClass` wire values (source_text, evidence).",
    "METADATA_BASES": "The `MetadataBasis` wire values (ingest_record, prefix_fallback).",
    "SCORE_KINDS": "The `ScoreKind` wire values, in declaration order.",
    "TargetKind": "Literal type: which kind of graph atom a `SourceLink` backs.",
    "SpanBasis": (
        "Literal type: how a link's span was found (located, endpoint_of_relationship, "
        "backfill_rel_span, unplaced)."
    ),
    "LinkClass": (
        "Literal type: a link is `evidence` only when it carries the ledger decision summary, "
        "else `source_text`."
    ),
    "MetadataBasis": (
        "Literal type: where `SourceDocumentMetadata` came from (the ingest record or a prefix "
        "fallback)."
    ),
    "ScoreKind": (
        "Literal type: what a `LinkDecision.score` measures; scores of different kinds are not "
        "comparable."
    ),
    # -- master snapshot / diff / promotion / contract -----------------------
    "MASTER_SNAPSHOT_FORMAT_VERSION": (
        "The highest `MasterSnapshot.format_version` this reader knows."
    ),
    "MASTER_VERSION_CURRENT_POINTER": (
        "The moving pointer (`@current`) to the newest master snapshot; never a master version "
        "itself."
    ),
    "MASTER_CONTRACT_DIGEST": (
        "Digest of the full master-contract field-set structure at this release (drift kit)."
    ),
    "ChangeKind": (
        "Literal type: the kind of one master-diff change (alias added/dropped/kind changed, "
        "masters merged, (un)stoplisted)."
    ),
    "FLOOR_METHOD_CLOPPER_PEARSON_ONE_SIDED": (
        "Promotion floor method name: one-sided Clopper-Pearson bound (`master_promotion`)."
    ),
    # -- bundle / tunables ----------------------------------------------------
    "AnchorKeywords": (
        "Bundle model: keywords and dependency patterns that anchor a relationship pattern, "
        "with an assigned signal strength."
    ),
    "EntitySubtype": (
        "Bundle model: one subtype of a domain entity type (definition, keywords, stop/block "
        "lists, examples)."
    ),
    "RelationshipPattern": (
        "Bundle model: one relationship type (definition, source/target entity types, anchor "
        "keywords, equivalents)."
    ),
    "NATIVE_TUNABLES": (
        "The plugin-facing tunables contract: every `NativeTunable`, each verified against the "
        "domain-schema dictionary."
    ),
    "NATIVE_TUNABLES_BY_NAME": "`NATIVE_TUNABLES` keyed by tunable name.",
    "NATIVE_TUNABLE_NAMES": (
        "The contract's tunable names, as a plugin declares them in `BasePlugin.reads`."
    ),
    "FLOW_IDENTITY_PATHS": (
        "Identity paths a plugin is handed alongside the compiled artifact (reported with, "
        "never tuned on)."
    ),
    # -- domain ontology ------------------------------------------------------
    "DOMAIN_ONTOLOGY_FIELD": (
        "The declared `Bundle` field the domain-ontology models sit under (`domain_ontology`)."
    ),
    "DOMAIN_ONTOLOGY_SECTIONS": (
        "Section census of the domain ontology: each section's disposition and its kgspin-core "
        "reader sites."
    ),
    "SECTIONS_WITH_CORE_READER": (
        "Domain-ontology sections with a live kgspin-core reader (declaring a value can change "
        "behaviour)."
    ),
    "FOUR_SECTION_MISMATCH": (
        "The four sections on which core's SECTIONS index and kgspin-blueprint's emitted set "
        "disagree."
    ),
    # -- gold -------------------------------------------------------------------
    "GOLD_SCHEMA_VERSIONS": (
        "Every `gold_schema` value a gold file may declare (absent or null reads as 1)."
    ),
    "GOLD_SCHEMA_CURRENT": "The gold schema every reader hands back and every generator emits.",
    "SELF_REF_TYPE": (
        "The `type` a self-reference gold member carries, and the head of its compact form."
    ),
    "UNTYPED_COMPACT": "The head of an untyped gold member's compact form (`?`).",
    "FACT_CONTAINER_KEYS": (
        "Keys an object-form gold file may carry its fact list under (exactly one)."
    ),
    "_first_token": (
        "PRIVATE, re-exported as is — CONTRACT GAP. "
        "Returns the earliest (then longest) of `tokens` found in `sentence`, or None. Imported by "
        "a downstream consumer; no public equivalent exists yet."
    ),
    # -- versions ----------------------------------------------------------------
    "__version__": "The installed kgspin-interface release (semver string).",
    "SCHEMA_V2": (
        "The wire-contract schema version string; follows the archived schema file in kgspin-"
        "blueprint."
    ),
    "DOCUMENT_FETCHER_CONTRACT_VERSION": (
        "DocumentFetcher ABC contract version; fetchers set it as `contract_version`."
    ),
    "PIPELINE_CONFIG_SCHEMA_VERSION": (
        "PipelineConfig / PipelineStage shape version; registered pipeline configs must match it."
    ),
    "INSTALLATION_CONFIG_SCHEMA": (
        "Current installation-config schema version (alias consumers should import)."
    ),
    "INSTALLATION_CONFIG_SCHEMA_V1": "Installation-config schema version 1.",
    "EXTRACTION_RECORD_FORMAT_VERSION": (
        "Major format version of `ExtractionRecord`; readers refuse a major they do not know."
    ),
    # -- extractor tags / methods / models ---------------------------------------
    "EXTRACTOR_TAG_VOCABULARY_VERSION": (
        "Version of the canonical extractor-tag set and alias map; bumps on any change."
    ),
    "EXTRACTOR_TAG_ALIASES": (
        "Read-only map from legacy extractor-tag names to their canonical `ExtractorTag`."
    ),
    "ExtractionMethod": (
        "Canonical extraction-method enum (str values) recorded on extracted facts."
    ),
    "ModelTask": "Literal type: the closed task vocabulary for domain models (five tasks).",
    # -- extraction-batch flags --------------------------------------------------
    "EXTRACTION_FLAG_PREFIX": (
        "The namespace prefix every extraction-batch flag lives under (`extraction.`)."
    ),
    "EXTRACTION_FLAG_NAMES": (
        "The four extraction-batch flag names (wg9 temporal, wg10 provenance, wg11 assertion, "
        "prd057 metadata)."
    ),
    "GATED_FIELDS": (
        "Map from each extraction-batch flag to the fields the gated serializer omits while it "
        "is off."
    ),
    "JsonMetadataContainer": (
        "The typed-metadata container parametrized with JSON values, as the GraphStore port "
        "DTOs use it."
    ),
    # -- resources / tuning ------------------------------------------------------
    "ResourceKind": (
        "Enum of resource kinds the registry stores (corpus document, bundles, fetcher, plugin,"
        " tuning run, ...)."
    ),
    "ResourceStatus": (
        "Enum of a registered resource's lifecycle status (draft, active, deprecated)."
    ),
    "TuningRunStatus": "Enum of a tuning run's status (running, succeeded, failed, cancelled).",
    "TuningRunGoldData": (
        "Discriminated union of a tuning run's gold-data reference (registered, inline or none)."
    ),
    "Pointer": "Discriminated union of resource pointers (file, https, s3, ...).",
    "PipelineConfig": (
        "Discriminated union of the eight extractor pipeline configs (switch on `extractor`)."
    ),
    # -- join spec / grow live / temporal / text ----------------------------------
    "PRIMITIVE_CAPABILITY": (
        "Total map from each join-spec primitive to the one backend capability it needs."
    ),
    "Predicate": "Discriminated union of join-spec predicates over the `op` tag.",
    "GrowStage": "Literal type: the four live-grow stages (fetch, extract, ingest, stitch).",
    "GrowLiveSSEEvent": (
        "Discriminated union over every live-grow SSE event (switch on `event_type`)."
    ),
    "Timestamp": "ISO-8601 timestamp string, validated on parse.",
    "NORMALIZATION_VERSION": (
        "Version of the HTML strip / normalization rules; manifests record it, a mismatch "
        "triggers rebuild."
    ),
    "CLINICAL_NORMALIZATION_VERSION": (
        "Layout version of the clinical-JSON canonicalizer, versioned separately from the HTML "
        "rules."
    ),
    # -- testing kit / schema dictionary ----------------------------------------
    "FIXTURE_MASTER_ID": "The master id the conformance test kit's fixture master set uses.",
    "is_declared_path": (
        "True when a field path is declared by the vendored domain-schema dictionary."
    ),
    # -- provenance --------------------------------------------------------------
    "PROVENANCE_DIST_PREFIX": (
        "Sanctioned `code_sha` prefix for released (non-git-checkout) installs (`dist-`)."
    ),
    "PROVENANCE_UNRESOLVABLE_PREFIX": (
        "Sanctioned sentinel prefix for an identity value that cannot be resolved "
        "(`unresolvable-`)."
    ),
}


def _own_doc(obj: object) -> str | None:
    """The object's OWN docstring: a class's from its ``__dict__`` (never inherited), a
    function's, a module's or a wrapped function's; ``None`` for anything else (a
    constant, or a typing alias whose ``__doc__`` is the alias class's)."""
    if isinstance(obj, type):
        doc = obj.__dict__.get("__doc__")
    elif isinstance(
        obj, (_types.FunctionType, _types.BuiltinFunctionType, _types.ModuleType)
    ) or hasattr(obj, "__wrapped__"):
        doc = getattr(obj, "__doc__", None)
    else:
        doc = None
    return doc.strip() if isinstance(doc, str) and doc.strip() else None


def describe(name: str) -> str:
    """The documentation of exported ``name``: its :data:`DOCS` entry when it has one,
    else its own docstring. Raises ``KeyError`` for a name the SDK does not export and
    ``LookupError`` for an exported name with no documentation."""
    if name not in __all__:
        raise KeyError(name)
    if name in DOCS:
        return DOCS[name]
    doc = _own_doc(globals()[name])
    if doc is None:
        raise LookupError(f"kgspin_interface.sdk.{name} has no docstring and no DOCS entry")
    return doc


__all__ = [
    "FIELD_VALUE_SHAPES",
    "MAX_AMOUNT_DIGITS",
    "MAX_AUXILIARIES",
    "MAX_EDGE_IDS",
    "MAX_EDGE_VERBS",
    "MAX_ID_LENGTH",
    "MAX_LABELS",
    "MAX_MENTIONS",
    "check_rollup_container",
    "FIELD_NAMES",
    "FIELD_STATUSES",
    "MENTIONS_SCHEMA_REF",
    "REL_FIELDS_SCHEMA_REF",
    "TENSES",
    "AmountValue",
    "AssertionFields",
    "EdgeVerb",
    "FactFieldsRollup",
    "FieldName",
    "FieldStatus",
    "LabelledMention",
    "MentionsRecord",
    "RelationshipFieldEntry",
    "RollupRow",
    "Tense",
    "TextPiece",
    "WhenValue",
    "assertion_fields",
    "assertion_fields_container",
    "build_fact_rollup",
    "check_assertion_fields",
    "check_declared_fields",
    "check_fact_fields",
    "check_mentions_text",
    "load_mentions_record",
    "COMPILED_LISTS_CONTRACT_DIGEST",
    "COMPILED_LISTS_MODELS",
    "LIST_ENTRY_TYPES",
    "ORIGINS_REQUIRED_FROM_SCHEMA",
    "ORIGINS_SUFFIX",
    "ORIGIN_INLINE",
    "REMOVED_SUFFIX",
    "CompiledField",
    "CompiledListField",
    "CompiledListsRecord",
    "CompiledMapField",
    "CompiledSingleField",
    "DeclaredFieldType",
    "FieldKind",
    "LegalFormEntry",
    "ListEntry",
    "ListEntryOrigin",
    "ListEntryType",
    "ListFileRead",
    "ListReference",
    "PatternEntry",
    "RemovedEntry",
    "ResolverStamp",
    "SourceKind",
    "cancelled_values",
    "compiled_list_field_hash",
    "compiled_lists_contract_digest",
    "compiled_lists_field_sets",
    "compiled_lists_payload",
    "describe_compiled_lists_drift",
    "is_reference_content",
    "legal_form_key",
    "origins_required",
    "parse_file_id",
    "parse_list_reference",
    "read_compiled_field",
    "read_compiled_lists",
    "read_lists_mapping",
    "declared_field_types_from_schema",
    "declared_list_fields_of_schema",
    "LIST_FIELDS_KEY",
    "compiled_lists_record_of",
    "read_bundle_compiled_lists",
    "source_kind",
    "AdmissionSettings",
    "AdmissionTest",
    "CandidateLookup",
    "CandidateSourceInfo",
    "CandidateStore",
    "GROWN_AUTHORITY",
    "GROWTH_CANDIDATE_CEILING",
    "GROWTH_INPUT_FORMAT",
    "GROWTH_LOG_OPS",
    "GROWTH_MODES",
    "GROWTH_OUTPUT_FORMAT",
    "GROWTH_RANKINGS",
    "GROWTH_REASONS",
    "GROWTH_REFUSAL_REASONS",
    "GROWTH_SETTINGS_FORMAT",
    "GrowthInput",
    "GrowthMode",
    "GrowthOutput",
    "GrowthRanking",
    "GrowthReason",
    "GrowthRefusalReason",
    "GrowthRefused",
    "GrowthWrite",
    "HOLD_MIN_RELATIONSHIPS",
    "HeldEvidence",
    "HeldRow",
    "MATCH_MARGIN_PPM",
    "MakerCount",
    "MakerObservation",
    "MasterGrowthSettings",
    "MatchSettings",
    "RankingUsed",
    "SHORT_NAME_MAX_TOKENS",
    "ScoreScale",
    "SourceCapability",
    "candidate_order_key",
    "master_growth_settings_hash",
    "rank_candidates",
    "resolve_master_growth",
    "source_score_ppm",
    "type_family_of",
    "ALIAS_GROW_OP",
    "CANDIDATE_ORIGINS",
    "CandidateOrigin",
    "CandidateScore",
    "GROWN_ALIAS_KIND",
    "GROWTH_EDIT_OPS",
    "GROWTH_STEPS",
    "GROWTH_STEP_OPS",
    "GROWTH_STEP_RULES",
    "GrowthCandidate",
    "GrowthCandidateSet",
    "GrowthDecision",
    "GrowthEditOp",
    "GrowthLogEntryRef",
    "GrowthStep",
    "MASTER_CREATE_OP",
    "MASTER_GROWTH_FORMAT_VERSION",
    "MASTER_GROWTH_VALUES",
    "MasterGrowth",
    "MasterStateRef",
    "PPM",
    "growth_decision_id",
    "growth_decision_input_conflict",
    "grown_master_id",
    "AMBIGUOUS",
    "AffectedDocument",
    "AgenticAnalystExtractorConfig",
    "AgenticFlashExtractorConfig",
    "Alias",
    "AliasNotFoundError",
    "AliasRegistryUnreachableError",
    "AnchorKeywords",
    "AndPredicate",
    "AssertionModality",
    "AssertionPolarity",
    "AssertionQuantification",
    "AssertionSemantics",
    "BINDING_BASES",
    "BINDING_ROLES",
    "BINDING_RULES",
    "BINDING_STATES",
    "BOUND",
    "BackendCapabilities",
    "BackendFactory",
    "BackendResult",
    "BasePlugin",
    "BindingBasis",
    "BindingCandidate",
    "BindingEvidence",
    "BindingExport",
    "BindingRecord",
    "BindingRole",
    "BindingRule",
    "BindingState",
    "BindingUnresolvable",
    "Bundle",
    "BundleCompiledMetadata",
    "BundleSourceYamlMetadata",
    "CHUNK_FORMAT_VERSION",
    "CLINICAL_NORMALIZATION_VERSION",
    "Capability",
    "ChangeKind",
    "Chunk",
    "ChunkMap",
    "ChunkSpan",
    "CommonNounRoles",
    "ComparisonOperator",
    "ComparisonPredicate",
    "CompiledArtifact",
    "CompiledArtifactReader",
    "CoreferenceResolutionOutput",
    "CorpusDocumentMetadata",
    "CorroborationStatus",
    "CustomPointer",
    "DISCRIMINATOR_RULES",
    "DOCUMENT_FETCHER_CONTRACT_VERSION",
    "DOMAIN_ONTOLOGY_FIELD",
    "DOMAIN_ONTOLOGY_SECTIONS",
    "DecisionRecord",
    "DeclaredAttribute",
    "DiscoveryBalancedExtractorConfig",
    "DiscoveryDeepExtractorConfig",
    "DiscoveryRapidExtractorConfig",
    "DiscriminatorRule",
    "DocumentFetcher",
    "DocumentMetadata",
    "DocumentPlugin",
    "DocumentReferenceSet",
    "DomainModelDescriptor",
    "DomainOntology",
    "EVIDENCE_REASONS",
    "EVIDENCE_SOURCES",
    "EVIDENCE_STATUSES",
    "EXTRACTION_FLAG_NAMES",
    "EXTRACTION_FLAG_PREFIX",
    "EXTRACTION_RECORD_FORMAT_VERSION",
    "EXTRACTOR_TAG_ALIASES",
    "EXTRACTOR_TAG_VOCABULARY_VERSION",
    "EdgeDirection",
    "Entity",
    "EntityRecognitionOutput",
    "EntitySubtype",
    "EntityType",
    "EvidenceProvenance",
    "EvidenceReason",
    "EvidenceSource",
    "EvidenceStatus",
    "ExtractDocument",
    "ExtractionFlags",
    "ExtractionMethod",
    "ExtractionProvenance",
    "ExtractionRecord",
    "ExtractionRecordFormatError",
    "ExtractorConfigBase",
    "ExtractorTag",
    "FACT_CONTAINER_KEYS",
    "FIXTURE_MASTER_ID",
    "FLOOR_METHOD_CLOPPER_PEARSON_ONE_SIDED",
    "FLOW_IDENTITY_PATHS",
    "FOUR_SECTION_MISMATCH",
    "FactAssertion",
    "FanOutBalancedExtractorConfig",
    "FanOutDeepExtractorConfig",
    "FanOutRapidExtractorConfig",
    "FetchConfig",
    "FetchError",
    "FetchPermanentError",
    "FetchResult",
    "FetchTransientError",
    "FetcherContext",
    "FetcherError",
    "FetcherMetadata",
    "FetcherNotFoundError",
    "FilePointer",
    "FixtureChunker",
    "FlowIdentity",
    "FrontierToken",
    "GATED_FIELDS",
    "GOLD_SCHEMA_CURRENT",
    "GOLD_SCHEMA_VERSIONS",
    "GoldDataFetcher",
    "GoldDataInline",
    "GoldDataNone",
    "GoldDataRegistered",
    "GoldDoc",
    "GoldFact",
    "GoldMember",
    "GoldSchemaError",
    "GraphBackendAdapterError",
    "GraphBackendMetadata",
    "GraphBackendNotFoundError",
    "GraphBackendRecord",
    "GraphBackendRegistrar",
    "GraphBackendRegistryUnreachableError",
    "GraphCacheKey",
    "GraphEdgeView",
    "GraphNodeView",
    "GraphQuery",
    "GraphScope",
    "GraphSource",
    "GraphStore",
    "GraphStoreResolver",
    "GraphView",
    "GraphWithProvenance",
    "GroundTruthSet",
    "GrowLiveSSEEvent",
    "GrowStage",
    "Guards",
    "HierarchyDeclaration",
    "Hop",
    "HopDirection",
    "HttpsPointer",
    "IDENTITY_STATUSES",
    "INGEST_CONTRACT_VERSION",
    "INGEST_REFUSAL_REASONS",
    "INSTALLATION_CONFIG_SCHEMA",
    "INSTALLATION_CONFIG_SCHEMA_V1",
    "IdentifierMatch",
    "IdentityStatus",
    "IncidenceStoreStats",
    "IngestRefusalReason",
    "IngestRefused",
    "IngestRequest",
    "IngestResult",
    "InstallationConfig",
    "InstallationConfigError",
    "InstallationConfigMetadata",
    "InstallationConfigVersion",
    "InvocationSpec",
    "JoinPrimitive",
    "JoinSpec",
    "JoinSpecValidationError",
    "JsonMetadataContainer",
    "KGSpinInterfaceError",
    "KIND_FIELD",
    "KindEntry",
    "KnownOrganizationsPromotion",
    "LINK_CLASSES",
    "LLMAliasRecord",
    "LLMAliasResolver",
    "LanderResult",
    "LexicalCueTargetTypes",
    "LinkClass",
    "LinkDecision",
    "LinkScope",
    "MASTER_BINDING_FORMAT_VERSION",
    "MASTER_BINDING_MECHANISM",
    "MASTER_BINDING_STAGE",
    "MASTER_CONTRACT_DIGEST",
    "MASTER_SNAPSHOT_FORMAT_VERSION",
    "MASTER_VERSION_CURRENT_POINTER",
    "METADATA_BASES",
    "MainEntityDeclarationSubtype",
    "MalformedArtifactError",
    "MasterAliasChange",
    "MasterBinding",
    "MasterCurrentPointer",
    "MasterDiff",
    "MasterDiffImpact",
    "MasterIngestResult",
    "MasterSet",
    "MasterSetRef",
    "MasterSnapshot",
    "MasterSourceProgram",
    "MasterSourceRef",
    "MatchMode",
    "MatchPredicate",
    "Mention",
    "MentionIncidence",
    "MentionOccurrence",
    "MentionVoteProvenance",
    "MetadataBasis",
    "ModelBackend",
    "ModelDependency",
    "ModelPin",
    "ModelReference",
    "ModelTask",
    "NATIVE_TUNABLES",
    "NATIVE_TUNABLES_BY_NAME",
    "NATIVE_TUNABLE_NAMES",
    "NORMALIZATION_VERSION",
    "NO_MATCH",
    "NativeTunable",
    "NeedsFetchEvent",
    "NeighborhoodQuery",
    "NeighborhoodView",
    "NewSourceGraphEvent",
    "NormalizationPlugin",
    "NotPredicate",
    "OUT_OF_COVERAGE",
    "OffersRule",
    "OrPredicate",
    "PIPELINE_CONFIG_SCHEMA_VERSION",
    "PRIMITIVE_CAPABILITY",
    "PROVENANCE_DIST_PREFIX",
    "PROVENANCE_UNRESOLVABLE_PREFIX",
    "PROVISIONAL_AUTHORITY",
    "PathDefinition",
    "PatternNegatives",
    "PayloadRef",
    "PipelineConfig",
    "PipelineConfigError",
    "PipelineConfigMetadata",
    "PipelineFeatures",
    "PluginContext",
    "PluginMetadata",
    "Pointer",
    "Predicate",
    "PreprocessingError",
    "PreprocessorSpec",
    "ProgressEvent",
    "PromotionApproval",
    "PromotionFloorRow",
    "PromotionReadoutRef",
    "PromotionReceipt",
    "PromptTemplateMetadata",
    "ProtectedTargets",
    "ProtocolMismatchError",
    "Provenance",
    "ProvenanceStamp",
    "ProvenanceTriple",
    "ProvisionalKey",
    "RawDocKey",
    "ReadOnlyResourceRegistry",
    "ReadWriteResourceRegistry",
    "RecordStatus",
    "RelationExtractionOutput",
    "Relationship",
    "RelationshipDetail",
    "RelationshipPattern",
    "ReplaceDocumentResult",
    "ReplaceRetryExhausted",
    "Resolution",
    "ResolvedModelRef",
    "Resource",
    "ResourceKind",
    "ResourceMetadataValidationError",
    "ResourceRegistryClient",
    "ResourceStatus",
    "RuleProvenanceSummary",
    "S3Pointer",
    "SCHEMA_V2",
    "SCOPE_KEY_LENGTH",
    "SCORE_KINDS",
    "SECTIONS_WITH_CORE_READER",
    "SELF_REF_TYPE",
    "SOURCE_LINK_FORMAT_VERSION",
    "SPAN_BASES",
    "ScoreKind",
    "SectionDisposition",
    "SectionSpec",
    "SeedRetrieval",
    "SelectivityTypes",
    "SidecarCorrupt",
    "SidecarMissing",
    "SievePlugin",
    "SieveRoleSpec",
    "SieveRoleTypes",
    "SourceDocumentMetadata",
    "SourceInfo",
    "SourceLink",
    "SourceLinkStore",
    "SourceSpan",
    "SpanBasis",
    "SpanRef",
    "SpanSegmentationOutput",
    "SpanStatus",
    "StructuralJoin",
    "SubtypeRefinement",
    "SynthesisPlugin",
    "TARGET_KINDS",
    "TargetKind",
    "TextMatchQuery",
    "TextMatchView",
    "Timestamp",
    "TruePositive",
    "TrustFilter",
    "TuningRunGoldData",
    "TuningRunInputs",
    "TuningRunMetadata",
    "TuningRunOutputs",
    "TuningRunStatus",
    "TypeClassificationOutput",
    "TypeFamilies",
    "TypeMetadataContainer",
    "TypePromotion",
    "TypePromotionRule",
    "TypeSignatureTargets",
    "UNPLACED_ORDINAL",
    "UNTYPED_COMPACT",
    "UndeclaredContractFieldError",
    "UnknownFormatVersion",
    "UnknownSchemaVersionError",
    "__version__",
    "_first_token",
    "archived_schema_versions",
    "assert_evidence_span",
    "assert_plugin_contract",
    "assert_schema_compatible",
    "assert_schema_version_archived",
    "binding_state_summary",
    "build_graph_store",
    "bundle_compiled_id",
    "bundle_source_id",
    "canonical_bytes",
    "canonical_json_bytes",
    "canonical_json_hash",
    "canonical_plaintext_from_clinical_json",
    "canonical_plaintext_from_html",
    "check_impact_against_diff",
    "check_promotion_chain",
    "check_receipt_against_manifest",
    "check_request",
    "compound_key",
    "corpus_document_id",
    "declared_paths",
    "derive_default_fetcher_pointer",
    "detect_schema",
    "discriminator_digest",
    "domain_schema_version",
    "fetcher_id",
    "fixture_extract_document",
    "fixture_ingest_request",
    "fixture_master_set",
    "graph_backend_id",
    "ingest_binding_conflict",
    "installation_config_id",
    "is_binding_state_summary",
    "is_declared_path",
    "is_protected",
    "kind_of",
    "landers",
    "load_extract_document",
    "load_pipeline_config",
    "master_alias_change_id",
    "master_binding_link_decision",
    "master_contract_field_sets",
    "master_diff_id",
    "master_set_export_hash",
    "master_snapshot",
    "master_snapshot_id",
    "master_version_problem",
    "migrate_v1_fact",
    "normalise_fact",
    "parse_provisional_id",
    "path_value_type",
    "pipeline_config_id",
    "pipelines",
    "plugin_id",
    "present_fields",
    "promotion_receipt_id",
    "prompt_template_id",
    "provisional_id",
    "provisional_local_id",
    "raw_name_of",
    "read_compiled_artifact",
    "read_gold",
    "required_primitives",
    "resolve_chunk_map",
    "resolve_evidence_offsets",
    "resolve_extractor_tag",
    "scope_key",
    "serialize_gated",
    "sha256_file",
    "sha256_hex",
    "sidecar_kinds",
    "text_digest",
    "tuning_run_id",
    "typed_metadata",
    "undeclared_tunables",
    "validate_bundle_regex",
    "validate_join_spec_yaml",
    "validate_pipeline_bundle",
]
