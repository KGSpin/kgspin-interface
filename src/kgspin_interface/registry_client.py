"""Resource-registry Protocols — the contract core and applications code against.

The registry service ships the canonical implementation; sibling repos inject a
client via DI rather than importing the registry service directly (preserving the
dep graph: interface upstream of everything; admin downstream; sibling repos never
import admin).

## The split (0.23.0)

Adding the `graph_backend` registry kind also added
`register_graph_backend` — an **admin-only** registration path. Folding that into
the single shared `ResourceRegistryClient` over-constrained the contract: it
demanded every client (core, applications) implement a method only the registry needs,
which structurally broke `kgspin-core`'s read-only `AdminResourceRegistryClient`.

The contract is therefore decomposed into a layered hierarchy of four
`@runtime_checkable` Protocols::

    ReadOnlyResourceRegistry          get / list / resolve_pointer
        ▲
    ResourceRegistryClient            + the eight GENERAL register_* writes
        ▲                             (NO register_graph_backend)
        │   GraphBackendRegistrar     register_graph_backend  (admin-only)
        │       ▲
        └───────┴── ReadWriteResourceRegistry   = full sovereign surface

- **Pure consumers** (core's pipeline dispatch, demo-app reader services) depend
  on `ReadOnlyResourceRegistry` and never see a write method.
- **General writers** (workflows, application landers) depend on
  `ResourceRegistryClient` — read + the eight general writes. This is exactly the
  surface `kgspin-core`'s client structurally satisfies, closing the drift.
- **graph_backend registration** lives on its own `GraphBackendRegistrar`
  (admin syncs `graph_backend/*.yaml` and serves `POST /resources/graph_backend`).
- **admin's canonical client** satisfies `ReadWriteResourceRegistry`, the union
  of the two write surfaces.

`register_graph_backend` is **relocated**, not removed from the overall contract:
it moves off the over-broad general client onto the registrar its only
implementer (admin) fulfils. The name `ResourceRegistryClient` is retained for
backward compatibility; its meaning relaxes from "read + all writes incl.
graph_backend" to "read + general writes" — strictly a relaxation for every
non-admin client.

Async clients remain deferred — an `AsyncResourceRegistryClient` family may
ship in a later release when a workflow or extractor needs it.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from kgspin_interface.resources import (
    BundleCompiledMetadata,
    BundleSourceYamlMetadata,
    CorpusDocumentMetadata,
    FetcherMetadata,
    GraphBackendMetadata,
    PipelineConfigMetadata,
    PluginMetadata,
    Pointer,
    PromptTemplateMetadata,
    Resource,
    ResourceKind,
    ResourceStatus,
)
from kgspin_interface.tuning import TuningRunMetadata


@runtime_checkable
class ReadOnlyResourceRegistry(Protocol):
    """The read surface of the registry — `get` / `list` / `resolve_pointer`.

    The minimal contract a pure consumer needs. kgspin-core's pipeline dispatch
    resolves a config id → pointer through exactly this surface
    (`resolve_pointer`), and demo-app's reader services list/get resources
    without ever writing. Depend on this when you only read.

    Structural type (`@runtime_checkable Protocol`): a class satisfies it by
    having these methods, regardless of inheritance — so admin can supply the
    canonical implementation while tests inject a simpler fake.
    """

    def get(self, id: str) -> Resource | None: ...

    def list(
        self,
        kind: ResourceKind,
        *,
        domain: str | None = None,
        source: str | None = None,
        status: ResourceStatus | None = None,
        limit: int | None = None,
    ) -> list[Resource]: ...

    def resolve_pointer(self, id: str) -> Pointer | None:
        """Return the pointer for a resource, or `None` for
        metadata-only kinds (`tuning_run` has no primary pointer)."""
        ...


@runtime_checkable
class ResourceRegistryClient(ReadOnlyResourceRegistry, Protocol):
    """General registry client — the read surface plus the eight *general*
    `register_*` write paths.

    This is the surface workflows and applications program their writes against, and the
    one kgspin-core's `AdminResourceRegistryClient` structurally satisfies. Note
    `register_graph_backend` is deliberately **not** here — it is an admin-only
    operation declared on :class:`GraphBackendRegistrar` (see the module
    docstring). Depend on this when
    you register general resources; depend on :class:`ReadWriteResourceRegistry`
    when you also register graph backends.

    Implementations must: (a) validate metadata against kind on write,
    (b) compute canonical ids via `kgspin_interface.ids` helpers,
    (c) emit an `[AUDIT][OP-ACTION]` log line on every mutation.
    """

    # --- registration (write path) ---

    def register_corpus_document(
        self,
        metadata: CorpusDocumentMetadata,
        pointer: Pointer,
        actor: str,
    ) -> Resource: ...

    def register_bundle_source_yaml(
        self,
        metadata: BundleSourceYamlMetadata,
        pointer: Pointer,
        actor: str,
    ) -> Resource: ...

    def register_bundle_compiled(
        self,
        metadata: BundleCompiledMetadata,
        pointer: Pointer,
        actor: str,
        compiled_from_run_id: str | None = None,
    ) -> Resource: ...

    def register_fetcher(
        self,
        metadata: FetcherMetadata,
        actor: str,
    ) -> Resource: ...

    def register_plugin(
        self,
        metadata: PluginMetadata,
        actor: str,
    ) -> Resource: ...

    def register_tuning_run(
        self,
        metadata: TuningRunMetadata,
        actor: str,
    ) -> Resource: ...

    # --- pipeline_config + prompt_template kinds ---

    def register_pipeline_config(
        self,
        metadata: PipelineConfigMetadata,
        pointer: Pointer,
        actor: str,
    ) -> Resource: ...

    def register_prompt_template(
        self,
        metadata: PromptTemplateMetadata,
        pointer: Pointer,
        actor: str,
    ) -> Resource: ...


@runtime_checkable
class GraphBackendRegistrar(Protocol):
    """Admin-only registrar for the `graph_backend` kind.

    Split out from :class:`ResourceRegistryClient` so registering a world-graph
    store is typed as the admin-only operation it is — admin syncs
    `graph_backend/*.yaml` archetypes and serves `POST /resources/graph_backend`.
    A general read/write client does not implement this; only the full
    :class:`ReadWriteResourceRegistry` does.
    """

    def register_graph_backend(
        self,
        metadata: GraphBackendMetadata,
        actor: str,
    ) -> Resource:
        """Register a ``graph_backend`` resource (the world-graph store).

        No separate ``pointer`` argument: the adapter ``python-module``
        pointer travels inside ``metadata.adapter`` and the
        implementation uses it as the Resource envelope pointer.
        Reject-on-duplicate per ``(name, version)`` — bump the version to
        publish a changed backend record.
        """
        ...


@runtime_checkable
class ReadWriteResourceRegistry(
    ResourceRegistryClient, GraphBackendRegistrar, Protocol
):
    """The full sovereign registry surface — every read and every write,
    including `register_graph_backend`.

    admin's canonical client satisfies this. Depend on it (or on
    :class:`GraphBackendRegistrar` directly) at a call site that registers a
    graph backend. Composed by inheritance from :class:`ResourceRegistryClient`
    (read + general writes) and :class:`GraphBackendRegistrar` (graph_backend),
    so an object conforming to it also conforms to all three narrower Protocols.
    """


__all__ = [
    "ReadOnlyResourceRegistry",
    "ResourceRegistryClient",
    "GraphBackendRegistrar",
    "ReadWriteResourceRegistry",
]
