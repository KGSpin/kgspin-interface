"""0.20.0 — live-grow SSE event union + cache descriptors.

Pins the shared contract from
``src/kgspin_interface/grow_live.py``: the
discriminated SSE event union streamed loom → a demo application, and the
two-tier cache descriptors (RawDocKey, GraphCacheKey).

Required coverage:
1. Real pydantic validation — valid AND invalid payloads, not "import works".
2. Explicit union discrimination on ``event_type``.
3. Boundary fields (progress 0.0/1.0/out-of-range, depth/seq ge=0,
   RawDocKey's at-least-one-freshness rule).
4. extra="forbid" / frozen on every network shape.
5. GraphCacheKey inherits ProvenanceTriple sentinel discipline.
"""

from __future__ import annotations

import pytest
from pydantic import TypeAdapter, ValidationError

from kgspin_interface.grow_live import (
    FrontierToken,
    GraphCacheKey,
    GraphEdgeView,
    GraphNodeView,
    GrowLiveSSEEvent,
    NeedsFetchEvent,
    NewSourceGraphEvent,
    ProgressEvent,
    RawDocKey,
)
from kgspin_interface.provenance import (
    PROVENANCE_DIST_PREFIX,
    PROVENANCE_UNRESOLVABLE_PREFIX,
    ProvenanceTriple,
)

_TRIPLE = ProvenanceTriple(
    code_sha="a1b2c3d4e5f6",
    bundle_version="sha256:9f8e7d6c5b4a",
    pipeline_version="agentic_flash:1.2.0",
)

_ADAPTER: TypeAdapter[GrowLiveSSEEvent] = TypeAdapter(GrowLiveSSEEvent)


# --- Re-export surface ------------------------------------------------------


def test_public_api_reexports_grow_live_types() -> None:
    """Both consumers import from the package root, not the submodule."""
    import kgspin_interface as ki

    for name in (
        "FrontierToken",
        "GraphNodeView",
        "GraphEdgeView",
        "GrowLiveSSEEvent",
        "NeedsFetchEvent",
        "ProgressEvent",
        "NewSourceGraphEvent",
        "RawDocKey",
        "GraphCacheKey",
        "GrowStage",
    ):
        assert name in ki.__all__, f"{name} missing from __all__"
        assert hasattr(ki, name), f"{name} not importable from package root"


# --- FrontierToken ----------------------------------------------------------


def test_frontier_token_valid_round_trip() -> None:
    tok = FrontierToken(token="op:42", depth=2, pending=7, origin_bridge_key="acme:corp")
    rebuilt = FrontierToken.model_validate(tok.model_dump())
    assert rebuilt == tok
    assert rebuilt.token == "op:42"
    assert rebuilt.depth == 2
    assert rebuilt.pending == 7


def test_frontier_token_pending_defaults_zero() -> None:
    tok = FrontierToken(token="seed", depth=0)
    assert tok.pending == 0
    assert tok.origin_bridge_key is None


@pytest.mark.parametrize("bad_depth", [-1, -100])
def test_frontier_token_depth_is_ge_zero(bad_depth: int) -> None:
    with pytest.raises(ValidationError):
        FrontierToken(token="x", depth=bad_depth)


def test_frontier_token_is_frozen_and_extra_forbid() -> None:
    tok = FrontierToken(token="x", depth=0)
    with pytest.raises(ValidationError):
        tok.depth = 9  # type: ignore[misc]
    with pytest.raises(ValidationError):
        FrontierToken(token="x", depth=0, ghost=True)  # type: ignore[call-arg]


# --- NeedsFetchEvent --------------------------------------------------------


def test_needs_fetch_valid_with_full_payload() -> None:
    ev = NeedsFetchEvent(
        bridge_key="ticker:AAPL",
        entity_surface="Apple Inc.",
        candidate_urls=("https://sec.gov/aapl", "https://apple.com"),
        provenance=_TRIPLE,
        frontier_token=FrontierToken(token="op:7", depth=1, origin_bridge_key="ticker:AAPL"),
        seq=3,
    )
    rebuilt = NeedsFetchEvent.model_validate(ev.model_dump())
    assert rebuilt == ev
    assert rebuilt.event_type == "needs_fetch"
    assert rebuilt.provenance == _TRIPLE
    assert rebuilt.candidate_urls == ("https://sec.gov/aapl", "https://apple.com")
    assert rebuilt.frontier_token is not None
    assert rebuilt.frontier_token.token == "op:7"


def test_needs_fetch_minimal_payload_defaults() -> None:
    ev = NeedsFetchEvent(bridge_key="k", entity_surface="s")
    assert ev.candidate_urls == ()
    assert ev.provenance is None
    assert ev.frontier_token is None
    assert ev.seq is None
    assert ev.event_type == "needs_fetch"


