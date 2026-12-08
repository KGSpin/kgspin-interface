"""Resource-registry Protocol(s) — structural split unit tests.

Originally a single ``ResourceRegistryClient``; updated in 0.22.0 for the
four-Protocol split:

    ReadOnlyResourceRegistry  ⊂  ResourceRegistryClient  ⊂  ReadWriteResourceRegistry
                                                          ⊃  GraphBackendRegistrar

These tests pin which stub satisfies which layer. The dedicated
self-validating contract test lives in
``test_registry_protocol_contract.py``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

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
    FetcherMetadata,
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


def _stub_resource() -> Resource:
    return Resource(
        id="stub:0",
        kind=ResourceKind.TUNING_RUN,
        pointer=None,
        metadata={},
        provenance=Provenance(
            registered_at=datetime(2026, 4, 16, tzinfo=UTC),
            registered_by="test",
        ),
        status=ResourceStatus.DRAFT,
    )


# ---------------------------------------------------------------------------
# Read-only mixin shared by the read-bearing stubs.
# ---------------------------------------------------------------------------


class _ReadMixin:
    def get(self, id: str) -> Resource | None:
        return None

    def list(
        self,
        kind: ResourceKind,
        *,
        domain: str | None = None,
        source: str | None = None,
        status: ResourceStatus | None = None,
        limit: int | None = None,
    ) -> list[Resource]:
        return []

    def resolve_pointer(self, id: str) -> Pointer | None:
        return None


class _GeneralWritesMixin:
    """The eight general ``register_*`` writes — NOT ``register_graph_backend``."""

    def register_corpus_document(
        self, metadata: CorpusDocumentMetadata, pointer: Pointer, actor: str
    ) -> Resource:
        return _stub_resource()

    def register_bundle_source_yaml(
        self, metadata: BundleSourceYamlMetadata, pointer: Pointer, actor: str
    ) -> Resource:
        return _stub_resource()

    def register_bundle_compiled(
        self,
        metadata: BundleCompiledMetadata,
        pointer: Pointer,
        actor: str,
        compiled_from_run_id: str | None = None,
    ) -> Resource:
        return _stub_resource()

    def register_fetcher(self, metadata: FetcherMetadata, actor: str) -> Resource:
        return _stub_resource()

    def register_plugin(self, metadata: PluginMetadata, actor: str) -> Resource:
        return _stub_resource()

    def register_tuning_run(
        self, metadata: TuningRunMetadata, actor: str
    ) -> Resource:
        return _stub_resource()

    def register_pipeline_config(
        self, metadata: PipelineConfigMetadata, pointer: Pointer, actor: str
    ) -> Resource:
        return _stub_resource()

    def register_prompt_template(
        self, metadata: PromptTemplateMetadata, pointer: Pointer, actor: str
    ) -> Resource:
        return _stub_resource()


class _ReadOnlyStub(_ReadMixin):
    """Pure consumer — read surface only."""


class _CoreLikeStub(_ReadMixin, _GeneralWritesMixin):
    """Mirrors kgspin-core's ``AdminResourceRegistryClient`` surface:
    read + the eight general writes, but NO ``register_graph_backend``."""


class _GraphBackendOnlyStub:
    def register_graph_backend(
        self, metadata: GraphBackendMetadata, actor: str
    ) -> Resource:
        return _stub_resource()


class _CompleteStub(_ReadMixin, _GeneralWritesMixin, _GraphBackendOnlyStub):
    """The full sovereign surface — read + all writes incl. graph_backend.
    Mirrors the registry service's canonical client."""


class _IncompleteStub:
    """Missing ``resolve_pointer`` — MUST NOT satisfy even the read-only
    base. Demonstrates the structural check has teeth."""

    def register_corpus_document(self, *args: Any, **kwargs: Any) -> Any: ...
    def get(self, *args: Any, **kwargs: Any) -> Any: ...
    def list(self, *args: Any, **kwargs: Any) -> Any: ...
    # no resolve_pointer


# ---------------------------------------------------------------------------
# ReadOnlyResourceRegistry — the base every read-bearing client satisfies.
# ---------------------------------------------------------------------------


def test_read_only_stub_satisfies_read_only() -> None:
    assert isinstance(_ReadOnlyStub(), ReadOnlyResourceRegistry)


def test_read_only_stub_is_not_a_general_client() -> None:
    # No write methods ⇒ not a ResourceRegistryClient.
    assert not isinstance(_ReadOnlyStub(), ResourceRegistryClient)
    assert not isinstance(_ReadOnlyStub(), ReadWriteResourceRegistry)


def test_incomplete_stub_fails_read_only_base() -> None:
    # Lacks resolve_pointer ⇒ fails the narrowest protocol, hence all of them.
    assert not isinstance(_IncompleteStub(), ReadOnlyResourceRegistry)
    assert not isinstance(_IncompleteStub(), ResourceRegistryClient)


# ---------------------------------------------------------------------------
# ResourceRegistryClient — read + general writes, NO register_graph_backend.
# This is the layer that closes the kgspin-core drift.
# ---------------------------------------------------------------------------


def test_core_like_stub_satisfies_general_client() -> None:
    stub = _CoreLikeStub()
    assert isinstance(stub, ReadOnlyResourceRegistry)
    assert isinstance(stub, ResourceRegistryClient)


def test_core_like_stub_is_not_graph_backend_registrar() -> None:
    # The whole point of the split: a client without register_graph_backend
    # is still a valid ResourceRegistryClient but is
    # NOT a GraphBackendRegistrar / ReadWriteResourceRegistry.
    stub = _CoreLikeStub()
    assert not isinstance(stub, GraphBackendRegistrar)
    assert not isinstance(stub, ReadWriteResourceRegistry)


# ---------------------------------------------------------------------------
# GraphBackendRegistrar + ReadWriteResourceRegistry — the admin surface.
# ---------------------------------------------------------------------------


def test_graph_backend_only_stub_satisfies_registrar() -> None:
    stub = _GraphBackendOnlyStub()
    assert isinstance(stub, GraphBackendRegistrar)
    # ...but a bare registrar is not a general client (no reads/general writes).
    assert not isinstance(stub, ResourceRegistryClient)
    assert not isinstance(stub, ReadOnlyResourceRegistry)


def test_complete_stub_satisfies_every_layer() -> None:
    stub = _CompleteStub()
    assert isinstance(stub, ReadOnlyResourceRegistry)
    assert isinstance(stub, ResourceRegistryClient)
    assert isinstance(stub, GraphBackendRegistrar)
    assert isinstance(stub, ReadWriteResourceRegistry)


def test_read_write_is_union_of_both_write_surfaces() -> None:
    # ReadWriteResourceRegistry requires BOTH general writes AND graph_backend.
    assert not isinstance(_CoreLikeStub(), ReadWriteResourceRegistry)
    assert not isinstance(_GraphBackendOnlyStub(), ReadWriteResourceRegistry)
    assert isinstance(_CompleteStub(), ReadWriteResourceRegistry)
