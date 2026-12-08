"""Schema version constant for the KGSpin contract layer.

Retired in 0.5.0:
    `FileStoreLayout` (class) and the module-level `iter_artifacts`
    function in `kgspin_interface.landers`. Replaced by the pointer-
    discriminated-union model in `kgspin_interface.resources` (Pointer
    = FilePointer | HttpsPointer | S3Pointer | CustomPointer) and
    the `ResourceRegistryClient` Protocol.

Retired in 0.4.0:
    `CORE_PROTOCOL_VERSION`, `MIN_SUPPORTED_PROTOCOL_VERSION`, and the
    entire `kgspin_interface.protocols` module (`DomainPlugin` /
    `BundleProvider` / `CorpusFetcher` / `DomainExpert` / `EvalDataset`).
    They governed the pre-V8 plugin protocol family; V8 compatibility
    is governed by `SCHEMA_V2` (via `BasePlugin.schema_version`).

Retired in 0.2.0:
    `SCHEMA_VERSION` (previously `"0.1.0"`). Claimed a "pydantic types
    version" axis independent of `SCHEMA_V2`, but the pydantic classes
    in this repo use no field aliases and are 1:1 with the bundle wire
    format — the "separate" axis was illusory.

## Live version namespaces

- **Bundle contract** — `SCHEMA_V2` in this module; mirrored as
  `bundle_schema_version` on every compiled `bundle.json`. The
  `assert_schema_compatible` gate accepts the current value plus a computed
  transition set while kgspin-blueprint recompiles on-disk bundles; older
  values are dropped once the migration completes (see
  `_TRANSITION_ACCEPTED_BUNDLE_SCHEMA_VERSIONS` in `kgspin_interface.schema`).
- **DocumentFetcher contract** — `DOCUMENT_FETCHER_CONTRACT_VERSION`
  in this module (added in 0.5.0). Pinned by every
  `DocumentFetcher` subclass via `contract_version = …` class attr.
  Current value: `"1.0"`.
- **PipelineConfig schema** — `PIPELINE_CONFIG_SCHEMA_VERSION` in
  this module (added in 0.6.0). int, starts at `1`. Bumps when
  `PipelineConfig` / `PipelineStage` shape changes. Admin validates
  registered `PipelineConfigMetadata.schema_version` matches.
- **Per-bundle tuning iteration** — `Bundle.version` pydantic field
  on the Bundle artifact itself. Examples: `"v22d"`, `"v28"`.
- **Ontology / YAML source schema** — `domain_schema_version` key at
  the top level of each source YAML, stamped by the tool that writes the YAML. Current
  value: `"5.6.0"`.

**This is the complete axis set going forward.** Adding a new version
constant here is a design decision — do not introduce ad-hoc
version axes that mirror existing ones at a different layer.

## Bundle bump policy (the version bump policy)

**additive field changes bump minor** (e.g., 2.0 → 2.1); **breaking field
changes bump major** (e.g., 2.0 → 3.0).

Range constraints (``Field(ge=..., le=...)``) on bundle fields can newly
reject values that previously parsed without bounds, so adding them is a
breaking change → major value bump. Existing on-disk bundles whose tunables
sit within the bounds continue to validate; bundles with out-of-range
tunables fail validation.

The identifier ``SCHEMA_V2`` keeps its historical name for import stability
(every ``from kgspin_interface import SCHEMA_V2`` keeps working); its value
is the current bundle schema version.
"""

