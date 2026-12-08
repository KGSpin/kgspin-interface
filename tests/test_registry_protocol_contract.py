"""Self-validating registry-protocol contract test.

0.22.0.

The contract repo must validate the (split) ``ResourceRegistryClient`` family
in-repo, before release — it must not rely solely on kgspin-core's suite. This
module builds a *minimal, working, in-repo* registry client that mirrors
kgspin-core's ``AdminResourceRegistryClient`` surface (read + the eight general
``register_*`` writes, **no** ``register_graph_backend``) and proves:

1. It **structurally satisfies** ``ResourceRegistryClient`` and
   ``ReadOnlyResourceRegistry`` — i.e. a graph_backend-less client is conformant
   again, which is exactly the drift the split closes.
2. It does **not** satisfy ``GraphBackendRegistrar`` / ``ReadWriteResourceRegistry``.
3. The protocol methods are **really callable** with the real contract types —
   a behavioral round-trip (register → get → list → resolve_pointer), not just
   an ``isinstance`` check.

A second client adds ``register_graph_backend`` and is shown to satisfy the full
``ReadWriteResourceRegistry`` (mirrors the registry service's canonical client).
"""

from __future__ import annotations

from datetime import UTC, datetime

from kgspin_interface.ids import corpus_document_id, graph_backend_id
from kgspin_interface.registry_client import (
    GraphBackendRegistrar,
    ReadOnlyResourceRegistry,
    ReadWriteResourceRegistry,
    ResourceRegistryClient,
)
from kgspin_interface.resources import (
    BundleCompiledMetadata,
    BundleSourceYamlMetadata,
    CorpusDocumentMetadata,
    CustomPointer,
    FetcherMetadata,
    FilePointer,
    GraphBackendMetadata,
    PipelineConfigMetadata,
    PluginMetadata,
    Pointer,
    PromptTemplateMetadata,
    Provenance,
    Resource,
    ResourceKind,
    ResourceStatus,
)
from kgspin_interface.tuning import TuningRunMetadata


class MinimalGeneralRegistry:
    """A dict-backed client mirroring kgspin-core's surface: read + the eight
    GENERAL writes, but **no** ``register_graph_backend``. Dependency-free,
    structurally conformant — the in-repo stand-in for the editable-install
    kgspin-core client.
    """

    def __init__(self) -> None:
        self._resources: dict[str, Resource] = {}
        self._pointers: dict[str, Pointer] = {}

    def _store(self, id: str, kind: ResourceKind, pointer: Pointer | None) -> Resource:
        res = Resource(
            id=id,
            kind=kind,
            pointer=pointer,
            metadata={},
            provenance=Provenance(
                registered_at=datetime(2026, 6, 17, tzinfo=UTC),
                registered_by="contract-test",
            ),
            status=ResourceStatus.DRAFT,
        )
        self._resources[id] = res
        if pointer is not None:
            self._pointers[id] = pointer
        return res

    # --- read path ---

    def get(self, id: str) -> Resource | None:
        return self._resources.get(id)

    def list(
        self,
        kind: ResourceKind,
        *,
        domain: str | None = None,
        source: str | None = None,
        status: ResourceStatus | None = None,
        limit: int | None = None,
    ) -> list[Resource]:
        out = [r for r in self._resources.values() if r.kind == kind]
        if status is not None:
            out = [r for r in out if r.status == status]
        if limit is not None:
            out = out[:limit]
        return out

    def resolve_pointer(self, id: str) -> Pointer | None:
        return self._pointers.get(id)

    # --- the eight general writes ---

    def register_corpus_document(
        self, metadata: CorpusDocumentMetadata, pointer: Pointer, actor: str
    ) -> Resource:
        rid = corpus_document_id(
            metadata.domain, metadata.source, metadata.identifier
        )
        return self._store(rid, ResourceKind.CORPUS_DOCUMENT, pointer)

    def register_bundle_source_yaml(
        self, metadata: BundleSourceYamlMetadata, pointer: Pointer, actor: str
    ) -> Resource:
        return self._store("bundle_source:x", ResourceKind.BUNDLE_SOURCE_YAML, pointer)

    def register_bundle_compiled(
        self,
        metadata: BundleCompiledMetadata,
        pointer: Pointer,
        actor: str,
        compiled_from_run_id: str | None = None,
    ) -> Resource:
        return self._store("bundle_compiled:x", ResourceKind.BUNDLE_COMPILED, pointer)

    def register_fetcher(self, metadata: FetcherMetadata, actor: str) -> Resource:
        return self._store("fetcher:x", ResourceKind.FETCHER, None)

    def register_plugin(self, metadata: PluginMetadata, actor: str) -> Resource:
        return self._store("plugin:x", ResourceKind.PLUGIN, None)

    def register_tuning_run(
        self, metadata: TuningRunMetadata, actor: str
    ) -> Resource:
        return self._store("tuning_run:x", ResourceKind.TUNING_RUN, None)

    def register_pipeline_config(
        self, metadata: PipelineConfigMetadata, pointer: Pointer, actor: str
    ) -> Resource:
        return self._store("pipeline_config:x", ResourceKind.PIPELINE_CONFIG, pointer)

    def register_prompt_template(
        self, metadata: PromptTemplateMetadata, pointer: Pointer, actor: str
    ) -> Resource:
        return self._store("prompt_template:x", ResourceKind.PROMPT_TEMPLATE, pointer)