def test_needs_fetch_missing_required_field_rejected() -> None:
    with pytest.raises(ValidationError):
        NeedsFetchEvent(entity_surface="s")  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        NeedsFetchEvent(bridge_key="k")  # type: ignore[call-arg]


def test_needs_fetch_event_type_is_locked() -> None:
    """The discriminator literal cannot be overridden to another tag."""
    with pytest.raises(ValidationError):
        NeedsFetchEvent(bridge_key="k", entity_surface="s", event_type="progress")  # type: ignore[arg-type]


def test_needs_fetch_nested_triple_sentinel_discipline_fires() -> None:
    """A poisoned provenance triple fails at event parse, not later."""
    with pytest.raises(ValidationError):
        NeedsFetchEvent(
            bridge_key="k",
            entity_surface="s",
            provenance={
                "code_sha": "unknown",
                "bundle_version": "v1",
                "pipeline_version": "p1",
            },
        )


# --- ProgressEvent ----------------------------------------------------------


@pytest.mark.parametrize("stage", ["fetch", "extract", "ingest", "stitch"])
def test_progress_accepts_every_stage(stage: str) -> None:
    ev = ProgressEvent(stage=stage, progress=0.5)  # type: ignore[arg-type]
    assert ev.stage == stage
    assert ev.event_type == "progress"


def test_progress_rejects_unknown_stage() -> None:
    with pytest.raises(ValidationError):
        ProgressEvent(stage="reconcile", progress=0.5)  # type: ignore[arg-type]


@pytest.mark.parametrize("value", [0.0, 1.0, 0.999])
def test_progress_boundary_values_accepted(value: float) -> None:
    assert ProgressEvent(stage="fetch", progress=value).progress == value


@pytest.mark.parametrize("value", [-0.0001, 1.0001, 2.0, -1.0])
def test_progress_out_of_range_rejected(value: float) -> None:
    with pytest.raises(ValidationError):
        ProgressEvent(stage="fetch", progress=value)


def test_progress_optional_fields_default_none() -> None:
    ev = ProgressEvent(stage="ingest", progress=0.25)
    assert ev.bridge_key is None
    assert ev.detail is None


# --- NewSourceGraphEvent ----------------------------------------------------


def test_new_source_graph_view_model_round_trip() -> None:
    ev = NewSourceGraphEvent(
        source_url="https://sec.gov/aapl",
        nodes=(
            GraphNodeView(id="n1", label="Apple Inc.", entity_type="ORG", bridge_key="ticker:AAPL"),
            GraphNodeView(id="n2", label="Tim Cook", entity_type="PERSON"),
        ),
        edges=(GraphEdgeView(source_id="n2", target_id="n1", predicate="ceo_of"),),
        bridge_keys=("ticker:AAPL",),
        provenance=_TRIPLE,
        seq=9,
    )
    rebuilt = NewSourceGraphEvent.model_validate(ev.model_dump())
    assert rebuilt == ev
    assert rebuilt.event_type == "new_source_graph"
    assert len(rebuilt.nodes) == 2
    assert rebuilt.nodes[0].bridge_key == "ticker:AAPL"
    assert rebuilt.edges[0].predicate == "ceo_of"


def test_new_source_graph_minimal_defaults() -> None:
    ev = NewSourceGraphEvent(source_url="https://x")
    assert ev.nodes == ()
    assert ev.edges == ()
    assert ev.bridge_keys == ()
    assert ev.provenance is None


def test_graph_node_and_edge_extra_forbid() -> None:
    with pytest.raises(ValidationError):
        GraphNodeView(id="n", label="l", ghost=1)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        GraphEdgeView(source_id="a", target_id="b", predicate="p", weight=1)  # type: ignore[call-arg]


# --- Discriminated union dispatch -------------------------------------------


def test_union_dispatches_on_event_type_tag() -> None:
    """Each tag selects exactly the matching concrete type — explicit
    discriminator dispatch, not structural matching."""
    needs = _ADAPTER.validate_python(
        {"event_type": "needs_fetch", "bridge_key": "k", "entity_surface": "s"}
    )
    assert isinstance(needs, NeedsFetchEvent)

    prog = _ADAPTER.validate_python({"event_type": "progress", "stage": "extract", "progress": 0.4})
    assert isinstance(prog, ProgressEvent)

    graph = _ADAPTER.validate_python({"event_type": "new_source_graph", "source_url": "https://x"})
    assert isinstance(graph, NewSourceGraphEvent)


