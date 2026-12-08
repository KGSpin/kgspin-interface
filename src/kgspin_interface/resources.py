"""Unified Resource Registry contracts.

The `Resource` envelope is kind-agnostic; kind-specific metadata types
live below and are dispatched via the `metadata` dict on `Resource`.
Admin validates per-kind on write.

The `Pointer` union is a discriminated union over four storage
backends (file, https, s3, custom) — consumers hold the `Pointer` and
resolve bytes themselves, enabling S3 / distributed deployments that
disk-walking can't reach.

Notable shape decisions:

1. `FetcherInvocationSpec` renamed to `InvocationSpec` (unified for
   fetchers + plugins; `base_type` literal expanded).
2. `Resource` has a `@model_validator` requiring `pointer` for every
   kind except `tuning_run` — codifies "metadata-only kinds are the
   exception" at the model level.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from kgspin_interface.provenance import ProvenanceTriple


class ResourceKind(StrEnum):
    CORPUS_DOCUMENT = "corpus_document"
    BUNDLE_SOURCE_YAML = "bundle_source_yaml"
    BUNDLE_COMPILED = "bundle_compiled"
    FETCHER = "fetcher"
    PLUGIN = "plugin"
    TUNING_RUN = "tuning_run"
    # Added in 0.6.0
    PIPELINE_CONFIG = "pipeline_config"
    PROMPT_TEMPLATE = "prompt_template"
    # INSTALLATION layer.
    # Source-of-truth for sibling repos (admin, core, demo app).
    INSTALLATION_CONFIG = "installation_config"
    # The world-graph persistence / navigation backend as a registered,
    # swappable, admin-resolved resource. Mirrors the `llm_model`
    # dedicated-kind pattern.
    # ORTHOGONAL to admin's own `storage.backend` knob (json/surrealdb/
    # sqlite — where admin stores its OWN resource records): this kind
    # governs the world-graph store consumers resolve, nothing else.
    GRAPH_BACKEND = "graph_backend"


class ResourceStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    DEPRECATED = "deprecated"


# ------------------------- Pointer union -------------------------


class _PointerBase(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class FilePointer(_PointerBase):
    """Local filesystem pointer. Admin validates against its store_root
    + blocklist on write."""

    type: Literal["file"] = "file"
    value: str  # absolute path


class HttpsPointer(_PointerBase):
    """HTTPS URL. Admin rejects http:// via URL-validation on write."""

    type: Literal["https"] = "https"
    value: str  # MUST start with "https://"


class S3Pointer(_PointerBase):
    """S3 URL of the form `s3://<bucket>/<key>`."""

    type: Literal["s3"] = "s3"
    value: str


class CustomPointer(_PointerBase):
    """Escape hatch for cluster-local storage schemes. `scheme` must
    match a pre-registered handler in admin."""

    type: Literal["custom"] = "custom"
    scheme: str
    value: str


Pointer = Annotated[
    FilePointer | HttpsPointer | S3Pointer | CustomPointer,
    Field(discriminator="type"),
]


# ------------------------- Provenance -------------------------


