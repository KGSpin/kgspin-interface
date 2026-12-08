"""``GraphStoreResolver`` + ``build_graph_store``.

Mirrors the ``LLMAliasResolver`` test posture: an injected ``http_get``
stands in for admin's HTTP registry, so the resolver is exercised
end-to-end without a running admin. Three things are pinned:

1. **resolve() roundtrips a record** from admin's ``GET /resources/{id}``
   envelope, and caches it (one HTTP hit per id per process).
2. **No-null contract**: 404 → ``GraphBackendNotFoundError`` (names the
   id); malformed / wrong-kind / non-validating payload →
   ``GraphBackendRegistryUnreachableError``. Never a silent ``None``.
3. **build_graph_store** imports the ``python-module`` adapter pointer
   and constructs a live object that structurally satisfies
   ``GraphStore`` — and fails loud (``GraphBackendAdapterError``) on a
   bad pointer or a non-conforming adapter.
"""

from __future__ import annotations

import json
import sys
import types

import pytest

from kgspin_interface import (
    DocumentReferenceSet,
    Entity,
    GraphBackendAdapterError,
    GraphBackendMetadata,
    GraphBackendNotFoundError,
    GraphBackendRecord,
    GraphBackendRegistryUnreachableError,
    GraphQuery,
    GraphStore,
    GraphStoreResolver,
    GraphView,
    GraphWithProvenance,
    IncidenceStoreStats,
    MentionIncidence,
    NeighborhoodQuery,
    NeighborhoodView,
    RelationshipDetail,
    TextMatchQuery,
    TextMatchView,
    build_graph_store,
    graph_backend_id,
)
from kgspin_interface.graph_store import _GraphBackendNotFoundSentinel
from kgspin_interface.resources import CustomPointer

ADMIN_URL = "https://admin.local:8000"

ADAPTER_VALUE = "kgspin_fake_graph_adapter:FakeGraphStore"


def _sample_metadata() -> GraphBackendMetadata:
    return GraphBackendMetadata(
        name="surrealdb",
        version="1",
        engine="surrealdb",
        adapter=CustomPointer(scheme="python-module", value=ADAPTER_VALUE),
        namespace="world",
        database="world",
        url_env="KGSPIN_PROVENANCE_DB_URL",
        user_env="KGSPIN_PROVENANCE_DB_USER",
        password_env="KGSPIN_PROVENANCE_DB_PASSWORD",
        capabilities=("traversal", "edge-key-lookup"),
    )


def _envelope_bytes(metadata: GraphBackendMetadata) -> bytes:
    """Admin's ``GET /resources/{id}`` envelope for a graph_backend.

    The kind's ``safe_for_export_fields`` is the full set, so the GET
    returns every metadata field un-redacted — exactly what the resolver
    consumes.
    """
    rid = graph_backend_id(metadata.name, metadata.version)
    envelope = {
        "id": rid,
        "kind": "graph_backend",
        "pointer": metadata.adapter.model_dump(mode="json"),
        "metadata": metadata.model_dump(mode="json"),
        "provenance": {
            "registered_at": "2026-06-17T00:00:00Z",
            "registered_by": "operator:test",
        },
        "status": "active",
    }
    return json.dumps(envelope).encode("utf-8")


# ---------------------------------------------------------------------------
# resolve() — roundtrip + cache + no-null contract
# ---------------------------------------------------------------------------


def test_resolve_roundtrips_record_from_envelope() -> None:
    md = _sample_metadata()
    body = _envelope_bytes(md)

    def fake_get(url: str) -> bytes:
        assert url.startswith(ADMIN_URL)
        assert "graph_backend" in url
        return body

    resolver = GraphStoreResolver(admin_url=ADMIN_URL, http_get=fake_get)
    rid = graph_backend_id(md.name, md.version)
    record = resolver.resolve(rid)

    assert isinstance(record, GraphBackendRecord)
    assert record.name == "surrealdb"
    assert record.version == "1"
    assert record.engine == "surrealdb"
    assert isinstance(record.adapter, CustomPointer)
    assert record.adapter.scheme == "python-module"
    assert record.adapter.value == ADAPTER_VALUE
    assert record.namespace == "world"
    assert record.url_env == "KGSPIN_PROVENANCE_DB_URL"
    assert record.capabilities == ("traversal", "edge-key-lookup")