def test_union_rejects_unknown_event_type() -> None:
    with pytest.raises(ValidationError):
        _ADAPTER.validate_python({"event_type": "mystery", "foo": 1})


def test_union_rejects_missing_discriminator() -> None:
    with pytest.raises(ValidationError):
        _ADAPTER.validate_python({"bridge_key": "k", "entity_surface": "s"})


def test_union_round_trips_through_serialization() -> None:
    """Serialize each branch, re-parse via the union adapter — proves the
    emitted JSON is self-describing (carries its own discriminator)."""
    for ev in (
        NeedsFetchEvent(bridge_key="k", entity_surface="s"),
        ProgressEvent(stage="stitch", progress=1.0),
        NewSourceGraphEvent(source_url="https://x"),
    ):
        reparsed = _ADAPTER.validate_python(ev.model_dump())
        assert type(reparsed) is type(ev)
        assert reparsed == ev


# --- RawDocKey (tier-1 cache descriptor) ------------------------------------


def test_raw_doc_key_with_content_hash() -> None:
    key = RawDocKey(url="https://x", content_hash="sha256:abc")
    rebuilt = RawDocKey.model_validate(key.model_dump())
    assert rebuilt == key
    assert key.as_cache_key() == "https://x|sha256:abc|"


def test_raw_doc_key_with_header_date_only() -> None:
    key = RawDocKey(url="https://x", header_date="Wed, 10 Jun 2026 12:00:00 GMT")
    assert key.content_hash is None
    assert key.as_cache_key() == "https://x||Wed, 10 Jun 2026 12:00:00 GMT"


def test_raw_doc_key_with_both_freshness_fields() -> None:
    key = RawDocKey(url="https://x", content_hash="sha256:abc", header_date="d")
    assert key.as_cache_key() == "https://x|sha256:abc|d"


def test_raw_doc_key_requires_a_freshness_discriminator() -> None:
    """URL alone is rejected — would serve stale bytes across revisions."""
    with pytest.raises(ValidationError) as exc:
        RawDocKey(url="https://x")
    assert "freshness" in str(exc.value)


def test_raw_doc_key_is_frozen_and_extra_forbid() -> None:
    key = RawDocKey(url="https://x", content_hash="h")
    with pytest.raises(ValidationError):
        key.url = "https://y"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        RawDocKey(url="https://x", content_hash="h", ghost=1)  # type: ignore[call-arg]


# --- GraphCacheKey (tier-2 cache descriptor) --------------------------------


def test_graph_cache_key_is_the_identity_triple() -> None:
    key = GraphCacheKey(
        code_sha="a1b2c3", bundle_version="v22d", pipeline_version="discovery_balanced:2.0.0"
    )
    rebuilt = GraphCacheKey.model_validate(key.model_dump())
    assert rebuilt == key
    assert key.as_cache_key() == "a1b2c3|v22d|discovery_balanced:2.0.0"


def test_graph_cache_key_from_and_to_triple() -> None:
    key = GraphCacheKey.from_triple(_TRIPLE)
    assert key.code_sha == _TRIPLE.code_sha
    assert key.bundle_version == _TRIPLE.bundle_version
    assert key.pipeline_version == _TRIPLE.pipeline_version
    assert key.as_triple() == _TRIPLE
    assert isinstance(key.as_triple(), ProvenanceTriple)


def test_graph_cache_key_inherits_sentinel_discipline() -> None:
    """A cache entry can never be keyed on a silent constant — the
    inherited validator rejects 'unknown'/empty on every field."""
    for field in ("code_sha", "bundle_version", "pipeline_version"):
        values = {"code_sha": "a", "bundle_version": "b", "pipeline_version": "c"}
        values[field] = "unknown"
        with pytest.raises(ValidationError):
            GraphCacheKey(**values)
        values[field] = "   "
        with pytest.raises(ValidationError):
            GraphCacheKey(**values)


def test_graph_cache_key_accepts_sanctioned_sentinels() -> None:
    key = GraphCacheKey(
        code_sha=f"{PROVENANCE_DIST_PREFIX}0.20.0",
        bundle_version=f"{PROVENANCE_UNRESOLVABLE_PREFIX}bundle-rev",
        pipeline_version="discovery_deep:1.0.0",
    )
    assert key.code_sha == "dist-0.20.0"


def test_graph_cache_key_is_frozen_and_extra_forbid() -> None:
    key = GraphCacheKey(code_sha="a", bundle_version="b", pipeline_version="c")
    with pytest.raises(ValidationError):
        key.code_sha = "z"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        GraphCacheKey(code_sha="a", bundle_version="b", pipeline_version="c", ghost=1)  # type: ignore[call-arg]