class Provenance(BaseModel):
    """Registry-side provenance metadata stamped by admin on every
    resource. Immutable — changes require a re-registration (admin
    applies them via ``model_copy(update=...)`` + re-write, never
    in-place mutation)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    registered_at: datetime
    registered_by: str  # actor id — propagated from X-Actor header / library call
    hash: str | None = None  # sha256 of bytes at pointer, if computed
    compiled_from: str | None = None  # "run:<uuid>" for bundle_compiled only
    last_seen_at: datetime | None = None  # updated by sync operations
    # 0.19.0: admin's sync had no typed slot for
    # "this record was modified" and had to fake it via `last_seen_at`
    # (which means "observed", not "changed"). These two carry the real
    # signal: when the resource record last CHANGED, and which actor
    # changed it. None = never updated since registration.
    updated_at: datetime | None = None
    updated_by: str | None = None  # actor id, same propagation as registered_by


# ------------------------- Resource envelope -------------------------


class Resource(BaseModel):
    """Kind-agnostic registry envelope.

    Kind-specific metadata lives in the `metadata` dict; admin
    validates per-kind on write. `pointer` is required for every kind
    except `tuning_run` (metadata-only) — enforced by the
    `@model_validator` below.

    Deliberately the one NON-frozen envelope model in this module so
    admin can flip `status` in place (draft → active → deprecated).
    `validate_assignment=True` (0.19.0,
    M-2) makes pydantic re-run field and model validators on every
    assignment, so mutability cannot be used to bypass the
    pointer-required invariant (e.g. reassigning `kind` after
    constructing a pointer-less `tuning_run`).
    """

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    id: str
    # frozen=True: a registered envelope's kind is identity, not state —
    # reassigning it was the verified M-2 bypass (kind flip after
    # constructing a pointer-less tuning_run). Per-field frozen rejects
    # the assignment outright, before any mutation lands.
    kind: ResourceKind = Field(frozen=True)
    pointer: Pointer | None = None  # None only for tuning_run
    metadata: dict[str, Any]
    provenance: Provenance
    status: ResourceStatus = ResourceStatus.DRAFT

    @model_validator(mode="after")
    def _pointer_required_except_tuning_run(self) -> Resource:
        if self.pointer is None and self.kind != ResourceKind.TUNING_RUN:
            raise ValueError(
                f"Resource kind={self.kind.value!r} requires a non-None "
                f"pointer; only {ResourceKind.TUNING_RUN.value!r} may "
                f"omit it (metadata-only kind)."
            )
        return self


# ------------------------- Kind-specific metadata -------------------------


class CorpusDocumentMetadata(BaseModel):
    """Metadata for a `corpus_document` resource — raw fetched document
    registered by a `DocumentFetcher`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    domain: str
    source: str
    # source-defined keys, e.g. {source_key: "...", doc_class: "...", year: "2025"}
    identifier: dict[str, str]
    # optional disambiguator, e.g. "filing_date:2025-12-15"
    version: str | None = None
    fetch_timestamp: datetime
    mime_type: str | None = None
    bytes_written: int | None = None
    etag: str | None = None
    source_url: str | None = None
    # arbitrary source-specific JSON; NOT rendered by default in admin's
    # export because it may contain vendor-specific secrets or PII
    source_extras: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def safe_for_export_fields(cls) -> frozenset[str]:
        """Fields safe to render in admin's doctor / HITL export."""
        return frozenset(
            {
                "domain",
                "source",
                "identifier",
                "version",
                "fetch_timestamp",
                "mime_type",
                "bytes_written",
                "etag",
                "source_url",
            }
        )


class BundleSourceYamlMetadata(BaseModel):
    """Metadata for a `bundle_source_yaml` resource — the authored
    YAML that gets compiled into a `bundle_compiled` resource."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    domain: str
    trained_on_class: str | None = None  # free-form document-class label
    bundle_yaml_hash: str  # sha256 of canonical YAML bytes
    source_repo: str | None = None  # e.g. "kgspin-blueprint"
    source_commit: str | None = None
    source_path: str | None = None
    # Optional typed carriage; see the field comment on BundleCompiledMetadata. For source YAML
    # the triple identifies the authoring state (blueprint commit +
    # declared bundle/pipeline versions) so a `provenance_id` declared
    # in source YAML is no longer silently dropped.
    provenance_triple: ProvenanceTriple | None = None

    @classmethod
    def safe_for_export_fields(cls) -> frozenset[str]:
        return frozenset(
            {
                "domain",
                "trained_on_class",
                "bundle_yaml_hash",
                "source_repo",
                "source_commit",
                "source_path",
                "provenance_triple",
            }
        )


class BundleCompiledMetadata(BaseModel):
    """Metadata for a `bundle_compiled` resource — the compiled
    `bundle.json` that `validate_pipeline_bundle` / Core consume."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    domain: str
    # consumed by kgspin_interface.schema.validate_pipeline_bundle
    bundle_schema_version: str
    # sha256 of canonical JSON of kgspin_interface.bundle.Bundle
    bundle_hash: str
    compiled_at: datetime
    compiler: str  # e.g. "kgspin-core@1.5.3"
    trained_on_class: str | None = None
    # back-link to bundle_source_yaml if compiled from one
    source_bundle_id: str | None = None
    # The typed slot for the
    # fleet identity triple. Pre-fix, admin's mirror of this shape was
    # `extra="forbid"` with no field for it, so sync DROPPED the triple
    # on the floor. Optional for back-compat; emitters stamp
    # it at compile time, consumers gate comparisons on it. The
    # `extra="forbid"` posture stays — carriage is via this typed
    # field, never via `extra="allow"`.
    provenance_triple: ProvenanceTriple | None = None

    @classmethod
    def safe_for_export_fields(cls) -> frozenset[str]:
        # All fields are safe — none contain user data.
        return frozenset(
            {
                "domain",
                "bundle_schema_version",
                "bundle_hash",
                "compiled_at",
                "compiler",
                "trained_on_class",
                "source_bundle_id",
                "provenance_triple",
            }
        )


