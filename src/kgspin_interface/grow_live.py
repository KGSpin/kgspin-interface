"""Live-grow shared contract — SSE event union + two-tier cache descriptors.

Promotes the wire shapes that ``kgspin-loom`` (the live-grow producer)
and the downstream app (the SSE consumer / UI) both depend on into the
leaf contract repo, so there is exactly ONE definition of each shape and
the two repos cannot drift apart on it.

Two contract families live here:

1. **The SSE event union** streamed from loom to the browser during a
   live "grow" — :class:`NeedsFetchEvent`, :class:`ProgressEvent`, and
   :class:`NewSourceGraphEvent`, plus the :class:`FrontierToken` carried
   by a needs-fetch. The union is **explicitly discriminated** on
   ``event_type`` (a ``Literal``) — the stream parser switches on that
   tag, never on structural shape, so an added field can never silently
   reroute an event to the wrong branch.

2. **The two-tier cache descriptors** — :class:`RawDocKey` (tier 1: the
   fetched raw document, keyed by URL + content-hash / header-date) and
   :class:`GraphCacheKey` (tier 2: the derived graph, keyed by the fleet
   identity triple ``{code_sha, bundle_version, pipeline_version}``).
   The graph tier reuses :class:`~kgspin_interface.provenance.ProvenanceTriple`'s
   sentinel discipline so a cache entry can never be keyed on a silent
   ``"unknown"`` — a poisoned cache key is the exact failure the triple
   policy exists to prevent.

Every model is ``frozen`` + ``extra="forbid"`` — these are network
shapes; an unexpected key is a producer/consumer drift bug and must
fail loud at the boundary, not be silently dropped. This module adds NO
implementation or domain logic: it is the shape, nothing more. The
producer (loom) and consumer (a demo application) code stays out of this repo.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from kgspin_interface.provenance import ProvenanceTriple

# Per-stage progress vocabulary for a live grow. The four stages are the
# loom pipeline's externally-observable phases: pull the raw document
# (fetch), run extraction (extract), write triples into the graph
# (ingest), then reconcile the new sub-graph against the existing one
# across bridge keys (stitch). Closed set — a new stage is a contract
# change both consumers must see, so it is a Literal, not a free string.
GrowStage = Literal["fetch", "extract", "ingest", "stitch"]


# ---------------------------------------------------------------------------
# Frontier token — what a needs-fetch points back at
# ---------------------------------------------------------------------------


class FrontierToken(BaseModel):
    """A position in the live-grow expansion frontier.

    As a grow expands outward from the seed, loom tracks an unexpanded
    frontier of bridge keys that still need sources fetched. A
    ``FrontierToken`` names one such position: the client echoes it back
    to resume / prioritise expansion, and it lets the UI render
    "depth N, M items pending" without modelling the frontier itself.

    ``token`` is opaque to the consumer — only loom mints and interprets
    it. The other fields are advisory display/ordering context.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    token: str = Field(
        description=(
            "Opaque cursor minted by loom that identifies this frontier "
            "position. The consumer treats it as a black box and echoes "
            "it back verbatim to resume expansion — never parses it."
        ),
    )
    depth: int = Field(
        ge=0,
        description=(
            "BFS depth of this frontier position from the grow seed "
            "(seed = 0). Advisory: lets the UI show expansion radius."
        ),
    )
    pending: int = Field(
        default=0,
        ge=0,
        description=(
            "Number of frontier items still unexpanded at or beyond this "
            "position. Advisory progress hint; 0 means the frontier is "
            "drained from here."
        ),
    )
    origin_bridge_key: str | None = Field(
        default=None,
        description=(
            "The bridge key whose expansion produced this frontier "
            "position, when known. None for the seed frontier."
        ),
    )


# ---------------------------------------------------------------------------
# Clean view-model payload — the rendered graph delta a new source adds
# ---------------------------------------------------------------------------