def test_resolve_is_cached_one_hit_per_process() -> None:
    body = _envelope_bytes(_sample_metadata())
    calls: list[str] = []

    def fake_get(url: str) -> bytes:
        calls.append(url)
        return body

    resolver = GraphStoreResolver(admin_url=ADMIN_URL, http_get=fake_get)
    rid = "graph_backend:surrealdb:1"
    first = resolver.resolve(rid)
    second = resolver.resolve(rid)
    assert first is second
    assert len(calls) == 1

    resolver.refresh()
    resolver.resolve(rid)
    assert len(calls) == 2


def test_resolve_not_found_raises_named_error() -> None:
    def fake_get(url: str) -> bytes:
        raise _GraphBackendNotFoundSentinel()

    resolver = GraphStoreResolver(admin_url=ADMIN_URL, http_get=fake_get)
    with pytest.raises(GraphBackendNotFoundError) as exc:
        resolver.resolve("graph_backend:missing:1")
    assert exc.value.backend_id == "graph_backend:missing:1"
    assert exc.value.admin_url == ADMIN_URL


def test_resolve_malformed_json_raises_unreachable() -> None:
    def fake_get(url: str) -> bytes:
        return b"{not json"

    resolver = GraphStoreResolver(admin_url=ADMIN_URL, http_get=fake_get)
    with pytest.raises(GraphBackendRegistryUnreachableError):
        resolver.resolve("graph_backend:surrealdb:1")


def test_resolve_wrong_kind_raises_unreachable() -> None:
    body = json.dumps(
        {"id": "x", "kind": "pipeline_config", "metadata": {}}
    ).encode("utf-8")

    def fake_get(url: str) -> bytes:
        return body

    resolver = GraphStoreResolver(admin_url=ADMIN_URL, http_get=fake_get)
    with pytest.raises(GraphBackendRegistryUnreachableError):
        resolver.resolve("graph_backend:surrealdb:1")


def test_resolve_never_returns_none_on_bad_metadata() -> None:
    # metadata present but missing required fields → wrapped, never None.
    body = json.dumps(
        {"id": "x", "kind": "graph_backend", "metadata": {"name": "x"}}
    ).encode("utf-8")

    resolver = GraphStoreResolver(
        admin_url=ADMIN_URL, http_get=lambda url: body
    )
    with pytest.raises(GraphBackendRegistryUnreachableError):
        resolver.resolve("graph_backend:surrealdb:1")


# ---------------------------------------------------------------------------
# build_graph_store() — import the adapter pointer, construct a GraphStore
# ---------------------------------------------------------------------------


class _FakeGraphStore:
    """A dependency-free object that structurally satisfies ``GraphStore``.

    Stands in for a real graph-store adapter. Exposes the standardized ``from_record`` entry point;
    captures the record so the test can assert the secrets boundary
    (the adapter reads env *by name* — the resolver never sees a value).
    """

    def __init__(self, record: GraphBackendRecord) -> None:
        self.record = record

    @classmethod
    def from_record(cls, record: GraphBackendRecord) -> _FakeGraphStore:
        return cls(record)

    def persist(self, graph_with_provenance: GraphWithProvenance) -> None: ...

    def get_entity(self, entity_id: str) -> Entity | None:
        return None

    def get_relationship(self, rel_id: str) -> RelationshipDetail | None:
        return None

    def get_relationship_by_edge(
        self, subject_id: str, predicate: str, object_id: str
    ) -> RelationshipDetail | None:
        return None

    def neighbors(self, node_id: str, hops: int) -> GraphView:
        return GraphView()

    def query(self, q: GraphQuery) -> GraphView:
        return GraphView()

    def neighborhood_subgraph(self, q: NeighborhoodQuery) -> NeighborhoodView:
        return NeighborhoodView()

    def match_text(self, q: TextMatchQuery) -> TextMatchView:
        return TextMatchView()

    # --- mention-incidence collection ---

    def materialize_incidences(
        self, doc_id: str, incidences: tuple[MentionIncidence, ...]
    ) -> None: ...

    def incidences_by_documents(
        self, doc_ids: frozenset[str]
    ) -> tuple[MentionIncidence, ...]:
        return ()

    def incidences_by_canonical_ids(
        self, canonical_ids: frozenset[str]
    ) -> tuple[MentionIncidence, ...]:
        return ()

    def referencing_documents(
        self, canonical_ids: frozenset[str]
    ) -> tuple[DocumentReferenceSet, ...]:
        return ()

    def kg_scopes_for_document(self, doc_id: str) -> tuple:
        return ()

    def incidence_store_stats(self) -> IncidenceStoreStats:
        return IncidenceStoreStats(n_reference_docs=0, store_revision="rev-0")