class MinimalFullRegistry(MinimalGeneralRegistry):
    """Adds the admin-only ``register_graph_backend`` → satisfies the full
    ``ReadWriteResourceRegistry`` (mirrors the registry service's canonical client)."""

    def register_graph_backend(
        self, metadata: GraphBackendMetadata, actor: str
    ) -> Resource:
        rid = graph_backend_id(metadata.name, metadata.version)
        return self._store(rid, ResourceKind.GRAPH_BACKEND, metadata.adapter)


# ---------------------------------------------------------------------------
# 1 + 2. Structural conformance of the split.
# ---------------------------------------------------------------------------


def test_general_client_satisfies_read_only_and_client() -> None:
    client = MinimalGeneralRegistry()
    assert isinstance(client, ReadOnlyResourceRegistry)
    assert isinstance(client, ResourceRegistryClient)


def test_general_client_is_not_registrar_or_read_write() -> None:
    # A graph_backend-less client (core's shape) is STILL a valid
    # ResourceRegistryClient — the drift is closed — but is not the full surface.
    client = MinimalGeneralRegistry()
    assert not isinstance(client, GraphBackendRegistrar)
    assert not isinstance(client, ReadWriteResourceRegistry)


def test_full_client_satisfies_every_layer() -> None:
    client = MinimalFullRegistry()
    assert isinstance(client, ReadOnlyResourceRegistry)
    assert isinstance(client, ResourceRegistryClient)
    assert isinstance(client, GraphBackendRegistrar)
    assert isinstance(client, ReadWriteResourceRegistry)


# ---------------------------------------------------------------------------
# 3. Behavioral round-trip — the methods are really callable with real types.
# ---------------------------------------------------------------------------


def test_general_client_behavioral_round_trip() -> None:
    client: ResourceRegistryClient = MinimalGeneralRegistry()

    pointer = FilePointer(value="/corpus/acme/news/doc-1.json")
    meta = CorpusDocumentMetadata(
        domain="finance",
        source="news",
        identifier={"doc_id": "doc-1"},
        fetch_timestamp=datetime(2026, 6, 17, tzinfo=UTC),
    )
    res = client.register_corpus_document(meta, pointer, actor="contract-test")

    # read paths round-trip through the protocol surface
    assert client.get(res.id) is res
    assert res in client.list(ResourceKind.CORPUS_DOCUMENT)
    assert client.resolve_pointer(res.id) == pointer
    assert client.get("missing") is None
    assert client.resolve_pointer("missing") is None


def test_full_client_registers_graph_backend() -> None:
    client: ReadWriteResourceRegistry = MinimalFullRegistry()
    meta = GraphBackendMetadata(
        name="memory",
        version="1",
        engine="in-memory",
        adapter=CustomPointer(
            scheme="python-module",
            value="some.adapter.module:MemoryStore",
        ),
    )
    res = client.register_graph_backend(meta, actor="contract-test")
    assert res.kind == ResourceKind.GRAPH_BACKEND
    assert client.get(res.id) is res
