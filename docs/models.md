# Model map

Module-level map of what `kgspin_interface` exports. One line per
key symbol; the pydantic docstrings in each linked source file are the
field-level reference. The pinned public surface is `__all__` in
[`src/kgspin_interface/__init__.py`](../src/kgspin_interface/__init__.py).

<!-- BEGIN GENERATED: models-header (scripts/gen_models_doc.py) -->
Generated from `__all__` at **0.60.0** — 472 names in `__all__`, from 41 modules. Full index: [Export index](#export-index).
<!-- END GENERATED: models-header -->

Version axes at HEAD ([`version.py`](../src/kgspin_interface/version.py)):
`SCHEMA_V2 = "5.3"` (bundle contract; names an archived kgspin-blueprint
schema), `PIPELINE_CONFIG_SCHEMA_VERSION = 2`,
`DOCUMENT_FETCHER_CONTRACT_VERSION = "1.0"`, `INSTALLATION_CONFIG_SCHEMA`,
`EXTRACTOR_TAG_VOCABULARY_VERSION = 1`, `GOLD_SCHEMA_CURRENT = 2`,
`EXTRACTION_RECORD_FORMAT_VERSION = 1` (0.44.0). Bump rules:
[versioning.md](versioning.md).

**Model posture.** Every pydantic model in this package is `frozen=True,
extra="forbid"`: an unknown field is a typo or a zombie, and
it is refused. Two documented exceptions, and no others (tests pin the set):

- `gold.GoldFact` — `extra="allow"` (gold files carry producer-side keys the
  reader passes through; see the gold contract page).
- The `ExtractionRecord` family in `extraction_record` — `extra="ignore"`
  (0.44.0). The record is a cached, durable object
  written by one producer version and read by another; within a format major
  it evolves additively, so a reader must ignore fields it does not know
  rather than refuse the whole cached document. It still refuses an unknown
  major (`ExtractionRecordFormatError`). The `GraphSource` argument models
  (`GraphScope`, `SourceInfo`) are call-time objects and keep `forbid`.
  Pinned by `tests/test_extraction_record.py::test_only_the_record_family_ignores_extras`.

## [`gold`](../src/kgspin_interface/gold.py) — gold files and gold fetchers

| Symbol | Purpose |
|---|---|
| `read_gold` | THE fleet gold reader: a file → `GoldDoc`, every fact in schema-2 shape. |
| `migrate_v1_fact` | Schema-1 fact → schema 2, recovering self-references from injected tokens. |
| `normalise_fact` / `detect_schema` | One fact to schema-2 shape / which schema a parsed file declares. |
| `GoldMember` | One side of a fact: plain `{surface, type}` or self-ref `{surface, type, self_ref, resolved}`. |
| `GoldFact` | A schema-2 fact; the member pair is the authority, `compact` is stored and checked. |
| `GoldDoc` | A read gold file: `gold_schema`, `schema_declared`, `facts_key`, `facts`, `provenance`. |
| `GOLD_SCHEMA_VERSIONS` / `GOLD_SCHEMA_CURRENT` / `SELF_REF_TYPE` / `UNTYPED_COMPACT` / `FACT_CONTAINER_KEYS` | Constants of the gold file contract. |
| `GoldDataFetcher` | ABC for triple-level gold acquisition. |
| `FetcherContext` | Fetch-act metadata; its `sha256_hex` is stamped on every `TruePositive`. |
| `TruePositive` | A fetched gold triple (open `str` predicate); `to_fact()` bridges it to `GoldFact`. |
| `GroundTruthSet` | A collection of `TruePositive` for one document. |

Contract page: [contracts/gold-schema-v2.md](contracts/gold-schema-v2.md).

## [`bundle`](../src/kgspin_interface/bundle.py) — bundle authoring types and the plugin-facing tunables contract

Top-level exports:

| Symbol | Purpose |
|---|---|
| `CompiledArtifact` | Protocol: what a plugin reads off a compiled bundle. |
| `CompiledArtifactReader` / `read_compiled_artifact` | Reference reader over a compiled artifact. |
| `NATIVE_TUNABLES` / `NATIVE_TUNABLES_BY_NAME` / `NATIVE_TUNABLE_NAMES` / `NativeTunable` | The readings a plugin may declare in `reads`, each naming the dictionary paths it reads — DERIVED from the domain-bundle dictionary of record. |
| `FLOW_IDENTITY_PATHS` | Paths `FlowIdentity` is read from. |
| `undeclared_tunables` | Names not on the contract (what `assert_plugin_contract` refuses). |
| `ModelDependency` / `ModelReference` | Bundle-side declaration of a domain-model dependency (tier 2 of model resolution). |

Module-level (import from `kgspin_interface.bundle`): `Bundle` — the
authoring/compile-time contract, `extra="forbid"`; since 0.42.0 NOT the runtime
plugin surface — with `EntityType`, `EntitySubtype`, `RelationshipPattern`,
`AnchorKeywords`, `DependencyPattern`, `SemanticAnchor(s)`, `ExtractionHints`,
`MasterDataConfig` / `MasterDataAdapter`, `Preprocessor`,
`ConnectivitySieveConfig`, `Example`, `SurfaceNormalization`,
`EntityConstraints`, `RelationshipDirectionMetadata`, and the credibility
matrix `CredibilityWeights` / `TechniqueCredibility` / `CredibilityCell`,
`TypingSource`.

## [`schema_dictionary`](../src/kgspin_interface/schema_dictionary.py) — the dictionary of record, read side

| Symbol | Purpose |
|---|---|
| `declared_paths` / `is_declared_path` / `path_value_type` | Query the structural key index of the domain-bundle dictionary. |
| `domain_schema_version` | The dictionary version the index was generated from. |

The index `src/kgspin_interface/schemas/domain-schema-keys.json` is GENERATED
(`.claude/generated-paths`); regenerate with
`uv run python scripts/generators/generate_domain_schema_key_index.py`.

## [`domain_ontology`](../src/kgspin_interface/domain_ontology.py) — the `domain_ontology` carriage

| Symbol | Purpose |
|---|---|
| `DomainOntology` | The 15 typed sections, every default empty. |
| `DOMAIN_ONTOLOGY_SECTIONS` / `SectionSpec` / `SectionDisposition` | The census (READ / INDEXED / EMITTED) that decides what a section is; `RESERVED` marks sections no reader uses. |
| `SECTIONS_WITH_CORE_READER` / `FOUR_SECTION_MISMATCH` / `DOMAIN_ONTOLOGY_FIELD` | Census constants. |
| `TypeFamilies`, `TypePromotion` / `TypePromotionRule`, `SieveRoleTypes` / `SieveRoleSpec`, `CommonNounRoles`, `TypeSignatureTargets`, `SelectivityTypes`, `LexicalCueTargetTypes`, `PatternNegatives`, `SubtypeRefinement`, `MainEntityDeclarationSubtype`, `KnownOrganizationsPromotion`, `OffersRule` | Per-section models. |
| `validate_bundle_regex` | ReDoS-guarded validation of bundle-supplied patterns. |

## [`plugin`](../src/kgspin_interface/plugin.py) — V8 four-hub plugin contract

| Symbol | Purpose |
|---|---|
| `BasePlugin` | Root ABC: `name`, `version`, `reads`, inherited `schema_version = SCHEMA_V2`. |
| `DocumentPlugin` / `NormalizationPlugin` / `SynthesisPlugin` / `SievePlugin` | Hubs 1–4 (module-level). |
| `PluginContext` | Frozen hook context: `flow`, `artifact`, `main_entity`, `source_document`, `document_metadata`, `chunk_id`. |
| `FlowIdentity` | The five-field identity of the artifact a run is against. |
| `DocumentMetadata` | `mime_type`, `source_url`, `fetch_timestamp`, `etag`, `extras`. |
| `assert_plugin_contract` | Load-time gate: schema version + declared reads. |
| `PreprocessingError` | Raised by a document plugin that cannot transform a document without corrupting it; the engine stops that document. Optional `context` dict. |

Per-hub guide: [protocols/README.md](protocols/README.md).

## [`graph_store`](../src/kgspin_interface/graph_store.py) — `GraphStore` port

| Symbol | Purpose |
|---|---|
| `GraphStore` | DB-agnostic Protocol the surreal adapter implements; no query string crosses it. |
| `GraphQuery` / `NeighborhoodQuery` / `TextMatchQuery` | Typed queries. |
| `GraphView` / `NeighborhoodView` / `TextMatchView` | Typed results. |
| `Entity`, `Relationship` (light edge), `RelationshipDetail` (by-id envelope), `Alias`, `SourceSpan`, `EvidenceProvenance`, `GraphWithProvenance` (persist payload) | Graph DTOs. |
| `MentionIncidence` / `MentionOccurrence` / `MentionVoteProvenance` / `DocumentReferenceSet` / `IncidenceStoreStats` | Mention-incidence DTOs. |
| `SpanStatus` (0.45.0) | How `EvidenceProvenance.source_span` was located: `located` / `ambiguous` / `unlocated`; None = legacy, not document-absolute. |
| `EvidenceStatus` / `EvidenceReason` / `EVIDENCE_STATUSES` / `EVIDENCE_REASONS` (0.46.0) | Whether the evidence was validated against the prepared text (`verified` = quote found and contains both surfaces — containment, not truth) and why. On `EvidenceProvenance` with `subject_span` / `object_span` / `cue_span` (document-absolute `SourceSpan`s). |
| `RuleProvenanceSummary` (0.47.0) | Which ledger event admitted an atom: `event_id` (required; the admitting event's content identity, recomputable from the ledger), `mechanism`, `step`, `formation_step`, `direction_basis`, `direction_determined`. On `RelationshipDetail.rule_provenance` and `Entity.rule_provenance`, default None. `reads` stays in the ledger, not on the DTO. `from_record()` projects core's full record. |
| `RecordStatus`, `CorroborationStatus` (ordered ladder), `TrustFilter`, `EdgeDirection` | Enums. |
| `GraphBackendRecord` / `GraphStoreResolver` / `build_graph_store` | Resolve a registered `graph_backend` and build its store. |
| `GraphBackendNotFoundError` / `GraphBackendRegistryUnreachableError` / `GraphBackendAdapterError` | Resolution failures. |
| `Timestamp` | Re-exported stored-timestamp type (defined in [`temporal`](../src/kgspin_interface/temporal.py)). |

## [`extraction_record`](../src/kgspin_interface/extraction_record.py), [`graph_source`](../src/kgspin_interface/graph_source.py), [`testing`](../src/kgspin_interface/testing.py) — the ONE graph record and its read port (0.44.0)

| Symbol | Purpose |
|---|---|
| `ExtractionRecord` | One document's extraction: `format_version` (major, a value), `header`, `entities`, `relationships`. `to_canonical_json()` / `sha256()`. `extra="ignore"` family (see Model posture). |
| `RunHeader` / `CacheKeyParts` / `RunTier` | The run that produced it and the extraction-cache key parts (producer key + flow + doc digest + model). |
| `ExtractedEntity` / `TypingVerdict` / `EntityMention` | Entity with the engine object id as `id`, typing distribution (finite `dominance` or null), mention spans. |
| `ExtractedRelationship` / `RelationshipEvidence` | Edge by entity ids, confidence, extraction method, evidence, scalar metadata. |
| `FORBIDDEN_RECORD_FIELD_NAMES` | Grade / label / gold / verdict / split names no record field may carry. |
| `GraphSource` | `@runtime_checkable` read port: `get(CacheKeyParts)`, `query(GraphScope)`, `describe() -> SourceInfo`. Backends live in core (cache) and the graph-store adapter (store). |
| `GraphScope` / `SourceInfo` | Query scope (doc ids / predicates / entity ids / corpus) and backend description. |
| `testing.fixture_extraction_record` / `testing.assert_extraction_record` | Consumer contract-test kit: a v6.3-shaped fixture and the producer-contract assertion. |

## [`grow_live`](../src/kgspin_interface/grow_live.py) — live-grow SSE contract

`GrowLiveSSEEvent` (union of `NeedsFetchEvent`, `ProgressEvent`,
`NewSourceGraphEvent`), `GrowStage`, `FrontierToken`, `GraphNodeView`,
`GraphEdgeView`, and the two-tier cache keys `RawDocKey` / `GraphCacheKey`.

## [`provenance`](../src/kgspin_interface/provenance.py) — extraction provenance

| Symbol | Purpose |
|---|---|
| `ExtractionProvenance` | The hash fields stamped on every extraction. |
| `ProvenanceTriple` | Carried provenance triple. |
| `PROVENANCE_DIST_PREFIX` / `PROVENANCE_UNRESOLVABLE_PREFIX` | Hash-value prefixes. |

## [`extraction_batch`](../src/kgspin_interface/extraction_batch/) and [`extraction_method`](../src/kgspin_interface/extraction_method.py)

`AssertionSemantics` with `AssertionModality` / `AssertionPolarity` /
`AssertionQuantification`; `ProvenanceStamp`; `TypeMetadataContainer` /
`JsonMetadataContainer`. `ExtractionMethod` — the cluster's own extraction
machinery vocabulary (legitimately closed: no corpus extends it).

## [`pipelines`](../src/kgspin_interface/pipelines.py) and [`extractor_tags`](../src/kgspin_interface/extractor_tags.py)

| Symbol | Purpose |
|---|---|
| `PipelineConfig` | Discriminated union of eight extractor configs (schema 2). |
| `DiscoveryRapid/Balanced/Deep`, `FanOutRapid/Balanced/Deep`, `AgenticFlash/Analyst` `…ExtractorConfig` | The union members; `ExtractorConfigBase` is their base. |
| `PipelineFeatures` | Per-task domain-model feature flags (tier 1 of model resolution). |
| `PreprocessorSpec`, `PipelineConfigError`, `load_pipeline_config` | Loader and its parts; the loader applies extractor-tag aliases. |
| `ExtractorTag` / `EXTRACTOR_TAG_ALIASES` / `resolve_extractor_tag` | The extractor-tag vocabulary ([ownership contract](architecture/extractor-tag-vocabulary.md)). |
| `ExtractionFlags` / `EXTRACTION_FLAG_NAMES` / `EXTRACTION_FLAG_PREFIX` | Extraction flags ([`config/flags.py`](../src/kgspin_interface/config/flags.py)). |

## [`resources`](../src/kgspin_interface/resources.py) and [`registry_client`](../src/kgspin_interface/registry_client.py) — Resource Registry

| Symbol | Purpose |
|---|---|
| `Resource` / `ResourceKind` / `ResourceStatus` | Kind-agnostic envelope, kind enum, lifecycle. |
| `Pointer` = `FilePointer` \| `HttpsPointer` \| `S3Pointer` \| `CustomPointer` | Storage pointers. |
| `Provenance`, `InvocationSpec` | Registration provenance; fetcher/plugin invocation shape. |
| `CorpusDocumentMetadata`, `BundleSourceYamlMetadata`, `BundleCompiledMetadata`, `FetcherMetadata`, `PluginMetadata`, `PipelineConfigMetadata`, `PromptTemplateMetadata`, `InstallationConfigMetadata`, `GraphBackendMetadata` | Per-kind metadata. |
| `typed_metadata` / `ResourceMetadataValidationError` / `derive_default_fetcher_pointer` | Helpers. |
| `ReadOnlyResourceRegistry` → `ResourceRegistryClient` → (+ `GraphBackendRegistrar`) `ReadWriteResourceRegistry` | The four-layer registry Protocol. |
| `LLMAliasRecord` / `LLMAliasResolver` / `AliasNotFoundError` / `AliasRegistryUnreachableError` | `llm_alias` resolution ([`llm_alias.py`](../src/kgspin_interface/llm_alias.py)). |

## [`ids`](../src/kgspin_interface/ids.py) and [`hashing`](../src/kgspin_interface/hashing.py)

`canonical_json_bytes` / `canonical_json_hash`; id helpers
`corpus_document_id`, `bundle_compiled_id`, `bundle_source_id`,
`installation_config_id`, `fetcher_id`, `plugin_id`, `pipeline_config_id`,
`prompt_template_id`, `graph_backend_id`, `tuning_run_id`; `sha256_hex`,
`sha256_file` (and module-level `canonical_bytes`). Decision rule:
[hashing.md](hashing.md).

## [`installation`](../src/kgspin_interface/installation.py), [`models`](../src/kgspin_interface/models.py), [`backend_factory`](../src/kgspin_interface/backend_factory.py)

| Symbol | Purpose |
|---|---|
| `InstallationConfig` / `InstallationConfigVersion` / `ModelPin` | Per-deployment tunables; registry envelope; exact model pin (tier 3). |
| `ModelTask`, `DomainModelDescriptor`, `ResolvedModelRef`, `SpanRef`, `EntityRecognitionOutput`, `RelationExtractionOutput`, `TypeClassificationOutput`, `CoreferenceResolutionOutput`, `SpanSegmentationOutput` | Domain-model contracts (the models themselves live outside this repo). |
| `BackendFactory` / `ModelBackend` / `BackendResult` | Model-backend Protocols. |

## [`fetchers`](../src/kgspin_interface/fetchers.py), [`landers`](../src/kgspin_interface/landers.py), [`tuning`](../src/kgspin_interface/tuning.py)

`DocumentFetcher` / `FetchConfig` / `FetchResult` (raw document bytes — distinct
from `GoldDataFetcher`); `LanderResult`; `TuningRunMetadata`, `TuningRunInputs`,
`TuningRunOutputs`, `TuningRunStatus`, `TuningRunGoldData` =
`GoldDataRegistered` | `GoldDataInline` | `GoldDataNone`.

## [`schema`](../src/kgspin_interface/schema.py), [`serializers`](../src/kgspin_interface/serializers/), [`exceptions`](../src/kgspin_interface/exceptions.py)

| Symbol | Purpose |
|---|---|
| `assert_schema_compatible` / `validate_pipeline_bundle` | Schema-version gate; admin pre-flight over `bundle.json`. |
| `assert_schema_version_archived` / `archived_schema_versions` | A `SCHEMA_V2` value must name an archived blueprint schema. |
| `serialize_gated` | Gated serializer. |
| `KGSpinInterfaceError` | Root of every exception here. |
| `ProtocolMismatchError`, `UnknownSchemaVersionError` | Schema-version failures. |
| `UndeclaredContractFieldError`, `MalformedArtifactError` | Plugin-contract / artifact failures (0.42.0). |
| `GoldSchemaError` | Gold file refusals (0.43.0). |
| `ExtractionRecordFormatError` | An extraction record declaring an unknown format major (0.44.0). |
| `FetchError` / `FetchTransientError` / `FetchPermanentError`; `FetcherError` / `FetcherNotFoundError`; `InstallationConfigError` | Fetcher and installation failures. |

## Not re-exported at the top level

`join_spec` (join-spec lens contract; loom consumes it), `text`
(`canonical_plaintext_from_html`, needs the `text` extra), `tools`
(`audit_bundle`, `audit_installation`, `export_bundle_schema`,
`export_join_spec_schema`, `validate_join_spec`).

Removed, for readers of older docs: `Predicate` (0.32.0), the pre-V8
`DomainPlugin` family (0.4.0), `FileStoreLayout` / `iter_artifacts` (0.5.0), the
nineteen mirrored `Bundle` tunables and `PluginContext.bundle_version` /
`bundle_domain` (0.42.0). There is no `manifest` module at HEAD.

Current as of 0cb583b (2026-09-14)

## Export index

Every name in `__all__`, by the module `__init__.py` imports it from.
Regenerate with `uv run python scripts/gen_models_doc.py`; never edit by hand.

<!-- BEGIN GENERATED: models-index (scripts/gen_models_doc.py) -->
| Module | Exported names |
|---|---|
| [`backend_factory`](../src/kgspin_interface/backend_factory.py) | `BackendFactory`, `BackendResult`, `ModelBackend` |
| [`bundle`](../src/kgspin_interface/bundle.py) | `CompiledArtifact`, `CompiledArtifactReader`, `FLOW_IDENTITY_PATHS`, `ModelDependency`, `ModelReference`, `NATIVE_TUNABLE_NAMES`, `NATIVE_TUNABLES`, `NATIVE_TUNABLES_BY_NAME`, `NativeTunable`, `read_compiled_artifact`, `undeclared_tunables` |
| [`candidate_source`](../src/kgspin_interface/candidate_source.py) | `CandidateLookup`, `CandidateSourceInfo`, `CandidateStore`, `ScoreScale`, `source_score_ppm`, `SourceCapability` |
| [`compiled_lists`](../src/kgspin_interface/compiled_lists.py) | `cancelled_values`, `compiled_list_field_hash`, `COMPILED_LISTS_CONTRACT_DIGEST`, `compiled_lists_contract_digest`, `compiled_lists_field_sets`, `COMPILED_LISTS_MODELS`, `compiled_lists_payload`, `compiled_lists_record_of`, `CompiledField`, `CompiledListField`, `CompiledListsRecord`, `CompiledMapField`, `CompiledSingleField`, `declared_field_types_from_schema`, `declared_list_fields_of_schema`, `DeclaredFieldType`, `describe_compiled_lists_drift`, `FieldKind`, `is_reference_content`, `legal_form_key`, `LegalFormEntry`, `LIST_ENTRY_TYPES`, `LIST_FIELDS_KEY`, `ListEntry`, `ListEntryOrigin`, `ListEntryType`, `ListFileRead`, `ListReference`, `ORIGIN_INLINE`, `origins_required`, `ORIGINS_REQUIRED_FROM_SCHEMA`, `ORIGINS_SUFFIX`, `parse_file_id`, `parse_list_reference`, `PatternEntry`, `read_bundle_compiled_lists`, `read_compiled_field`, `read_compiled_lists`, `read_lists_mapping`, `REMOVED_SUFFIX`, `RemovedEntry`, `ResolverStamp`, `source_kind`, `SourceKind` |
| [`config.flags`](../src/kgspin_interface/config/flags.py) | `EXTRACTION_FLAG_NAMES`, `EXTRACTION_FLAG_PREFIX`, `ExtractionFlags` |
| [`domain_ontology`](../src/kgspin_interface/domain_ontology.py) | `CommonNounRoles`, `DOMAIN_ONTOLOGY_FIELD`, `DOMAIN_ONTOLOGY_SECTIONS`, `DomainOntology`, `FOUR_SECTION_MISMATCH`, `KnownOrganizationsPromotion`, `LexicalCueTargetTypes`, `MainEntityDeclarationSubtype`, `OffersRule`, `PatternNegatives`, `SectionDisposition`, `SECTIONS_WITH_CORE_READER`, `SectionSpec`, `SelectivityTypes`, `SieveRoleSpec`, `SieveRoleTypes`, `SubtypeRefinement`, `TypeFamilies`, `TypePromotion`, `TypePromotionRule`, `TypeSignatureTargets`, `validate_bundle_regex` |
| [`exceptions`](../src/kgspin_interface/exceptions.py) | `ExtractionRecordFormatError`, `FetcherError`, `FetcherNotFoundError`, `FetchError`, `FetchPermanentError`, `FetchTransientError`, `GoldSchemaError`, `InstallationConfigError`, `KGSpinInterfaceError`, `MalformedArtifactError`, `ProtocolMismatchError`, `ReplaceRetryExhausted`, `SidecarCorrupt`, `SidecarMissing`, `UndeclaredContractFieldError`, `UnknownFormatVersion`, `UnknownSchemaVersionError` |
| [`extraction_batch`](../src/kgspin_interface/extraction_batch/) | `AssertionModality`, `AssertionPolarity`, `AssertionQuantification`, `AssertionSemantics`, `JsonMetadataContainer`, `ProvenanceStamp`, `TypeMetadataContainer` |
| [`extraction_method`](../src/kgspin_interface/extraction_method.py) | `ExtractionMethod` |
| [`extraction_record`](../src/kgspin_interface/extraction_record.py) | `ExtractionRecord` |
| [`extractor_tags`](../src/kgspin_interface/extractor_tags.py) | `EXTRACTOR_TAG_ALIASES`, `EXTRACTOR_TAG_VOCABULARY_VERSION`, `ExtractorTag`, `resolve_extractor_tag` |
| [`fetchers`](../src/kgspin_interface/fetchers.py) | `DocumentFetcher`, `FetchConfig`, `FetchResult` |
| [`gold`](../src/kgspin_interface/gold.py) | `detect_schema`, `FACT_CONTAINER_KEYS`, `FetcherContext`, `GOLD_SCHEMA_CURRENT`, `GOLD_SCHEMA_VERSIONS`, `GoldDataFetcher`, `GoldDoc`, `GoldFact`, `GoldMember`, `GroundTruthSet`, `migrate_v1_fact`, `normalise_fact`, `read_gold`, `SELF_REF_TYPE`, `TruePositive`, `UNTYPED_COMPACT` |
| [`graph_source`](../src/kgspin_interface/graph_source.py) | `GraphScope`, `GraphSource`, `SourceInfo` |
| [`graph_store`](../src/kgspin_interface/graph_store.py) | `Alias`, `build_graph_store`, `CorroborationStatus`, `DocumentReferenceSet`, `EdgeDirection`, `Entity`, `EVIDENCE_REASONS`, `EVIDENCE_STATUSES`, `EvidenceProvenance`, `EvidenceReason`, `EvidenceStatus`, `FactAssertion`, `GraphBackendAdapterError`, `GraphBackendNotFoundError`, `GraphBackendRecord`, `GraphBackendRegistryUnreachableError`, `GraphQuery`, `GraphStore`, `GraphStoreResolver`, `GraphView`, `GraphWithProvenance`, `IncidenceStoreStats`, `MentionIncidence`, `MentionOccurrence`, `MentionVoteProvenance`, `NeighborhoodQuery`, `NeighborhoodView`, `RecordStatus`, `Relationship`, `RelationshipDetail`, `RuleProvenanceSummary`, `SourceSpan`, `SpanStatus`, `TextMatchQuery`, `TextMatchView`, `Timestamp`, `TrustFilter` |
| [`grow_live`](../src/kgspin_interface/grow_live.py) | `FrontierToken`, `GraphCacheKey`, `GraphEdgeView`, `GraphNodeView`, `GrowLiveSSEEvent`, `GrowStage`, `NeedsFetchEvent`, `NewSourceGraphEvent`, `ProgressEvent`, `RawDocKey` |
| [`hashing`](../src/kgspin_interface/hashing.py) | `sha256_file`, `sha256_hex` |
| [`ids`](../src/kgspin_interface/ids.py) | `bundle_compiled_id`, `bundle_source_id`, `canonical_json_bytes`, `canonical_json_hash`, `corpus_document_id`, `fetcher_id`, `graph_backend_id`, `installation_config_id`, `pipeline_config_id`, `plugin_id`, `prompt_template_id`, `tuning_run_id` |
| [`ingest`](../src/kgspin_interface/ingest.py) | `BINDING_BASES`, `BINDING_ROLES`, `BindingBasis`, `BindingRole` |
| [`installation`](../src/kgspin_interface/installation.py) | `InstallationConfig`, `InstallationConfigVersion`, `ModelPin` |
| [`landers`](../src/kgspin_interface/landers.py) | `LanderResult` |
| [`llm_alias`](../src/kgspin_interface/llm_alias.py) | `AliasNotFoundError`, `AliasRegistryUnreachableError`, `LLMAliasRecord`, `LLMAliasResolver` |
| [`master_binding`](../src/kgspin_interface/master_binding.py) | `BINDING_RULES`, `binding_state_summary`, `BINDING_STATES`, `BindingCandidate`, `BindingEvidence`, `BindingExport`, `BindingRule`, `BindingState`, `compound_key`, `DeclaredAttribute`, `discriminator_digest`, `DISCRIMINATOR_RULES`, `DiscriminatorRule`, `EVIDENCE_SOURCES`, `EvidenceSource`, `HierarchyDeclaration`, `IdentifierMatch`, `IDENTITY_STATUSES`, `IdentityStatus`, `is_binding_state_summary`, `MASTER_BINDING_FORMAT_VERSION`, `master_binding_link_decision`, `MASTER_BINDING_MECHANISM`, `MASTER_BINDING_STAGE`, `MasterBinding`, `Mention`, `parse_provisional_id`, `PROVISIONAL_AUTHORITY`, `provisional_id`, `provisional_local_id`, `ProvisionalKey`, `raw_name_of` |
| [`master_contract`](../src/kgspin_interface/master_contract.py) | `MASTER_CONTRACT_DIGEST`, `master_contract_field_sets` |
| [`master_diff`](../src/kgspin_interface/master_diff.py) | `AffectedDocument`, `check_impact_against_diff`, `master_alias_change_id`, `master_diff_id`, `MasterAliasChange`, `MasterDiff`, `MasterDiffImpact` |
| [`master_growth`](../src/kgspin_interface/master_growth.py) | `AdmissionSettings`, `AdmissionTest`, `ALIAS_GROW_OP`, `candidate_order_key`, `CANDIDATE_ORIGINS`, `CandidateOrigin`, `CandidateScore`, `GROWN_ALIAS_KIND`, `GROWN_AUTHORITY`, `grown_master_id`, `GROWTH_CANDIDATE_CEILING`, `growth_decision_id`, `growth_decision_input_conflict`, `GROWTH_EDIT_OPS`, `GROWTH_INPUT_FORMAT`, `GROWTH_LOG_OPS`, `GROWTH_MODES`, `GROWTH_OUTPUT_FORMAT`, `GROWTH_RANKINGS`, `GROWTH_REASONS`, `GROWTH_REFUSAL_REASONS`, `GROWTH_SETTINGS_FORMAT`, `GROWTH_STEP_OPS`, `GROWTH_STEP_RULES`, `GROWTH_STEPS`, `GrowthCandidate`, `GrowthCandidateSet`, `GrowthDecision`, `GrowthEditOp`, `GrowthInput`, `GrowthLogEntryRef`, `GrowthMode`, `GrowthOutput`, `GrowthRanking`, `GrowthReason`, `GrowthRefusalReason`, `GrowthRefused`, `GrowthStep`, `GrowthWrite`, `HeldEvidence`, `HeldRow`, `HOLD_MIN_RELATIONSHIPS`, `MakerCount`, `MakerObservation`, `MASTER_CREATE_OP`, `MASTER_GROWTH_FORMAT_VERSION`, `master_growth_settings_hash`, `MASTER_GROWTH_VALUES`, `MasterGrowth`, `MasterGrowthSettings`, `MasterStateRef`, `MATCH_MARGIN_PPM`, `MatchSettings`, `PPM`, `rank_candidates`, `RankingUsed`, `resolve_master_growth`, `SHORT_NAME_MAX_TOKENS`, `type_family_of` |
| [`master_promotion`](../src/kgspin_interface/master_promotion.py) | `check_promotion_chain`, `check_receipt_against_manifest`, `MasterCurrentPointer`, `promotion_receipt_id`, `PromotionApproval`, `PromotionFloorRow`, `PromotionReadoutRef`, `PromotionReceipt` |
| [`master_snapshot`](../src/kgspin_interface/master_snapshot.py) | `master_set_export_hash`, `MASTER_SNAPSHOT_FORMAT_VERSION`, `master_snapshot_id`, `MasterSetRef`, `MasterSnapshot`, `MasterSourceProgram`, `MasterSourceRef` |
| [`models`](../src/kgspin_interface/models.py) | `CoreferenceResolutionOutput`, `DomainModelDescriptor`, `EntityRecognitionOutput`, `ModelTask`, `RelationExtractionOutput`, `ResolvedModelRef`, `SpanRef`, `SpanSegmentationOutput`, `TypeClassificationOutput` |
| [`pipelines`](../src/kgspin_interface/pipelines.py) | `AgenticAnalystExtractorConfig`, `AgenticFlashExtractorConfig`, `DiscoveryBalancedExtractorConfig`, `DiscoveryDeepExtractorConfig`, `DiscoveryRapidExtractorConfig`, `ExtractorConfigBase`, `FanOutBalancedExtractorConfig`, `FanOutDeepExtractorConfig`, `FanOutRapidExtractorConfig`, `load_pipeline_config`, `PipelineConfig`, `PipelineConfigError`, `PipelineFeatures`, `PreprocessorSpec` |
| [`plugin`](../src/kgspin_interface/plugin.py) | `assert_plugin_contract`, `BasePlugin`, `DocumentMetadata`, `FlowIdentity`, `PluginContext`, `PreprocessingError` |
| [`provenance`](../src/kgspin_interface/provenance.py) | `ExtractionProvenance`, `MASTER_VERSION_CURRENT_POINTER`, `master_version_problem`, `PROVENANCE_DIST_PREFIX`, `PROVENANCE_UNRESOLVABLE_PREFIX`, `ProvenanceTriple` |
| [`registry_client`](../src/kgspin_interface/registry_client.py) | `GraphBackendRegistrar`, `ReadOnlyResourceRegistry`, `ReadWriteResourceRegistry`, `ResourceRegistryClient` |
| [`relationship_fields`](../src/kgspin_interface/relationship_fields.py) | `AmountValue`, `assertion_fields`, `assertion_fields_container`, `AssertionFields`, `build_fact_rollup`, `check_assertion_fields`, `check_declared_fields`, `check_fact_fields`, `check_mentions_text`, `check_rollup_container`, `EdgeVerb`, `FactFieldsRollup`, `FIELD_NAMES`, `FIELD_STATUSES`, `FIELD_VALUE_SHAPES`, `FieldName`, `FieldStatus`, `LabelledMention`, `load_mentions_record`, `MAX_AMOUNT_DIGITS`, `MAX_AUXILIARIES`, `MAX_EDGE_IDS`, `MAX_EDGE_VERBS`, `MAX_ID_LENGTH`, `MAX_LABELS`, `MAX_MENTIONS`, `MENTIONS_SCHEMA_REF`, `MentionsRecord`, `REL_FIELDS_SCHEMA_REF`, `RelationshipFieldEntry`, `RollupRow`, `Tense`, `TENSES`, `TextPiece`, `WhenValue` |
| [`resources`](../src/kgspin_interface/resources.py) | `BundleCompiledMetadata`, `BundleSourceYamlMetadata`, `CorpusDocumentMetadata`, `CustomPointer`, `derive_default_fetcher_pointer`, `FetcherMetadata`, `FilePointer`, `GraphBackendMetadata`, `HttpsPointer`, `InstallationConfigMetadata`, `InvocationSpec`, `PipelineConfigMetadata`, `PluginMetadata`, `Pointer`, `PromptTemplateMetadata`, `Provenance`, `Resource`, `ResourceKind`, `ResourceMetadataValidationError`, `ResourceStatus`, `S3Pointer`, `typed_metadata` |
| [`schema`](../src/kgspin_interface/schema.py) | `archived_schema_versions`, `assert_schema_compatible`, `assert_schema_version_archived`, `validate_pipeline_bundle` |
| [`schema_dictionary`](../src/kgspin_interface/schema_dictionary.py) | `declared_paths`, `domain_schema_version`, `is_declared_path`, `path_value_type` |
| [`serializers`](../src/kgspin_interface/serializers/) | `serialize_gated` |
| [`source_links`](../src/kgspin_interface/source_links.py) | `Chunk`, `CHUNK_FORMAT_VERSION`, `LINK_CLASSES`, `LinkClass`, `LinkDecision`, `LinkScope`, `METADATA_BASES`, `MetadataBasis`, `PayloadRef`, `ProtectedTargets`, `ReplaceDocumentResult`, `scope_key`, `SCOPE_KEY_LENGTH`, `SCORE_KINDS`, `ScoreKind`, `SOURCE_LINK_FORMAT_VERSION`, `SourceDocumentMetadata`, `SourceLink`, `SourceLinkStore`, `SPAN_BASES`, `SpanBasis`, `TARGET_KINDS`, `TargetKind`, `UNPLACED_ORDINAL` |
| [`tuning`](../src/kgspin_interface/tuning.py) | `GoldDataInline`, `GoldDataNone`, `GoldDataRegistered`, `TuningRunGoldData`, `TuningRunInputs`, `TuningRunMetadata`, `TuningRunOutputs`, `TuningRunStatus` |
| [`version`](../src/kgspin_interface/version.py) | `DOCUMENT_FETCHER_CONTRACT_VERSION`, `EXTRACTION_RECORD_FORMAT_VERSION`, `INSTALLATION_CONFIG_SCHEMA`, `INSTALLATION_CONFIG_SCHEMA_V1`, `PIPELINE_CONFIG_SCHEMA_VERSION`, `SCHEMA_V2` |
<!-- END GENERATED: models-index -->