@pytest.fixture
def fake_adapter_module() -> str:
    """Install ``_FakeGraphStore`` under an importable synthetic module.

    ``build_graph_store`` calls ``importlib.import_module`` on the pointer's
    module part; seeding ``sys.modules`` makes the import hermetic (no file
    on disk / sys.path mutation).
    """
    mod_name = "kgspin_fake_graph_adapter"
    module = types.ModuleType(mod_name)
    module.FakeGraphStore = _FakeGraphStore  # type: ignore[attr-defined]
    sys.modules[mod_name] = module
    try:
        yield mod_name
    finally:
        sys.modules.pop(mod_name, None)


def test_build_graph_store_returns_conforming_store(
    fake_adapter_module: str,
) -> None:
    record = GraphBackendRecord(**_sample_metadata().model_dump())
    store = build_graph_store(record)
    assert isinstance(store, GraphStore)
    # The adapter received the record (env read happens adapter-side, by
    # name) — proving the construction-split contract.
    assert store.record.url_env == "KGSPIN_PROVENANCE_DB_URL"  # type: ignore[attr-defined]


def test_resolve_then_build_end_to_end(fake_adapter_module: str) -> None:
    body = _envelope_bytes(_sample_metadata())
    resolver = GraphStoreResolver(
        admin_url=ADMIN_URL, http_get=lambda url: body
    )
    record = resolver.resolve("graph_backend:surrealdb:1")
    store = build_graph_store(record)
    assert isinstance(store, GraphStore)


def test_build_graph_store_rejects_non_python_module_pointer() -> None:
    from kgspin_interface.resources import FilePointer

    record = GraphBackendRecord(
        name="x",
        version="1",
        engine="x",
        adapter=FilePointer(value="/tmp/whatever"),
    )
    with pytest.raises(GraphBackendAdapterError):
        build_graph_store(record)


def test_build_graph_store_rejects_unimportable_module() -> None:
    record = GraphBackendRecord(
        name="x",
        version="1",
        engine="x",
        adapter=CustomPointer(
            scheme="python-module", value="kgspin_nope_missing:Missing"
        ),
    )
    with pytest.raises(GraphBackendAdapterError):
        build_graph_store(record)


def test_build_graph_store_rejects_non_conforming_adapter() -> None:
    mod_name = "kgspin_bad_graph_adapter"
    module = types.ModuleType(mod_name)

    class NotAStore:
        @classmethod
        def from_record(cls, record: GraphBackendRecord) -> NotAStore:
            return cls()

    module.NotAStore = NotAStore  # type: ignore[attr-defined]
    sys.modules[mod_name] = module
    try:
        record = GraphBackendRecord(
            name="x",
            version="1",
            engine="x",
            adapter=CustomPointer(
                scheme="python-module", value=f"{mod_name}:NotAStore"
            ),
        )
        with pytest.raises(GraphBackendAdapterError):
            build_graph_store(record)
    finally:
        sys.modules.pop(mod_name, None)


# ---------------------------------------------------------------------------
# GraphBackendMetadata — secrets boundary (only env-var NAMES, no values)
# ---------------------------------------------------------------------------


def test_metadata_safe_for_export_is_full_set_no_secrets() -> None:
    md = _sample_metadata()
    safe = GraphBackendMetadata.safe_for_export_fields()
    # Every field is exportable — the record holds no secret values.
    assert safe == set(GraphBackendMetadata.model_fields.keys())
    # And it carries env-var NAMES, never the URL/credentials themselves.
    dumped = md.model_dump(mode="json")
    assert dumped["url_env"] == "KGSPIN_PROVENANCE_DB_URL"
    assert "password" not in {k.lower() for k in dumped} or dumped[
        "password_env"
    ].endswith("_PASSWORD")