class GraphNodeView(BaseModel):
    """One node in a :class:`NewSourceGraphEvent` view-model payload.

    A display-ready projection, NOT the internal graph node: it carries
    only what the UI needs to draw and the bridge key a demo application uses
    to merge this node against nodes from other sources. Domain attribute
    bags, embeddings, and raw spans stay server-side.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(description="Stable node identifier within the grow session.")
    label: str = Field(description="Human-readable display label for the node.")
    entity_type: str | None = Field(
        default=None,
        description="Coarse entity type for styling/legend, when typed.",
    )
    bridge_key: str | None = Field(
        default=None,
        description=(
            "Cross-document join key for this node, when it participates "
            "in a bridge. A demo application merges nodes sharing a bridge_key "
            "across sources; None for source-local nodes."
        ),
    )


class GraphEdgeView(BaseModel):
    """One edge in a :class:`NewSourceGraphEvent` view-model payload.

    Endpoints reference :attr:`GraphNodeView.id` values. ``predicate`` is
    a display string (the UI's edge label) and may differ from the wire
    predicate on the stored edge — this is the rendered view-model, and a
    grow may surface relations whose predicate has not been normalised
    yet.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_id: str = Field(description="``GraphNodeView.id`` of the edge source.")
    target_id: str = Field(description="``GraphNodeView.id`` of the edge target.")
    predicate: str = Field(description="Display label for the relation.")


# ---------------------------------------------------------------------------
# SSE event union — explicitly discriminated on ``event_type``
# ---------------------------------------------------------------------------


class _GrowLiveSSEEvent(BaseModel):
    """Shared base for the live-grow SSE event union.

    Frozen + ``extra="forbid"`` is inherited by every branch: an SSE
    event with an unexpected key is producer/consumer drift and must
    fail at parse time. Carries no fields of its own except the optional
    monotonic sequence used purely for ordering — the discriminator and
    payload live on each concrete subclass.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    seq: int | None = Field(
        default=None,
        ge=0,
        description=(
            "Monotonic per-stream sequence number for ordering / "
            "gap-detection, when the producer numbers its events. "
            "Advisory; None when unsequenced."
        ),
    )


class NeedsFetchEvent(_GrowLiveSSEEvent):
    """Loom asks the client to fetch a source for an unexpanded entity.

    Emitted when the grow reaches a bridge key whose backing document is
    not yet in cache: the client (demo-app) is expected to fetch one of
    the candidate URLs and feed it back in. Carries the bridge key and
    the entity surface that triggered the fetch, the provenance context
    the resulting graph will be stamped against, and the frontier token
    to echo back on resume.
    """

    event_type: Literal["needs_fetch"] = "needs_fetch"

    bridge_key: str = Field(
        description=(
            "The cross-document join key whose expansion needs a source. "
            "This is the entity-bridge identity the fetched document is "
            "expected to ground."
        ),
    )
    entity_surface: str = Field(
        description=(
            "The surface form of the entity at this bridge key as it "
            "appears in the graph (what the user sees needing a source)."
        ),
    )
    candidate_urls: tuple[str, ...] = Field(
        default=(),
        description=(
            "URLs loom suggests fetching to satisfy this needs-fetch, "
            "best-first. May be empty when the client supplies its own "
            "source for the surface."
        ),
    )
    provenance: ProvenanceTriple | None = Field(
        default=None,
        description=(
            "The fleet identity triple the graph derived from the fetched "
            "source will be stamped/keyed against (see GraphCacheKey). "
            "None when the grow has not pinned its triple yet."
        ),
    )
    frontier_token: FrontierToken | None = Field(
        default=None,
        description=(
            "The frontier position this needs-fetch was drawn from; echo "
            "it back to resume expansion. None for an unsolicited fetch."
        ),
    )


class ProgressEvent(_GrowLiveSSEEvent):
    """Per-stage progress for the live grow.

    A heartbeat the UI renders as a progress bar / stage indicator.
    ``stage`` is the closed :data:`GrowStage` set; ``progress`` is a
    0.0–1.0 fraction within that stage.
    """

    event_type: Literal["progress"] = "progress"

    stage: GrowStage = Field(description="Which pipeline stage this update is for.")
    progress: float = Field(
        ge=0.0,
        le=1.0,
        description="Completion fraction within ``stage`` (0.0–1.0 inclusive).",
    )
    bridge_key: str | None = Field(
        default=None,
        description="The bridge key this stage is working on, when stage-scoped.",
    )
    detail: str | None = Field(
        default=None,
        description="Optional human-readable status line for the UI.",
    )


class NewSourceGraphEvent(_GrowLiveSSEEvent):
    """A new source's contribution to the graph, as a clean view-model.

    Emitted after a fetched source is extracted and stitched in: carries
    the display-ready node/edge delta the UI draws, the bridge keys this
    source touched (so the client can merge against existing nodes), and
    the provenance triple the derived graph is stamped against. Contains
    only view-model shapes — no internal graph objects cross this wire.
    """

    event_type: Literal["new_source_graph"] = "new_source_graph"

    source_url: str = Field(description="The fetched source this delta was derived from.")
    nodes: tuple[GraphNodeView, ...] = Field(
        default=(),
        description="Display-ready nodes this source contributed.",
    )
    edges: tuple[GraphEdgeView, ...] = Field(
        default=(),
        description="Display-ready edges this source contributed.",
    )
    bridge_keys: tuple[str, ...] = Field(
        default=(),
        description=(
            "Bridge keys this source touched, so the consumer can merge "
            "its nodes against nodes from already-seen sources."
        ),
    )
    provenance: ProvenanceTriple | None = Field(
        default=None,
        description=(
            "The fleet identity triple this derived sub-graph is stamped "
            "against — the tier-2 GraphCacheKey it caches under."
        ),
    )


GrowLiveSSEEvent = Annotated[
    NeedsFetchEvent | ProgressEvent | NewSourceGraphEvent,
    Field(discriminator="event_type"),
]
"""Discriminated union over every live-grow SSE event.

``TypeAdapter(GrowLiveSSEEvent).validate_python(raw)`` switches on
``event_type`` to select the branch — explicit tag dispatch, never
structural matching.
Use this adapter to parse an inbound SSE ``data:`` payload into the
correct concrete event type.
"""


# ---------------------------------------------------------------------------
# Two-tier cache descriptors
# ---------------------------------------------------------------------------


class RawDocKey(BaseModel):
    """Tier-1 cache key: a fetched raw document.

    Keyed by the fetch URL plus at least one freshness discriminator —
    a strong ``content_hash`` (sha256 of the fetched body) and/or the
    origin's ``header_date`` (the ``Last-Modified`` / ``Date`` response
    header). The URL alone is NOT a sufficient key: the same URL serves
    different bytes over time, and caching on URL-only would serve a
    stale document into a grow. Hence the validator below requires at
    least one freshness field.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    url: str = Field(description="The fetch URL the raw document was retrieved from.")
    content_hash: str | None = Field(
        default=None,
        description=(
            "sha256 (or otherwise prefixed) hash of the fetched response "
            "body. The strong freshness discriminator. None when only the "
            "header date is available."
        ),
    )
    header_date: str | None = Field(
        default=None,
        description=(
            "The origin's ``Last-Modified`` / ``Date`` response header, "
            "verbatim. The weak freshness discriminator used when no body "
            "hash is available. None when only the content hash is known."
        ),
    )

    @model_validator(mode="after")
    def _require_a_freshness_discriminator(self) -> RawDocKey:
        """URL alone never keys a raw-doc cache entry — at least one of
        ``content_hash`` / ``header_date`` must be present, else the same
        URL would collide across revisions and serve stale bytes."""
        if not (self.content_hash or self.header_date):
            raise ValueError(
                "RawDocKey requires at least one freshness discriminator: "
                "set content_hash (preferred) and/or header_date. URL "
                "alone is not a valid cache key — it would serve a stale "
                "document across revisions."
            )
        return self

    def as_cache_key(self) -> str:
        """Canonical tier-1 cache string: ``url|content_hash|header_date``.

        Missing freshness fields render as empty segments; the validator
        guarantees at least one is non-empty, so the key is never
        ``url||``.
        """
        return f"{self.url}|{self.content_hash or ''}|{self.header_date or ''}"