# The authoritative bundle contract version. Bundles declare it in their
# top-level `bundle_schema_version` field on the compiled bundle.json;
# kgspin-core fails fast on mismatch via `assert_schema_compatible`.
#
# HOW TO PICK THE NEXT VALUE:
#
#   **The constant FOLLOWS THE ARCHIVED ARTIFACT, not its own increment
#   history.** Each value names a file in kgspin-blueprint's
#   `references/schemas/` (e.g. `v4.yaml` for "4").
#
# Do not reason from "3.2 plus one additive change is 3.3". Reason from which
# file in kgspin-blueprint's `references/schemas/` the contract now IS. A value
# that does not name a file in that directory is not a schema version.
#
# Minor-vs-major is therefore deliberately NOT expressed by this value's shape.
# The archive directory is the lineage record; see the `version_lineage` block
# in references/schemas/v4.yaml for what every previous value meant and whether
# an artifact exists for it.
#
# A DRIFT TRIANGLE binds this constant to the archive and to the Bundle model:
# a semantic model change without a version bump fails CI, and a bump to a
# version with no archived artifact fails CI (leg B, naming the missing path).
# The transition-acceptance set in `kgspin_interface.schema` is computed from
# this constant. `Bundle.bundle_schema_version` is required-explicit (no
# default) and must name an archived version.
#
# What a bundle field MEANS, and who may change it, is contract: a version can
# move without the Bundle model moving (leg C, the model fingerprint, then stays
# put), as it did for "4" → "4.1" → "4.2".
#
# What a stamp ADVERTISES is that a bundle may carry the fields that version
# defines (e.g. a typed `domain_ontology` block from "3.2" on). It does NOT
# assert the bundle declares them, and it is not the gate for kgspin-core's
# hard-require: core refuses to compile a bundle that omits the ontology
# regardless of the version stamp. Two independent conditions; do not
# conflate them.
#
# Known limitation: since 0.42.0 the `Bundle` model no longer carries nineteen
# fields that `references/schemas/v5.3.yaml` describes (see bundle.py), while
# the value is still "5.3"; it moves to "5.4" when `v5.4.yaml` is issued.
SCHEMA_V2: str = "5.3"

# DocumentFetcher ABC contract version. Fetcher
# implementations set `contract_version = DOCUMENT_FETCHER_CONTRACT_VERSION`
# as a class attribute; admin's `doctor` check compares the plugin's
# declared version against this canonical value to surface drift.
DOCUMENT_FETCHER_CONTRACT_VERSION: str = "1.0"

# PipelineConfig / PipelineStage shape version. Bumps
# when `kgspin_interface.pipelines.PipelineConfig` or `PipelineStage`
# field shape changes. `PipelineConfigMetadata.schema_version` on
# registered resources MUST match this value; admin validates on
# register. int (not str) — monotonic bump counter distinct
# from the `SCHEMA_V2` wire-contract version.
PIPELINE_CONFIG_SCHEMA_VERSION: int = 2

# InstallationConfig schema version (INSTALLATION layer). Bumps when
# `kgspin_interface.installation.InstallationConfig` field shape changes.
# Bump policy mirrors the version bump policy (see Bundle bump policy above):
# **additive field changes bump minor** (V1 → V1.1 → V1.2…); **breaking
# field changes bump major** (V1 → V2, new constant
# `INSTALLATION_CONFIG_SCHEMA_V2` lands at that point).
#
# Monotonic int counter, parallel to `PIPELINE_CONFIG_SCHEMA_VERSION`;
# distinct from the `SCHEMA_V2` wire-contract version. Admin validates on
# register that an `installation_config` resource's
# `InstallationConfigMetadata.schema_version` matches the canonical
# value below.
#
# `INSTALLATION_CONFIG_SCHEMA` is the canonical alias consumers should
# import; it always points at the current canonical value (V1 today,
# bumped at each major).
INSTALLATION_CONFIG_SCHEMA_V1: int = 1
INSTALLATION_CONFIG_SCHEMA: int = INSTALLATION_CONFIG_SCHEMA_V1

# ExtractionRecord format MAJOR (0.44.0). The version axis for the ONE
# graph record the extraction cache stores and every `GraphSource` returns. It
# is added under the rule above (a new version constant is a design
# decision).
#
# The value travels as `ExtractionRecord.format_version`, a VALUE; no field
# NAME carries a version. It is the MAJOR only: within a major, changes are
# additive and readers ignore fields they do not know, so an additive change
# does NOT move this number. A breaking change is a new major, with a
# migration job; a reader refuses a major it does not
# know (`ExtractionRecordFormatError`).
EXTRACTION_RECORD_FORMAT_VERSION: int = 1