class InvocationSpec(BaseModel):
    """Unified invocation spec for fetchers and plugins.

    `base_type` discriminates which kind of invokable this describes;
    subclasses of `BasePlugin` (including `DocumentFetcher`) use the
    matching literal. Exactly one of `image` / `module_path` /
    `binary_name` is expected to be set, but the model doesn't enforce
    which — admin's invocation-launcher picks the one present.

    Renamed from `FetcherInvocationSpec`
    to unify fetcher + plugin invocation shapes; `base_type` literal
    expanded from `["DocumentFetcher"]` to include the four plugin
    hubs.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    fetcher_id: str  # retained name; applies to plugins too
    contract_version: str  # version of the target ABC (DocumentFetcher or hub)
    base_type: Literal[
        "DocumentFetcher",
        "DocumentPlugin",
        "NormalizationPlugin",
        "SynthesisPlugin",
        "SievePlugin",
    ]
    image: str | None = None  # OCI image ref, e.g. "ghcr.io/org/x:v1"
    module_path: str | None = None  # dotted Python path, "pkg.module:ClassName"
    binary_name: str | None = None  # stdio-subprocess contract (future)
    extras: dict[str, Any] = Field(default_factory=dict)


def derive_default_fetcher_pointer(spec: InvocationSpec) -> Pointer:
    """Derive a sensible default `Pointer` for a fetcher/plugin `InvocationSpec`.

    Precedence: `module_path` > `image` > `binary_name`. Returns a
    `CustomPointer` whose `scheme` matches the selected handle:

    - `scheme="python-module"`, `value="<dotted.module.path>:<ClassName>"` —
      colon-separated grammar matching PEP 621 `[project.scripts]` entry
      points (e.g. `myscript = "my_pkg.cli:main"`) and the registry
      service's python-module handler.
    - `scheme="oci-image"`, `value=<image ref>` — e.g. "ghcr.io/org/x:v1".
    - `scheme="stdio-binary"`, `value=<binary_name>` — for the future
      stdio-subprocess invocation contract.

    Raises `ValueError` (naming all three field names) if none of
    `module_path` / `image` / `binary_name` is populated. `InvocationSpec`
    itself does not enforce exactly-one-set; admin's launcher picks
    whichever is present, and the helper fails loudly on a spec with
    zero handles so the caller knows which knob to populate.

    `module_path` precedence is deliberate: most in-cluster fetchers
    today are registered by dotted path (an application's document
    landers, a workflow's gold fetcher), and the registry's launcher prefers
    the in-process path
    when both `module_path` and `image` are set.

    Permissive on legacy `module_path`: if the value lacks a `:`, the
    helper passes it through verbatim — admin's validator owns the
    strictness decision; interface faithfully reflects what the caller
    supplied.
    """
    if spec.module_path is not None:
        return CustomPointer(scheme="python-module", value=spec.module_path)
    if spec.image is not None:
        return CustomPointer(scheme="oci-image", value=spec.image)
    if spec.binary_name is not None:
        return CustomPointer(scheme="stdio-binary", value=spec.binary_name)
    raise ValueError(
        "InvocationSpec has no invocation handle set; populate one of "
        "`module_path`, `image`, or `binary_name` before deriving a pointer."
    )


class FetcherMetadata(BaseModel):
    """Metadata for a `fetcher` resource — registered `DocumentFetcher`
    implementation."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    spec: InvocationSpec  # spec.base_type MUST == "DocumentFetcher"
    capabilities: tuple[str, ...] = ()  # free-form source/doc-class labels
    owner: str | None = None  # team/repo name
    description: str = ""

    @classmethod
    def safe_for_export_fields(cls) -> frozenset[str]:
        return frozenset({"spec", "capabilities", "owner", "description"})


class PluginMetadata(BaseModel):
    """Metadata for a `plugin` resource — registered plugin hub
    implementation.

    Plugins here are the 4-hub classes (DocumentPlugin,
    NormalizationPlugin, SynthesisPlugin, SievePlugin). `DocumentFetcher`
    is registered as `kind=FETCHER` even though it is also a BasePlugin
    subclass — split by intent, not inheritance.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    # spec.base_type MUST be one of the 4 plugin hubs (not DocumentFetcher)
    spec: InvocationSpec
    # subset of {"document","normalization","synthesis","sieve"}
    hubs: tuple[str, ...]
    priority: int
    schema_version: str
    owner: str | None = None
    description: str = ""

    @classmethod
    def safe_for_export_fields(cls) -> frozenset[str]:
        return frozenset(
            {
                "spec",
                "hubs",
                "priority",
                "schema_version",
                "owner",
                "description",
            }
        )


class PipelineConfigMetadata(BaseModel):
    """Admin-indexable metadata for a registered `pipeline_config`
    resource (added in 0.6.0).

    The full PipelineConfig YAML (stages + fusion policy + diagnostics)
    lives in bytes at `Resource.pointer`. Admin stores only the
    indexable summary below. Readers fetch the pointer via
    `client.resolve_pointer(id)` and parse the YAML into a
    `kgspin_interface.pipelines.PipelineConfig` model themselves.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str  # canonical id — e.g. "agentic_flash"
    version: str  # semver — e.g. "1.0.0"
    # PipelineConfig schema version; bumps with
    # `kgspin_interface.version.PIPELINE_CONFIG_SCHEMA_VERSION`
    schema_version: int
    description: str
    stages_count: int  # denormalized; admin UI list-view cheap sort
    # denormalized; fleet-ops "which vendors does this hit"
    backends_used: tuple[str, ...]
    fusion_policy: Literal["union", "latest_wins", "h_l_reconcile"]

    @classmethod
    def safe_for_export_fields(cls) -> frozenset[str]:
        # All fields are safe — none contain user data or secrets.
        return frozenset(
            {
                "name",
                "version",
                "schema_version",
                "description",
                "stages_count",
                "backends_used",
                "fusion_policy",
            }
        )


class PromptTemplateMetadata(BaseModel):
    """Admin-indexable metadata for a registered `prompt_template`
    resource (added in 0.6.0).

    The template text lives in bytes at `Resource.pointer`. Admin
    stores only the indexable fields below. Prompts are independently
    versionable so operators can A/B-test them without rewriting
    pipelines.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str  # canonical id — e.g. "h_module_v1"
    version: str  # semver — e.g. "1.0.0"
    template_hash: str  # sha256 of template bytes
    description: str = ""  # optional one-liner
    # advisory list of pipeline names / agent types
    intended_for: tuple[str, ...] = ()

    @classmethod
    def safe_for_export_fields(cls) -> frozenset[str]:
        return frozenset(
            {"name", "version", "template_hash", "description", "intended_for"}
        )


class InstallationConfigMetadata(BaseModel):
    """Admin-indexable metadata for a registered `installation_config`
    resource.

    Mirrors the `InstallationConfigVersion` envelope (see
    `kgspin_interface.installation`). Admin's storage layer marshals
    the version envelope into the `Resource.metadata` dict — admin
    validates on write per its own ResourceKind conventions.

    The full `InstallationConfig` body lives in canonical-JSON bytes at
    `Resource.pointer`, NOT in this metadata dict. Readers fetch the
    pointer via `client.resolve_pointer(id)` and re-hash it to verify
    the recorded `installation_version_hash`.

    Body / envelope separation: changing `comment` / `display_name` /
    `authored_by` produces a new metadata envelope but does NOT change
    `installation_version_hash`. Two registrations of the same body
    collapse on the hash (admin's storage layer de-duplicates).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    installation_version_hash: str  # sha256 of canonical JSON of InstallationConfig
    commit_id: str  # short hash id (first 12 chars of installation_version_hash)
    comment: str = Field(min_length=1)  # change-justification, required non-empty
    display_name: str = Field(default="", max_length=80)  # admin Settings list label
    parent_version_hash: str | None = None  # back-link in the version chain
    authored_by: str  # actor id propagated from admin's X-Actor / library call
    authored_at: datetime  # ISO-8601 UTC per the canonical-form contract
    # Pinned to `kgspin_interface.version.INSTALLATION_CONFIG_SCHEMA_V1`
    schema_version: int

    @classmethod
    def safe_for_export_fields(cls) -> frozenset[str]:
        # All fields are safe — none contain user data or secrets. The
        # `comment` field is admin-authored at write time and may be
        # surfaced in operator UIs; it is not an exfiltration risk.
        return frozenset(
            {
                "installation_version_hash",
                "commit_id",
                "comment",
                "display_name",
                "parent_version_hash",
                "authored_by",
                "authored_at",
                "schema_version",
            }
        )


class GraphBackendMetadata(BaseModel):
    """Admin-indexable metadata for a registered ``graph_backend``
    resource — the world-graph persistence / navigation
    backend that core / loom / a demo app resolve instead of importing a
    database directly.

    Mechanical mirror of the ``llm_model`` dedicated-kind
    pattern: a small, typed, *non-secret* record. The ``adapter`` is a
    ``python-module`` ``CustomPointer`` (same
    scheme fetchers use) naming the class that satisfies
    ``kgspin_interface.graph_store.GraphStore``. The runtime resolver
    (``GraphStoreResolver`` + ``build_graph_store``) imports that pointer
    and constructs the live store.

    **Secrets boundary.** This record holds
    only the *non-secret* connection shape: the engine name, the
    namespace / database, and the **NAMES** of the environment variables
    that carry the connection URL and credentials — never the URL or the
    credentials themselves. The adapter reads ``os.environ[url_env]`` etc.
    at construction time; the URL + secrets are env-injected at deploy
    time and are never serialized into a registry record, bundle, or
    pipeline YAML. ``safe_for_export_fields()`` therefore returns the full
    field set — there is nothing to redact.

    **Orthogonality.** This is NOT admin's ``storage.backend`` (json /
    surrealdb / sqlite, in the registry service's storage factory) — that
    selects where admin stores its *own* resource records. ``engine``
    here describes the *world-graph* store; the two are different stores
    with different schemas and different owners.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str  # canonical backend id — e.g. "surrealdb"
    version: str  # caller-supplied — e.g. "1"
    engine: str  # "surrealdb" today; "neo4j" / "memgraph" / … later
    # python-module CustomPointer to the GraphStore implementation, e.g.
    # CustomPointer(scheme="python-module",
    #   value="my_adapter:MyGraphStore").
    # Admin validates the scheme + value format on write; admin never
    # imports or executes it (the consumer's resolver does, with its own
    # allowlisting).
    adapter: Pointer
    namespace: str = "world"  # NON-secret connection config
    database: str = "world"  # NON-secret connection config
    # NAMES of env vars holding the connection URL + credentials — NEVER
    # the values. Mirrors the existing ProvenanceStore.from_env contract.
    url_env: str = "KGSPIN_PROVENANCE_DB_URL"
    user_env: str = "KGSPIN_PROVENANCE_DB_USER"
    password_env: str = "KGSPIN_PROVENANCE_DB_PASSWORD"
    # advisory capability tags — e.g. ("traversal", "edge-key-lookup")
    capabilities: tuple[str, ...] = ()

    @classmethod
    def safe_for_export_fields(cls) -> frozenset[str]:
        # All fields are safe — the record holds non-secret connection
        # shape and env-var NAMES only (never URLs or credentials).
        return frozenset(
            {
                "name",
                "version",
                "engine",
                "adapter",
                "namespace",
                "database",
                "url_env",
                "user_env",
                "password_env",
                "capabilities",
            }
        )


# ------------------------- Typed metadata helper -------------------------


# Dispatch table: ResourceKind → the metadata pydantic class that
# validates ``Resource.metadata`` for that kind. Kept as a module-level
# dict (not a method) so consumers can extend it if they add custom
# kinds — though extending it is discouraged; the canonical set here is
# what admin writes.
_KIND_TO_METADATA: dict[ResourceKind, type[BaseModel]] = {
    ResourceKind.CORPUS_DOCUMENT: CorpusDocumentMetadata,
    ResourceKind.BUNDLE_SOURCE_YAML: BundleSourceYamlMetadata,
    ResourceKind.BUNDLE_COMPILED: BundleCompiledMetadata,
    ResourceKind.FETCHER: FetcherMetadata,
    ResourceKind.PLUGIN: PluginMetadata,
    ResourceKind.PIPELINE_CONFIG: PipelineConfigMetadata,
    ResourceKind.PROMPT_TEMPLATE: PromptTemplateMetadata,
    ResourceKind.INSTALLATION_CONFIG: InstallationConfigMetadata,
    ResourceKind.GRAPH_BACKEND: GraphBackendMetadata,
    # TUNING_RUN intentionally absent — its metadata lives in the
    # ``tuning`` module; consumers that need typed tuning-run metadata
    # import it from there and validate explicitly.
}


class ResourceMetadataValidationError(ValueError):
    """Raised by ``typed_metadata()`` when ``Resource.metadata`` does
    not validate against the pydantic class for ``Resource.kind``.

    Wraps the underlying ``pydantic.ValidationError`` so callers get a
    single exception type to handle without pulling pydantic into
    their error-handling code paths.
    """


def typed_metadata(resource: Resource) -> BaseModel:
    """Validate ``resource.metadata`` against the canonical metadata
    class for ``resource.kind`` and return the typed instance.

    Consumers use this at the consumption boundary — e.g. an application's
    ``PipelineResolver.resolve()`` or a workflow's gold-data lookup —
    to trade a permissive ``dict[str, Any]`` for a typed model the
    rest of their code can field-access safely.

    Admin already validates on write; this helper catches drift on
    read (schema upgrades, manual JSON edits, cross-repo version
    skew). The policy is "trust blindly,
    validate at consumption" — this helper makes validation a
    one-liner so consumers pick it up instead of hand-rolling their
    own ``model_validate`` boilerplate.

    Raises:
        ResourceMetadataValidationError: ``resource.metadata`` does
            not match the canonical metadata class for
            ``resource.kind``. The original ``ValidationError`` is
            chained via ``__cause__``.
        KeyError: ``resource.kind`` has no canonical metadata class
            registered (e.g. ``TUNING_RUN`` — see dispatch table
            note). Callers for those kinds should import the metadata
            class directly and call ``model_validate`` themselves.
    """
    try:
        metadata_cls = _KIND_TO_METADATA[resource.kind]
    except KeyError:
        raise KeyError(
            f"typed_metadata: no canonical metadata class registered "
            f"for kind={resource.kind.value!r}. Import the metadata "
            f"class directly (e.g. TuningRunMetadata) and call "
            f"``model_validate`` yourself."
        )
    try:
        return metadata_cls.model_validate(resource.metadata)
    except Exception as exc:
        raise ResourceMetadataValidationError(
            f"Resource {resource.id!r} metadata did not validate "
            f"against {metadata_cls.__name__}: {exc}"
        ) from exc
