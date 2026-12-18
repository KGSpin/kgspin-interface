# Versioning and migration policy

The contract layer exposes several independent version axes. This doc
enumerates each axis, the bump rule, the enforcement path, and the
retirement history. Source of truth:
[`src/kgspin_interface/version.py`](../src/kgspin_interface/version.py).

## Version axes

### Bundle contract — `SCHEMA_V2`

- **Constant:** `SCHEMA_V2: str = "5.3"` in `version.py`. The identifier
  keeps its historical `V2` name for import stability; its value is the
  current bundle schema version (see Known limitations below).
- **Where it travels:** every compiled `bundle.json` carries a
  top-level `bundle_schema_version` field equal to this value.
- **Bump rule:** transcribed in `version.py`'s docstring —
  **additive field changes bump minor**, **breaking field changes bump
  major**. A major bump additionally requires a migration of every
  consumer.
- **Transition window:** `_TRANSITION_ACCEPTED_BUNDLE_SCHEMA_VERSIONS`
  in `schema.py` currently holds `{"3.0", "3.1", "5.3"}`. The
  default-`expected` call form accepts any of them; an explicit
  `expected=` is strict equality. **Narrowing the set is a BREAKING
  change**: it needs a survey of the bundles consumers still carry.
- **What a bump does NOT do:** it advertises the shape a bundle *may*
  carry. It never asserts a bundle declares a given field, and it is not
  a compile permission — kgspin-core enforces its own requirements
  (e.g. the `domain_ontology` hard-require) independently of the stamp.

### `DocumentFetcher` contract — `DOCUMENT_FETCHER_CONTRACT_VERSION`

- **Constant:** `DOCUMENT_FETCHER_CONTRACT_VERSION: str = "1.0"`, added
  in 0.5.0.
- **Where it travels:** each `DocumentFetcher` subclass pins
  `contract_version = DOCUMENT_FETCHER_CONTRACT_VERSION` as a class
  attribute.
- **Bump rule:** breaking change to the `DocumentFetcher` ABC
  (method signature, return-shape, or `FetchResult` / `FetcherError`
  contract). A registry or doctor check can compare the plugin's
  declared version against the canonical value and surface drift.

### `PipelineConfig` schema — `PIPELINE_CONFIG_SCHEMA_VERSION`

- **Constant:** `PIPELINE_CONFIG_SCHEMA_VERSION: int = 2` (added in
  0.6.0 at `1`). Note the `int` type — it's a monotonic bump
  counter, explicitly distinct from the `SCHEMA_V2` wire contract.
- **Where it travels:** `PipelineConfigMetadata.schema_version` on
  every registered `pipeline_config` resource.
- **Bump rule:** breaking change to the `PipelineConfig` /
  `PipelineStage` / `OutputSchema` shape. The registry service validates
  on register; mismatching resources are rejected at registration time.

### Extraction record format — `EXTRACTION_RECORD_FORMAT_VERSION`

- **Constant:** `EXTRACTION_RECORD_FORMAT_VERSION: int = 1`, added in 0.44.0.
- **Where it travels:** `ExtractionRecord.format_version`, a VALUE; no field
  name carries a version. A cache backend also writes the major to object
  metadata.
- **Bump rule:** the value is the MAJOR only. Additive changes do not move
  it — readers ignore unknown fields (the family is `extra="ignore"`). A
  breaking change is a new major, with a migration job.
- **Enforcement:** a reader refuses any major outside
  `SUPPORTED_RECORD_FORMAT_VERSIONS` with `ExtractionRecordFormatError`,
  before it reads any other field.

### Per-bundle revision — `Bundle.version`

- **Field:** `Bundle.version: str` in
  [`src/kgspin_interface/bundle.py`](../src/kgspin_interface/bundle.py).
- **Examples:** `"v22d"`, `"v28"`.
- **Bump rule:** any change the bundle author considers a new
  revision. Not governed by this repo — the bundle's author owns the
  convention.

### Ontology / YAML source schema — `domain_schema_version`

- **Where it travels:** top-level key of each source YAML, stamped by
  the tool that writes the YAML.
- **Current value:** `"5.6.0"`.
- **Not a contract layer field.** The contract layer enforces
  `bundle_schema_version` on compiled bundles; the source-YAML
  schema-version belongs to the tools that write the YAML and is
  documented here for completeness.

> **Format versions are not axes.** `MASTER_GROWTH_FORMAT_VERSION` (`2` since 0.60.0)
> gates the growth decision and candidate set shapes, and the settings, input and output
> formats carry their own names (`kgspin-growth-settings/1` and the like). They are format
> gates on single shapes, not new constant axes in `version.py`.

> **Experimental schema names are not axes.** `kgspin.rel_fields.v0-experimental` and
> `kgspin.mentions.v0-experimental` (0.60.0) name the payload shapes of the experimental
> relationship fields and mentions record. A breaking change to either is a new name, not a
> new constant in `version.py`.