class GraphCacheKey(ProvenanceTriple):
    """Tier-2 cache key: a derived graph, keyed by the fleet identity triple.

    Subclasses :class:`~kgspin_interface.provenance.ProvenanceTriple` so
    the graph cache is keyed on exactly the same ``{code_sha,
    bundle_version, pipeline_version}`` an artifact is stamped with — a
    cache hit means the requesting context and the cached graph share an
    identity triple, which is precisely the fleet "gate on matching
    triples, never on dates" policy. Inheriting the triple also inherits
    its sentinel discipline: a cache entry can never be keyed on a silent
    ``"unknown"`` / empty value (those raise at construction), so a
    poisoned, always-colliding cache key is impossible by construction.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    @classmethod
    def from_triple(cls, triple: ProvenanceTriple) -> GraphCacheKey:
        """Build a tier-2 cache key from an artifact's provenance triple."""
        return cls(
            code_sha=triple.code_sha,
            bundle_version=triple.bundle_version,
            pipeline_version=triple.pipeline_version,
        )

    def as_triple(self) -> ProvenanceTriple:
        """Project back to a plain :class:`ProvenanceTriple` for stamping."""
        return ProvenanceTriple(
            code_sha=self.code_sha,
            bundle_version=self.bundle_version,
            pipeline_version=self.pipeline_version,
        )

    def as_cache_key(self) -> str:
        """Canonical tier-2 cache string: ``code_sha|bundle_version|pipeline_version``."""
        return f"{self.code_sha}|{self.bundle_version}|{self.pipeline_version}"


__all__ = [
    # stage vocabulary
    "GrowStage",
    # frontier
    "FrontierToken",
    # view-model payload shapes
    "GraphNodeView",
    "GraphEdgeView",
    # SSE event union (discriminated on event_type)
    "GrowLiveSSEEvent",
    "NeedsFetchEvent",
    "ProgressEvent",
    "NewSourceGraphEvent",
    # two-tier cache descriptors
    "RawDocKey",
    "GraphCacheKey",
]
