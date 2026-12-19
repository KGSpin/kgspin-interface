"""V8 Control Plane plugin contract — the 4-hub dispatch surface.

This module is the **single source of truth** for plugin contracts across
the cluster. Core, Admin, and every plugin package import from
here; mismatches in method signatures are rejected by Core at dispatch
time via `BasePlugin.schema_version == SCHEMA_V2`.

The 4-hub split replaces the pre-V8 `DomainPlugin` protocol family,
now retired. Data-pulling responsibility moved out of plugins
entirely — fetchers live on the consumer side (see
[gold.py](gold.py) `GoldDataFetcher`). Plugins handle content
transforms only.

**What a plugin is handed (0.42.0).** The
COMPILED ARTIFACT and the FLOW IDENTITY, through
[PluginContext](plugin.py). The artifact arrives as a
`kgspin_interface.bundle.CompiledArtifact` — a structural type whose
member list is derived from the domain-bundle dictionary of record — so
a plugin reads what a domain can actually author and nothing else.

Before 0.42.0 a plugin's tunables came from a hand-maintained
mirror of one engine's private dataclass, and nineteen fields on that
mirror had no home in any domain schema: reading one returned a
mirrored default, silently, and a plugin gated on that lever ran as a
no-op that looked like a working plugin. Plugins now DECLARE what they
read (`BasePlugin.reads`) and a name the schema does not declare fails
the load with the field named — see `assert_plugin_contract`.

Hub overview:
- `DocumentPlugin.preprocess_document` — bytes to text (iXBRL strip,
  PDF cleaning, markdown conversion).
- `NormalizationPlugin.normalize_entity` — entity canonicalization
  (surface-to-registry-id mapping, name normalization against a master
  data source); return `None` to drop.
- `SynthesisPlugin.synthesize_entities` — multi-chunk entity fusion /
  de-duplication.
- `SievePlugin.filter_triple` — post-extraction triple precision
  filtering (connectivity check, signal-to-noise pruning).

**Dispatch model:** plugins are **domain-agnostic**.
Bundles declare plugin invocations explicitly per hub by
``{name, version}``; Core dispatches in bundle-list order. The
former ``archetype_domains()`` method was REMOVED — a plugin like
``ixbrl_strip`` is usable by any bundle that lists it, regardless of domain.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, cast

from pydantic import BaseModel, ConfigDict, Field

from kgspin_interface.bundle import (
    NATIVE_TUNABLE_NAMES,
    CompiledArtifact,
    undeclared_tunables,
)
from kgspin_interface.exceptions import UndeclaredContractFieldError
from kgspin_interface.schema_dictionary import domain_schema_version
from kgspin_interface.version import SCHEMA_V2


class DocumentMetadata(BaseModel):
    """Minimum-fields guarantee for document-level metadata passed
    into plugin hooks.

    `mime_type` and `source_url` are non-optional at the contract
    level. Per-source extensions go
    in `extras` so landers can attach vendor-specific fields without
    a contract amendment every time. `extra="forbid"` on the model
    itself guards the top-level surface — only `extras` is open.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    mime_type: str
    source_url: str
    fetch_timestamp: str | None = None
    etag: str | None = None
    extras: dict[str, Any] = Field(default_factory=dict)