> **A threshold on an existing axis is not an axis.** `ORIGINS_REQUIRED_FROM_SCHEMA` (`6.3.47`,
> 0.59.0) in `compiled_lists.py` names the `bundle_schema_version` from which a
> compiled list field carries its per-entry origins; it is a point on that axis, not a new
> constant in `version.py`.

> **This is the complete axis set.** Adding a new version constant to
> `version.py` is a design decision, not a convenience. Do not introduce
> ad-hoc version axes that mirror an existing one at a different layer
> (the 0.2.0 retirement of the short-lived `SCHEMA_VERSION` constant is
> the precedent).

## Enforcement path

The schema-version gate is centralized in
[`src/kgspin_interface/schema.py`](../src/kgspin_interface/schema.py).

### `assert_schema_compatible(bundle_schema_version, expected=SCHEMA_V2, artifact_path=None)`

- Compares the declared `bundle_schema_version` against the consumer's
  expected version (defaults to `SCHEMA_V2`).
- Raises `ProtocolMismatchError` when they differ, including the
  `None`-means-missing case.
- No shim. No legacy fallback.

### `validate_pipeline_bundle(bundle_path: Path)`

- Convenience wrapper that reads a compiled `bundle.json` from disk and
  delegates to `assert_schema_compatible`.
- **Scope limit:** this function is strictly a schema-version gate. It does NOT validate
  file-store layout, domain logic, or bundle content. Those checks
  live in the lander, pipeline, and pydantic `Bundle` load path
  respectively. Future work must not extend this into a general
  bundle validator.

### `ProtocolMismatchError`

Defined in
[`src/kgspin_interface/exceptions.py`](../src/kgspin_interface/exceptions.py).
The message is the primary user-facing product of the fail-fast gate
and MUST include:

- `expected` — the version the consumer required.
- `got` — the version the artifact declared (or `"<missing>"` when
  the header was absent).
- `artifact_path` — the bundle directory or YAML file path.
- A migration pointer: `docs/architecture/schema-v2-spec.md` in the
  engine repo (see `MIGRATION_DOC_PATH` constant).

Downstream consumers that catch and re-raise MUST preserve the
original message.

## Pinning policy for downstream consumers

- Pin `kgspin-interface` by version in your own `pyproject.toml` /
  dependency manifest. The version constants exported from this repo
  are the wire-level stability guarantee within a pinned range.
- `SCHEMA_V2`, `DOCUMENT_FETCHER_CONTRACT_VERSION`, and
  `PIPELINE_CONFIG_SCHEMA_VERSION` are re-exported from
  `kgspin_interface` (top-level) — import from there rather than
  reaching into `kgspin_interface.version`.
- When you upgrade `kgspin-interface`, check `CHANGELOG.md` for the
  release plus the retirement notes below.

## Retirement history

Authoritative migration log from `version.py`'s module docstring.

### 0.5.0

Retired: `FileStoreLayout` (class) and the module-level
`iter_artifacts` function in `kgspin_interface.landers`.

Replacement: the pointer-discriminated-union model in
`kgspin_interface.resources`
(`Pointer = FilePointer | HttpsPointer | S3Pointer | CustomPointer`)
and the `ResourceRegistryClient` Protocol.

### 0.4.0

Retired: `CORE_PROTOCOL_VERSION`, `MIN_SUPPORTED_PROTOCOL_VERSION`,
and the entire `kgspin_interface.protocols` module (the pre-V8
`DomainPlugin` / `BundleProvider` / `CorpusFetcher` / `DomainExpert`
/ `EvalDataset` family).

Replacement: V8 compatibility is governed by `SCHEMA_V2` via
`BasePlugin.schema_version`.

### 0.2.0

Retired: `SCHEMA_VERSION` (previously `"0.1.0"`). Claimed a "pydantic
types version" axis independent of `SCHEMA_V2`, but the pydantic
classes use no field aliases and are 1:1 with the bundle wire
format — the separate axis was illusory.

## Known limitations

- **`SCHEMA_V2` keeps a historical name.** The constant was introduced when the
  bundle schema was version 2. Its value has moved with the schema (now `"5.3"`);
  the identifier was kept so that every `from kgspin_interface import SCHEMA_V2`
  keeps working. Renaming it would break importers, so it is not planned for
  this release.
- **One open schema-version gap.** 0.42.0 removed nineteen fields from the
  `Bundle` model without moving `SCHEMA_V2`, because the constant follows the
  archived schema file in kgspin-blueprint (`references/schemas/`) and no
  `v5.4.yaml` existed to name. So `v5.3.yaml` still describes the nineteen
  fields, and two model shapes are stamped `"5.3"`. The exposure is small: no
  compiled v6.3.x artifact carries any of the nineteen fields; they appear only
  in the legacy v0.2.x bundles. The gap closes when blueprint issues
  `v5.4.yaml` and this constant moves to `"5.4"`.
- **`ProtocolMismatchError.MIGRATION_DOC_PATH`** names
  `docs/architecture/schema-v2-spec.md`, a document in kgspin-core.