class FlowIdentity(BaseModel):
    """WHICH compiled artifact this extraction is running against.

    Five fields, and the reason there are five is that fewer cannot answer
    "was this run the same as that one". ``domain`` and ``domain_version``
    say which domain and which revision of it; ``schema_version`` says which
    dictionary the artifact conforms to, which is what says whether a block
    can be PRESENT at all; ``digest`` is over the whole artifact, so a
    one-token stoplist edit is a different identity; ``linguistic_pack``
    names the vocabulary that was inlined, because two artifacts with the
    same domain content and different packs split sentences differently and
    therefore produce different graphs.

    A plugin REPORTS with these; it does not tune on them. They are
    deliberately not part of :data:`~kgspin_interface.bundle.NATIVE_TUNABLES`
    and are not accepted in :attr:`BasePlugin.reads`.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    domain: str
    domain_version: str
    schema_version: str
    digest: str
    linguistic_pack: str = ""

    @classmethod
    def of(cls, artifact: CompiledArtifact) -> FlowIdentity:
        """Read the identity off a compiled artifact.

        One construction site, so a caller cannot assemble a partial identity
        by hand and have it look like a complete one in a ledger.
        """
        pack = artifact.linguistic_pack or {}
        name, version = pack.get("name", ""), pack.get("version", "")
        return cls(
            domain=artifact.domain,
            domain_version=artifact.version,
            schema_version=artifact.schema_version,
            digest=artifact.digest,
            linguistic_pack=f"{name}@{version}" if name or version else "",
        )


class PluginContext(BaseModel):
    """Extraction-time context passed into every plugin hook.

    Frozen — plugins read, they don't mutate.

    **Carries the compiled artifact** (0.42.0).
    The pre-cutover context deliberately withheld the bundle and passed two
    flattened strings instead, on the reasoning that a plugin should see the
    contract surface rather than engine internals. The reasoning was right and
    the implementation had the wrong object: what it withheld was one engine's
    private dataclass, and what a plugin needs is the DOMAIN's own compiled
    artifact. Handing over the artifact through
    :class:`~kgspin_interface.bundle.CompiledArtifact` — a structural type
    whose members are derived from the dictionary of record — gives the plugin
    the domain's declarations and still exposes no engine internal.

    ``artifact`` is typed as ``Any`` at the pydantic layer and as
    ``CompiledArtifact`` for readers and type-checkers: it is a live reader
    object, not wire data, and must not be coerced, copied or serialized into
    a bundle hash. :meth:`compiled_artifact` is the typed accessor.
    """

    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    flow: FlowIdentity
    artifact: Any = Field(
        description=(
            "The compiled artifact, satisfying "
            "`kgspin_interface.bundle.CompiledArtifact`. Read through "
            "`PluginContext.compiled_artifact`."
        ),
    )
    main_entity: str
    source_document: str
    document_metadata: DocumentMetadata
    chunk_id: str | None = None

    @property
    def compiled_artifact(self) -> CompiledArtifact:
        """The compiled artifact, typed."""
        return cast(CompiledArtifact, self.artifact)


class BasePlugin(ABC):
    """Root ABC for every kgspin plugin.

    Subclasses set ``name`` and ``version`` (both class attributes,
    required), may override ``priority``, and implement whichever
    Hub ABC(s) they participate in. ``schema_version`` MUST remain
    equal to ``SCHEMA_V2`` or the plugin is rejected at load time
    with ``ProtocolMismatchError``.

    Class attributes:
        name: plugin identifier; must be set by every subclass.
            Bundles reference plugins by this name.
        version: SemVer string; must be set by every subclass.
            Bundles pin plugins by ``{name, version}``; the admin
            fetcher caches by this key.
        schema_version: the V8 contract version the plugin was built
            against. Defaults to ``SCHEMA_V2`` and should not be
            overridden.
        priority: reserved for future use. Not
            consulted by 1.0.0 dispatch — bundle list order is the
            dispatch order.
        reads: which tunables on the plugin-facing contract this plugin
            reads off the compiled artifact. Names come from
            ``kgspin_interface.bundle.NATIVE_TUNABLE_NAMES``. Declaring
            them is what makes :func:`assert_plugin_contract` able to
            refuse a dead field BEFORE the first document. Empty means
            the plugin reads no tunables — a document preprocessor that
            only looks at bytes and mime type is a real example, and it
            is not required to invent a declaration.
    """

    name: str
    version: str
    schema_version: str = SCHEMA_V2
    priority: int = 100
    reads: tuple[str, ...] = ()


class DocumentPlugin(BasePlugin):
    """HUB 1: Document Preprocessing (bytes -> string).

    Runs **before** any core text-transformation (docling,
    beautifulsoup, html-entity decoding). Typical implementations:
    inline-markup tag stripping for structured filings, PDF text
    extraction, markdown-to-plain-text conversion, HTML entity decoding.

    Plugins see original raw bytes. In a multi-plugin chain, each
    plugin in the dispatch list receives the previous plugin's
    output re-encoded as bytes until the last plugin returns the
    final string.
    """

    @abstractmethod
    def preprocess_document(
        self, raw_content: bytes, context: PluginContext
    ) -> str:
        """Process raw bytes into plain text.

        Implementations route on
        ``context.document_metadata.mime_type`` or
        ``context.document_metadata.extras`` when they need to
        handle multiple input formats. Return the cleaned string;
        downstream extraction consumes this value verbatim. Raise
        `PreprocessingError` when the document cannot be transformed
        without corrupting it.
        """


class PreprocessingError(Exception):
    """A document plugin cannot transform a document without corrupting it.

    ``DocumentPlugin.preprocess_document`` raises it instead of returning
    damaged text. The engine then stops that document instead of passing
    damaged text on. ``context`` holds optional structured detail for triage
    (for example the plugin name and the parser stage); it is copied, and
    ``{}`` when not given.
    """

    def __init__(self, message: str = "", *, context: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.context: dict[str, Any] = dict(context) if context else {}


class NormalizationPlugin(BasePlugin):
    """HUB 2: Entity Normalization (refinement).

    Runs post-H-Module, pre-DocumentContext for each entity in the
    inventory. Typical implementations: surface-to-registry-id mapping,
    entity-name canonicalization against a master data source,
    person-name deduplication.
    """

    @abstractmethod
    def normalize_entity(
        self, entity: Any, context: PluginContext
    ) -> Any | None:
        """Canonicalize an entity, or drop it.

        Return value contract:
            - Return the (possibly modified) entity to keep it in
              the inventory.
            - Return ``None`` to **DROP** the entity. Core's
              post-dispatch filter removes None results before the
              final result payload. Use this for explicit "this was
              not actually an entity of my domain" rejection —
              distinct from raising an exception (which Core logs at
              ERROR level via the permissive-on-failure policy).
        """


class SynthesisPlugin(BasePlugin):
    """HUB 3: Entity Synthesis / Consolidation.

    Runs during H-Module entity fusion, before L-Module relationship
    extraction. Typical implementations: multi-chunk entity fusion,
    de-duplication across formatting variants, co-reference chain
    resolution.

    **Contract:** output entities MUST trace to input candidates.
    Plugins may fuse, split, or drop — they may NOT fabricate
    entities from whole cloth. Core asserts this via lineage-
    provenance tests and raises ``PluginContractViolation`` on
    violation.
    """

    @abstractmethod
    def synthesize_entities(
        self, candidates: list[Any], context: PluginContext
    ) -> list[Any]:
        """Fuse or reconcile a collection of candidate entities into
        a unified list.

        Input is the union of extraction candidates for a document.
        Output is the merged list Core commits. Every output entity
        must derive from one or more input candidates — no
        fabrication.
        """


class SievePlugin(BasePlugin):
    """HUB 4: Triple Sieve (precision filtering).

    Runs last on each candidate triple post-extraction. Typical
    implementations: connectivity checks, signal-to-noise pruning,
    domain-specific anchor validation.

    **Semantics:** any-false-drops. If ANY plugin in the dispatch
    chain returns ``False`` for a given triple, that triple is
    dropped. Consensus models (majority-vote, weighted-vote) are NOT
    supported — a future Hub ships if needed.

    **Permissive-on-failure:** a plugin that raises has its vote
    default to "keep". Other plugins' votes still apply. A crashing
    plugin cannot silently destroy extracted data.
    """

    @abstractmethod
    def filter_triple(
        self,
        subject: Any,
        predicate: str,
        obj: Any,
        context: PluginContext,
    ) -> bool:
        """Return ``True`` to keep the triple, ``False`` to reject.

        Called for each candidate triple post-extraction. Rejections
        are not logged as failures; they are the sieve's intended
        operational mode. Exceptions ARE logged at ERROR level
        (permissive-on-failure).
        """


# ---------------------------------------------------------------------------
# Load-time contract gate
# ---------------------------------------------------------------------------


def assert_plugin_contract(plugin: type[BasePlugin] | BasePlugin) -> None:
    """Refuse a plugin whose declared reads are not on the contract.

    Called by the host BEFORE the first document — the whole value of the
    check is in *when* it runs. A dead field discovered at load costs one
    edit; the same field discovered never, because the read returned a
    mirrored default and the plugin quietly did nothing, is what this gate
    exists to make impossible.

    Two checks, and both are cheap:

    * ``schema_version`` must equal :data:`~kgspin_interface.version.SCHEMA_V2`
      (the long-standing V8 gate), raising ``ProtocolMismatchError``.
    * every name in ``reads`` must be on the plugin-facing tunables contract,
      raising :class:`~kgspin_interface.exceptions.UndeclaredContractFieldError`
      naming ALL the offenders at once.

    Raises:
        ProtocolMismatchError: the plugin was built against another contract
            version.
        UndeclaredContractFieldError: the plugin reads a field the
            domain-bundle schema does not declare.
    """
    from kgspin_interface.exceptions import ProtocolMismatchError

    name = str(getattr(plugin, "name", "") or "")
    declared_schema = getattr(plugin, "schema_version", None)
    if declared_schema != SCHEMA_V2:
        raise ProtocolMismatchError(
            expected=SCHEMA_V2,
            got=None if declared_schema is None else str(declared_schema),
            artifact_path=f"plugin {name!r}" if name else None,
        )

    reads = tuple(getattr(plugin, "reads", ()) or ())
    missing = undeclared_tunables(reads)
    if missing:
        raise UndeclaredContractFieldError(
            plugin=name,
            fields=missing,
            schema_version=domain_schema_version(),
            known=NATIVE_TUNABLE_NAMES,
        )
