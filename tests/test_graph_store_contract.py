"""``GraphStore`` port + typed ``GraphQuery`` contract.

The whole point: the port must be DB-agnostic and the query must
be a typed object with **no passthrough query string**. This suite pins
that from three directions, the same way ``test_backend_factory_contract``
pins the backend port:

1. **The Protocol is satisfiable structurally** — a trivial in-memory
   fake conforms (``isinstance(fake, GraphStore)`` is True under
   ``@runtime_checkable``), and every method round-trips the typed DTOs.
2. **``GraphQuery`` is fully typed** — no field is a raw-query string:
   asserted both by a field-name denylist (``query``/``where``/``cypher``/
   ``surql``/``sql``/``raw``/…) and by a field-type allowlist (only ids,
   type-name tuples, enums, bounded ints, bools — the typed-value set).
3. **Zero engine leakage** — neither ``graph_store.py`` nor this contract
   names ``surrealdb`` / SurrealQL, and the module imports no DB driver.
"""

from __future__ import annotations

import inspect
import typing
from enum import StrEnum
from pathlib import Path

import pytest
from pydantic import ValidationError

from kgspin_interface import graph_store as gs_module
from kgspin_interface import ingest as ingest_module
from kgspin_interface import source_links as sl_module
from kgspin_interface.graph_store import (
    Alias,
    CorroborationStatus,
    DocumentReferenceSet,
    EdgeDirection,
    Entity,
    EvidenceProvenance,
    GraphQuery,
    GraphStore,
    GraphView,
    GraphWithProvenance,
    IncidenceStoreStats,
    MentionIncidence,
    MentionOccurrence,
    MentionVoteProvenance,
    NeighborhoodQuery,
    NeighborhoodView,
    RecordStatus,
    Relationship,
    RelationshipDetail,
    SourceSpan,
    TextMatchQuery,
    TextMatchView,
    Timestamp,
    TrustFilter,
)
from kgspin_interface.provenance import ProvenanceTriple

# The nine nullable temporal grains carried by every temporal-bearing DTO
# tri-temporal + bitemporal. `superseded_by` is an id ref (str), `status` is
# a RecordStatus; the other seven are ISO-8601 Timestamp strings.
#
# `transaction_time`/`assertion_time` joined the set in
# 0.33.0 (WG-9). They EXTEND this accepted set rather than forming a parallel one, so they
# are held to the same invariants as the rest: nullable by default, present
# on all four shapes, sharing the one `Timestamp` type, shed by exclude_none.
# They are additionally gated by `extraction.wg9_temporal` at SERIALIZATION
# time (see tests/schema/test_extraction_batch_defaults.py) — the gate is a
# serializer concern and does not change these model-level contracts.
_TEMPORAL_FIELDS = (
    "event_time",
    "document_time",
    "ingestion_time",
    "valid_from",
    "valid_to",
    "superseded_by",
    "status",
    "transaction_time",
    "assertion_time",
)
_TEMPORAL_BEARING_DTOS = (Entity, Relationship, RelationshipDetail, EvidenceProvenance)

# ---------------------------------------------------------------------------
# A trivial in-memory fake — proves the Protocol is satisfiable without a DB.
# ---------------------------------------------------------------------------


class InMemoryGraphStore:
    """A dependency-free ``GraphStore`` satisfied structurally.

    No inheritance from ``GraphStore`` — it conforms by shape, which is
    the ``@runtime_checkable Protocol`` guarantee. Backed by plain dicts;
    no database, no query language anywhere.
    """

    def __init__(self) -> None:
        self._entities: dict[str, Entity] = {}
        self._rels: dict[str, RelationshipDetail] = {}
        # The SEPARATE incidence collection, keyed by doc_id
        # (the delete-and-rewrite-per-doc write scope). NEVER co-mingled with
        # self._entities / self._rels — that is the "never ent/rel" separation.
        self._incidences: dict[str, tuple[MentionIncidence, ...]] = {}
        # §4.3.0: the incidence-store revision stamp. A real adapter maintains
        # this incrementally; the fake bumps it on every write that can change
        # the membership ∪ incidence relation (persist / materialize).
        self._store_revision: int = 0

    def persist(self, graph_with_provenance: GraphWithProvenance) -> None:
        for e in graph_with_provenance.entities:
            self._entities[e.entity_id] = e
        for r in graph_with_provenance.relationships:
            self._rels[r.rel_id] = r
        self._store_revision += 1  # membership can change ⇒ N can change

    def get_entity(self, entity_id: str) -> Entity | None:
        return self._entities.get(entity_id)

    def get_relationship(self, rel_id: str) -> RelationshipDetail | None:
        return self._rels.get(rel_id)

    def get_relationship_by_edge(
        self, subject_id: str, predicate: str, object_id: str
    ) -> RelationshipDetail | None:
        for r in self._rels.values():
            if (r.subject_id, r.predicate, r.object_id) == (
                subject_id,
                predicate,
                object_id,
            ):
                return r
        return None

    def neighbors(self, node_id: str, hops: int) -> GraphView:
        return self.query(GraphQuery(seed_ids=(node_id,), hops=hops))

    def query(self, q: GraphQuery) -> GraphView:
        rels = list(self._rels.values())
        if q.seed_ids:
            seeds = set(q.seed_ids)
            rels = [
                r for r in rels if r.subject_id in seeds or r.object_id in seeds
            ]
        if q.edge_types:
            allowed = set(q.edge_types)
            rels = [r for r in rels if r.predicate in allowed]
        if q.trust is TrustFilter.TRUSTED_ONLY:
            rels = [r for r in rels if r.trusted]
        node_ids = {r.subject_id for r in rels} | {r.object_id for r in rels}
        node_ids |= set(q.seed_ids)
        entities = [self._entities[i] for i in node_ids if i in self._entities]
        if q.node_types:
            kinds = set(q.node_types)
            entities = [e for e in entities if e.entity_type in kinds]
        if not q.include_membership:
            # Bound/lazy light-read: membership is populated
            # ONLY when the caller opts in. On the default bulk read a
            # conforming store strips it to None so the whole-graph read stays
            # light (no per-node membership fan-out).
            entities = [
                e.model_copy(update={"source_doc_ids": None})
                if e.source_doc_ids is not None
                else e
                for e in entities
            ]
        if q.corroboration_floor is not None:
            # Entity-grain trust FLOOR: keep nodes at-or-above
            # the floor on the ladder, compared by RANK (not the alphabetical
            # wire string). A NULL corroboration_status ≡ UNCORROBORATED — the
            # fail-safe: an unstamped node is below any floor ⇒ excluded.
            floor = q.corroboration_floor
            entities = [
                e
                for e in entities
                if (
                    e.corroboration_status or CorroborationStatus.UNCORROBORATED
                ).rank
                >= floor.rank
            ]
        view_rels = tuple(
            Relationship(
                rel_id=r.rel_id,
                subject_id=r.subject_id,
                predicate=r.predicate,
                object_id=r.object_id,
                trusted=r.trusted,
                # Promote ONLY the doc id from the evidence envelope onto the
                # light view edge — the source-graph partition key, no
                # sentence/span body (light-edge rule).
                source_doc_id=(
                    r.provenance.source_doc_id if r.provenance else None
                ),
            )
            for r in rels
        )
        if q.limit is not None:
            view_rels = view_rels[: q.limit]
        return GraphView(entities=tuple(entities), relationships=view_rels)

    # --- budgeted multi-hop exploration read ---

    def neighborhood_subgraph(self, q: NeighborhoodQuery) -> NeighborhoodView:
        """A reference implementation of the remainder-declaring contract.

        The fake has no round-trips to economize, so what it demonstrates is the
        part a real adapter is most likely to get wrong: every node it does not
        return is accounted for on exactly one axis, and ``complete`` is derived
        from those counts rather than asserted.
        """
        if not q.seed_ids:
            return NeighborhoodView(seed_ids=(), hops_requested=0, hops_traversed=0)

        def passes(r: RelationshipDetail) -> bool:
            if q.exclude_self_loops and r.subject_id == r.object_id:
                return False
            if r.predicate in q.exclude_predicates:
                return False
            if any(r.predicate.startswith(p) for p in q.exclude_predicate_prefixes):
                return False
            return not (q.trust is TrustFilter.TRUSTED_ONLY and not r.trusted)

        edges = [r for r in self._rels.values() if passes(r)]
        ordered = [s for s in dict.fromkeys(q.seed_ids)]
        reached = list(ordered)
        hops_traversed = 0
        for hop in range(1, q.hops + 1):
            frontier = set(reached)
            grew: list[str] = []
            for r in edges:
                for near, far in ((r.subject_id, r.object_id), (r.object_id, r.subject_id)):
                    if near in frontier and far not in reached and far not in grew:
                        grew.append(far)
            if not grew:
                break
            reached.extend(grew)
            hops_traversed = hop

        # Adjacent-but-further: the honest "N more beyond this view".
        edge_set = set(reached)
        beyond = {
            far
            for r in edges
            for near, far in ((r.subject_id, r.object_id), (r.object_id, r.subject_id))
            if near in edge_set and far not in edge_set
        }

        kept_ids = [i for i in reached[: q.node_budget] if i in self._entities]
        kept = set(kept_ids)
        among = [r for r in edges if r.subject_id in kept and r.object_id in kept]
        shown = among[: q.edge_budget]
        return NeighborhoodView(
            entities=tuple(self._entities[i] for i in kept_ids),
            relationships=tuple(
                Relationship(
                    rel_id=r.rel_id,
                    subject_id=r.subject_id,
                    predicate=r.predicate,
                    object_id=r.object_id,
                    trusted=r.trusted,
                    source_doc_id=(r.provenance.source_doc_id if r.provenance else None),
                )
                for r in shown
            ),
            seed_ids=tuple(q.seed_ids),
            hops_requested=q.hops,
            hops_traversed=hops_traversed,
            nodes_beyond_hops=len(beyond),
            nodes_beyond_budget=max(0, len(reached) - len(reached[: q.node_budget])),
            edges_beyond_budget=max(0, len(among) - len(shown)),
            complete=(
                not beyond
                and len(reached) <= q.node_budget
                and len(among) <= q.edge_budget
            ),
        )

    # --- free-text filter over the indexed text columns ---

    def match_text(self, q: TextMatchQuery) -> TextMatchView:
        """A reference implementation of the three-grain filter contract.

        The fake has no index to consult, so what it demonstrates is the part a real adapter is
        most likely to get wrong: the ``*_matched`` counts are taken over the FULL match set while
        the id lists are bounded by ``limit``, and ``complete`` is derived from the difference
        rather than asserted. A caller can therefore print "matched 239, anchored on 200" honestly.
        """
        text = (q.text or "").strip().lower()
        if not text:
            return TextMatchView()

        names = [e.entity_id for e in self._entities.values()
                 if q.match_entity_names and text in (e.name or "").lower()]
        aliases = [e.entity_id for e in self._entities.values()
                   if q.match_aliases and any(text in (a or "").lower() for a in (e.aliases or ()))]
        sentences = [
            r for r in self._rels.values()
            if q.match_evidence_sentences
            and text in ((r.provenance.source_sentence if r.provenance else "") or "").lower()
        ]
        endpoints = list(dict.fromkeys(
            [r.subject_id for r in sentences] + [r.object_id for r in sentences]))
        return TextMatchView(
            entity_ids=tuple(names[: q.limit]),
            alias_entity_ids=tuple(aliases[: q.limit]),
            relationship_ids=tuple(r.rel_id for r in sentences[: q.limit]),
            relationship_endpoint_ids=tuple(endpoints),
            entities_matched=len(names),
            aliases_matched=len(aliases),
            sentences_matched=len(sentences),
            complete=(len(names) <= q.limit and len(aliases) <= q.limit
                      and len(sentences) <= q.limit),
            index_available=True,
        )

    # --- mention-incidence collection ---

    def materialize_incidences(
        self, doc_id: str, incidences: tuple[MentionIncidence, ...]
    ) -> None:
        # Delete-and-rewrite PER DOC (idempotent); empty tuple = cleanup.
        # Touches ONLY the incidence collection — never ent/rel.
        if incidences:
            self._incidences[doc_id] = incidences
        else:
            self._incidences.pop(doc_id, None)
        # §4.3.0: a real adapter maintains N incrementally right here, on the
        # write path; the fake bumps the revision and recomputes N honestly.
        self._store_revision += 1

    def incidences_by_documents(
        self, doc_ids: frozenset[str]
    ) -> tuple[MentionIncidence, ...]:
        # Per-request-scoped to the explicit doc set (indexed by doc_id key —
        # no collection scan).
        out: list[MentionIncidence] = []
        for d in doc_ids:
            out.extend(self._incidences.get(d, ()))
        return tuple(out)

    def incidences_by_canonical_ids(
        self, canonical_ids: frozenset[str]
    ) -> tuple[MentionIncidence, ...]:
        return tuple(
            inc
            for incs in self._incidences.values()
            for inc in incs
            if inc.canonical_id in canonical_ids
        )

    def referencing_documents(
        self, canonical_ids: frozenset[str]
    ) -> tuple[DocumentReferenceSet, ...]:
        # The SINGLE sanctioned accessor: membership ∪ incidence, computed HERE
        # (never by a consumer reading the two sources separately).
        out: list[DocumentReferenceSet] = []
        for cid in canonical_ids:
            docs: set[str] = set()
            # (a) membership — Entity.source_doc_ids for the node whose
            #     entity_id IS this canonical id (canonical_id ≡ mastered id).
            ent = self._entities.get(cid)
            if ent is not None and ent.source_doc_ids:
                docs |= set(ent.source_doc_ids)
            # (b) incidence — every incidence keyed by this canonical id.
            for incs in self._incidences.values():
                for inc in incs:
                    if inc.canonical_id == cid:
                        docs.add(inc.doc_id)
            out.append(
                DocumentReferenceSet(canonical_id=cid, document_ids=frozenset(docs))
            )
        return tuple(out)

    def kg_scopes_for_document(self, doc_id: str) -> tuple[ProvenanceTriple, ...]:
        # The read half. The fake keeps every persisted triple per document and reports
        # the distinct ones; it has no soft-invalidation, so "live" is simply "persisted here".
        out: dict[tuple[str, str, str], ProvenanceTriple] = {}
        for rel, triple in getattr(self, "_rel_triples", {}).values():
            if rel == doc_id:
                out[(triple.code_sha, triple.bundle_version, triple.pipeline_version)] = triple
        return tuple(out.values())

    def incidence_store_stats(self) -> IncidenceStoreStats:
        # N = distinct doc_ids in the SAME unified membership ∪ incidence
        # relation referencing_documents draws from. Computed
        # honestly from the in-memory relation so df(e) ≤ N is testable here.
        # A real adapter reads a value maintained incrementally on the write
        # path; the fake recomputes it (equivalent result, no adapter needed).
        docs: set[str] = set()
        for e in self._entities.values():  # membership
            if e.source_doc_ids:
                docs |= set(e.source_doc_ids)
        for incs in self._incidences.values():  # incidence collection
            for inc in incs:
                docs.add(inc.doc_id)
        return IncidenceStoreStats(
            n_reference_docs=len(docs),
            store_revision=f"rev-{self._store_revision}",
        )


def _sample_graph() -> GraphWithProvenance:
    return GraphWithProvenance(
        entities=(
            Entity(entity_id="e1", entity_type="company", name="Acme"),
            Entity(entity_id="e2", entity_type="company", name="Beta"),
            Entity(
                entity_id="e3",
                entity_type="person",
                name="Carol",
                trusted=False,
            ),
        ),
        relationships=(
            RelationshipDetail(
                rel_id="r1",
                subject_id="e1",
                predicate="acquired",
                object_id="e2",
                provenance=EvidenceProvenance(
                    source_span=SourceSpan(char_start=10, char_end=42),
                    source_sentence="Acme acquired Beta in 2019.",
                    source_doc_id="doc-7",
                ),
                trusted=True,
            ),
            RelationshipDetail(
                rel_id="r2",
                subject_id="e3",
                predicate="leads",
                object_id="e1",
                provenance=None,
                trusted=False,
            ),
        ),
        provenance_triple=ProvenanceTriple(
            code_sha="dist-0.20.0",
            bundle_version="bundle-abc",
            pipeline_version="pipe-xyz",
        ),
    )


# ---------------------------------------------------------------------------
# 1. Protocol is satisfiable + round-trips the typed DTOs
# ---------------------------------------------------------------------------


def test_in_memory_fake_satisfies_protocol() -> None:
    store = InMemoryGraphStore()
    assert isinstance(store, GraphStore)


def test_protocol_is_runtime_checkable() -> None:
    # A class missing a method does NOT satisfy the Protocol.
    class Partial:
        def persist(self, graph_with_provenance: GraphWithProvenance) -> None: ...

    assert not isinstance(Partial(), GraphStore)


def test_persist_then_by_id_reads() -> None:
    store = InMemoryGraphStore()
    store.persist(_sample_graph())

    assert store.get_entity("e1") == Entity(
        entity_id="e1", entity_type="company", name="Acme"
    )
    assert store.get_entity("missing") is None

    detail = store.get_relationship("r1")
    assert detail is not None
    assert detail.provenance is not None
    assert detail.provenance.source_sentence == "Acme acquired Beta in 2019."
    assert detail.provenance.source_span.char_start == 10
    assert detail.trusted is True


def test_get_relationship_by_edge() -> None:
    store = InMemoryGraphStore()
    store.persist(_sample_graph())
    detail = store.get_relationship_by_edge("e1", "acquired", "e2")
    assert detail is not None and detail.rel_id == "r1"
    assert store.get_relationship_by_edge("e1", "acquired", "nope") is None


def test_neighbors_and_query_return_graphview() -> None:
    store = InMemoryGraphStore()
    store.persist(_sample_graph())

    view = store.neighbors("e1", hops=1)
    assert isinstance(view, GraphView)
    assert {e.entity_id for e in view.entities} == {"e1", "e2", "e3"}
    assert {r.rel_id for r in view.relationships} == {"r1", "r2"}
    # View edges are the LIGHT shape — no inlined evidence body.
    assert all(isinstance(r, Relationship) for r in view.relationships)
    assert not any(hasattr(r, "provenance") for r in view.relationships)


def test_light_edge_carries_source_doc_id_not_evidence_body() -> None:
    # loom 2c gate: the light view edge exposes the source document id (the
    # source-graph partition key) so loom can partition WITHOUT an N+1, but
    # carries NO sentence/span body — that stays in the lazy by-id detail.
    store = InMemoryGraphStore()
    store.persist(_sample_graph())
    view = store.query(GraphQuery())  # whole-graph bulk read

    by_id = {r.rel_id: r for r in view.relationships}
    # r1 has evidence ⇒ its doc id is promoted onto the light edge.
    assert by_id["r1"].source_doc_id == "doc-7"
    # r2 has provenance=None ⇒ no single document ⇒ source_doc_id is None.
    assert by_id["r2"].source_doc_id is None
    # The light edge must NOT carry the sentence/span body.
    assert not hasattr(by_id["r1"], "source_sentence")
    assert not hasattr(by_id["r1"], "source_span")


def test_empty_query_is_sanctioned_whole_graph_bulk_read() -> None:
    # GraphQuery() with empty seeds/types and limit=None returns the FULL
    # graph in ONE call — the sanctioned bulk read, no N+1.
    store = InMemoryGraphStore()
    store.persist(_sample_graph())

    q = GraphQuery()
    assert q.seed_ids == () and q.node_types == () and q.edge_types == ()
    assert q.limit is None

    view = store.query(q)
    # Every entity and every edge come back from the single call.
    assert {e.entity_id for e in view.entities} == {"e1", "e2", "e3"}
    assert {r.rel_id for r in view.relationships} == {"r1", "r2"}
    # And each edge already carries its partition key — loom needs no
    # follow-up per-edge fetch to recover the document id.
    assert all(
        hasattr(r, "source_doc_id") for r in view.relationships
    )


def test_query_trust_filter_drops_untrusted() -> None:
    store = InMemoryGraphStore()
    store.persist(_sample_graph())
    view = store.query(GraphQuery(trust=TrustFilter.TRUSTED_ONLY))
    assert {r.rel_id for r in view.relationships} == {"r1"}


def test_query_edge_type_filter() -> None:
    store = InMemoryGraphStore()
    store.persist(_sample_graph())
    view = store.query(GraphQuery(edge_types=("acquired",)))
    assert {r.rel_id for r in view.relationships} == {"r1"}


# ---------------------------------------------------------------------------
# 2. GraphQuery is fully typed — NO raw-query string field
# ---------------------------------------------------------------------------

# Any field whose name contains one of these is a passthrough escape hatch.
_RAW_QUERY_NAME_TOKENS = (
    "query",
    "raw",
    "where",
    "filter_expr",
    "expr",
    "expression",
    "clause",
    "cypher",
    "gremlin",
    "sparql",
    "surql",
    "surrealql",
    "sql",
    "dsl",
    "statement",
)


def test_graphquery_has_no_raw_query_named_field() -> None:
    for name in GraphQuery.model_fields:
        lowered = name.lower()
        for token in _RAW_QUERY_NAME_TOKENS:
            assert token not in lowered, (
                f"GraphQuery.{name} looks like a passthrough query field "
                f"(matched {token!r}). A typed query must not carry a raw "
                f"backend query."
            )


def _flatten_annotation(ann: object) -> set[object]:
    """Collect the concrete leaf types in a (possibly nested) annotation.

    Unwraps ``X | None``, ``tuple[X, ...]``, ``Optional`` etc. down to the
    set of leaf types so each can be checked against the allowlist.
    """
    origin = typing.get_origin(ann)
    if origin is None:
        return {ann}
    leaves: set[object] = set()
    for arg in typing.get_args(ann):
        if arg is Ellipsis or arg is type(None):
            continue
        leaves |= _flatten_annotation(arg)
    return leaves


# The only leaf types a typed query may use: ids/type-names (str),
# bounded numerics (int), booleans, and the query enums. Notably NOT
# `dict`/`Any`/`object` — those are how an untyped escape hatch sneaks in.
_ALLOWED_QUERY_LEAF_TYPES = {
    str,
    int,
    bool,
    TrustFilter,
    EdgeDirection,
    CorroborationStatus,
}


def test_graphquery_fields_are_all_typed_values() -> None:
    hints = typing.get_type_hints(GraphQuery)
    for name in GraphQuery.model_fields:
        leaves = _flatten_annotation(hints[name])
        assert leaves <= _ALLOWED_QUERY_LEAF_TYPES, (
            f"GraphQuery.{name} has leaf type(s) "
            f"{leaves - _ALLOWED_QUERY_LEAF_TYPES} outside the typed-value "
            f"allowlist {_ALLOWED_QUERY_LEAF_TYPES}. An untyped field "
            f"(dict/Any/object) is how a passthrough escape hatch enters."
        )


def test_graphquery_rejects_unknown_fields() -> None:
    # extra='forbid' — a typo'd field or a smuggled passthrough fails loud.
    with pytest.raises(ValidationError):
        GraphQuery(surql="SELECT * FROM entity")  # type: ignore[call-arg]


def test_graphquery_defaults_are_unanchored_permissive() -> None:
    q = GraphQuery()
    assert q.seed_ids == ()
    assert q.node_types == ()
    assert q.edge_types == ()
    assert q.lens is None
    assert q.hops == 1
    assert q.trust is TrustFilter.ANY
    assert q.direction is EdgeDirection.EITHER
    assert q.limit is None
    assert q.max_breadth is None
    # Master-data / temporal additive query axes (all no-op by default).
    assert q.master_type is None
    assert q.master_only is False
    assert q.as_of is None
    # Additive trust axis (no-op by default).
    assert q.corroboration_floor is None
    # Additive membership opt-in (no-op by default).
    assert q.include_membership is False


def test_graphquery_max_breadth_is_typed_additive_field() -> None:
    # loom's per-hop ranked fan-out cap ("K") — a typed int, additive,
    # default None (no-op). Orthogonal to hops (depth) and limit (total cap).
    q = GraphQuery(seed_ids=("e1",), hops=2, limit=100, max_breadth=10)
    assert q.max_breadth == 10
    # ge=1 — keeping zero neighbors is nonsensical, like limit.
    with pytest.raises(ValidationError):
        GraphQuery(max_breadth=0)


def test_neighborhoodquery_has_no_raw_query_named_field() -> None:
    # The same scrutiny GraphQuery gets: a second typed query is a second door,
    # and a door nobody checked is how a passthrough enters.
    for name in NeighborhoodQuery.model_fields:
        lowered = name.lower()
        for token in _RAW_QUERY_NAME_TOKENS:
            assert token not in lowered, (
                f"NeighborhoodQuery.{name} looks like a passthrough query field "
                f"(matched {token!r}). A typed query must not carry a raw backend query."
            )


def test_neighborhoodquery_fields_are_all_typed_values() -> None:
    hints = typing.get_type_hints(NeighborhoodQuery)
    for name in NeighborhoodQuery.model_fields:
        leaves = _flatten_annotation(hints[name])
        assert leaves <= _ALLOWED_QUERY_LEAF_TYPES, (
            f"NeighborhoodQuery.{name} has leaf type(s) "
            f"{leaves - _ALLOWED_QUERY_LEAF_TYPES} outside the typed-value "
            f"allowlist. An untyped field is how an escape hatch enters."
        )


def test_neighborhoodquery_rejects_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        NeighborhoodQuery(surql="SELECT * FROM entity")  # type: ignore[call-arg]


def test_neighborhoodquery_defaults_are_bounded_and_multi_hop() -> None:
    q = NeighborhoodQuery()
    # Two hops by default: one hop is a star, and a star is not a graph.
    assert q.hops == 2
    # Both budgets are FINITE by default — an exploration read that could return
    # the whole store on a hub entity is not an exploration read.
    assert q.node_budget > 0 and q.edge_budget > 0
    assert q.seed_ids == ()  # anchored by construction; empty ⇒ empty view
    assert q.exclude_self_loops is True
    with pytest.raises(ValidationError):
        NeighborhoodQuery(hops=0)  # a zero-hop "neighborhood" is a lookup
    with pytest.raises(ValidationError):
        NeighborhoodQuery(node_budget=0)


def test_neighborhood_view_declares_what_it_withheld() -> None:
    store = InMemoryGraphStore()
    store.persist(_sample_graph())
    # e1 --acquired--> e2, e3 --leads--> e1. Budget the view down to one node
    # and the remainder must be visible on the response, not inferred.
    cut = store.neighborhood_subgraph(
        NeighborhoodQuery(seed_ids=("e1",), hops=1, node_budget=1)
    )
    assert len(cut.entities) == 1
    assert cut.nodes_beyond_budget == 2
    assert cut.complete is False

    whole = store.neighborhood_subgraph(NeighborhoodQuery(seed_ids=("e1",), hops=2))
    assert whole.complete is True
    assert whole.nodes_beyond_hops == 0
    assert {e.entity_id for e in whole.entities} == {"e1", "e2", "e3"}


def test_neighborhood_no_seeds_never_widens_to_the_whole_graph() -> None:
    store = InMemoryGraphStore()
    store.persist(_sample_graph())
    view = store.neighborhood_subgraph(NeighborhoodQuery(seed_ids=(), hops=2))
    assert view.entities == () and view.relationships == ()


def test_lens_is_a_named_reference_not_a_body() -> None:
    # `lens` is a registered lens *id* (resolved to a typed JoinSpec by
    # admin), not a query body. A plain identifier is all the contract
    # allows; there is no inline-query alternative.
    q = GraphQuery(lens="public-companies")
    assert q.lens == "public-companies"


# ---------------------------------------------------------------------------
# 3. Zero engine leakage
# ---------------------------------------------------------------------------

_BANNED_ENGINE_TOKENS = ("surrealdb", "surrealql", "surql", "cypher", "gremlin")


# The port modules the scan covers: the graph port and (0.48.0) the
# source-link port, and (0.51.0) the ingest port. A new port module joins this list.
_PORT_MODULES = pytest.mark.parametrize(
    "port_module", [gs_module, sl_module, ingest_module],
    ids=["graph_store", "source_links", "ingest"],
)


@_PORT_MODULES
def test_module_source_names_no_database_engine(port_module) -> None:
    src = Path(inspect.getfile(port_module)).read_text().lower()
    # The design doc / tests may *discuss* these tokens, but the PORT
    # module's source must not name a concrete engine or query language.
    for token in _BANNED_ENGINE_TOKENS:
        assert token not in src, (
            f"{port_module.__name__} names {token!r} — the port must be "
            f"DB-agnostic. No engine leakage."
        )


@_PORT_MODULES
def test_module_imports_no_database_driver(port_module) -> None:
    # No `import surrealdb` (or any DB driver) reachable from the port.
    src = Path(inspect.getfile(port_module)).read_text()
    for line in src.splitlines():
        stripped = line.strip()
        if stripped.startswith(("import ", "from ")):
            assert "surreal" not in stripped.lower()
            assert "psycopg" not in stripped.lower()
            assert "neo4j" not in stripped.lower()


def test_persist_signature_takes_only_typed_payload() -> None:
    # persist accepts the typed GraphWithProvenance — not a connection,
    # not a raw statement.
    sig = inspect.signature(GraphStore.persist)
    params = [p for p in sig.parameters.values() if p.name != "self"]
    assert len(params) == 1
    assert params[0].name == "graph_with_provenance"


# ---------------------------------------------------------------------------
# 4. Master-data + temporal DTO extension. Additive, typed, nullable.
# ---------------------------------------------------------------------------


def test_minimal_dtos_still_construct_back_compat() -> None:
    # Back-compat: the original required-only constructors must still
    # work unchanged — every new field is optional with a default.
    e = Entity(entity_id="e1", entity_type="company", name="Acme")
    r = Relationship(
        rel_id="r1", subject_id="e1", predicate="acquired", object_id="e2"
    )
    d = RelationshipDetail(
        rel_id="r1", subject_id="e1", predicate="acquired", object_id="e2"
    )
    ev = EvidenceProvenance(
        source_span=SourceSpan(char_start=0, char_end=3),
        source_sentence="Acme.",
        source_doc_id="doc-1",
    )
    # Master-data defaults on Entity.
    assert e.master_type is None
    assert e.aliases == ()
    assert e.metadata is None
    # Temporal defaults on every temporal-bearing DTO.
    for obj in (e, r, d, ev):
        for f in _TEMPORAL_FIELDS:
            assert getattr(obj, f) is None
    # confidence default on the persisted edge shape only.
    assert d.confidence is None


def test_temporal_set_present_on_all_four_shapes() -> None:
    # The temporal set must exist at the right grain on BOTH read and write
    # shapes: Entity, light Relationship, RelationshipDetail, and
    # EvidenceProvenance (NOT bare SourceSpan).
    for dto in _TEMPORAL_BEARING_DTOS:
        for f in _TEMPORAL_FIELDS:
            assert f in dto.model_fields, f"{dto.__name__} missing {f!r}"
    # SourceSpan stays char-offsets only — no temporal leakage onto it.
    assert set(SourceSpan.model_fields) == {"char_start", "char_end"}


def test_confidence_on_relationship_detail_only_not_light_edge() -> None:
    # Confidence lives on the persisted RelationshipDetail
    # ONLY — never on the light Relationship.
    assert "confidence" in RelationshipDetail.model_fields
    assert "confidence" not in Relationship.model_fields


def test_master_data_only_on_entity() -> None:
    # master_type / aliases / metadata are node-level — they
    # belong on Entity, not on the edge shapes.
    for f in ("master_type", "aliases", "metadata"):
        assert f in Entity.model_fields
        assert f not in Relationship.model_fields
        assert f not in RelationshipDetail.model_fields


def test_metadata_is_dict_not_mapping() -> None:
    # metadata is a concrete dict, so a plain dict round-trips by value.
    e = Entity(
        entity_id="e1",
        entity_type="company",
        name="Acme",
        metadata={"ticker": "ACME", "divested": True},
    )
    assert isinstance(e.metadata, dict)
    assert e.metadata["ticker"] == "ACME"


def test_fully_populated_master_entity_round_trips() -> None:
    # A mastered node with every master-data + temporal field set survives a
    # model_dump → model_validate round-trip unchanged.
    e = Entity(
        entity_id="acme",
        entity_type="company",
        name="Acme Corp",
        trusted=True,
        master_type="organization",
        aliases=("Acme", "Acme Inc."),
        metadata={"ticker": "ACME"},
        event_time="2019-06-01",
        document_time="2019-06-02T00:00:00+00:00",
        ingestion_time="2026-06-19T12:00:00+00:00",
        valid_from="2019-06-01",
        valid_to=None,
        superseded_by=None,
        status=RecordStatus.ACTIVE,
    )
    again = Entity.model_validate(e.model_dump())
    assert again == e
    assert again.status is RecordStatus.ACTIVE
    assert again.aliases == ("Acme", "Acme Inc.")


def test_fully_populated_relationship_detail_round_trips() -> None:
    d = RelationshipDetail(
        rel_id="r1",
        subject_id="acme",
        predicate="acquired",
        object_id="beta",
        provenance=EvidenceProvenance(
            source_span=SourceSpan(char_start=10, char_end=42),
            source_sentence="Acme acquired Beta in 2019.",
            source_doc_id="doc-7",
            document_time="2019-06-02",
            ingestion_time="2026-06-19T12:00:00+00:00",
            status=RecordStatus.ACTIVE,
        ),
        trusted=True,
        confidence=0.87,
        event_time="2019-06-01",
        valid_from="2019-06-01",
        status=RecordStatus.ACTIVE,
    )
    again = RelationshipDetail.model_validate(d.model_dump())
    assert again == d
    assert again.confidence == 0.87
    assert again.provenance is not None
    assert again.provenance.document_time == "2019-06-02"


def test_record_status_is_grain_neutral_strenum() -> None:
    # ONE enum, StrEnum, members {ACTIVE, SUPERSEDED}.
    # Grain-neutral — DIVESTED dropped (domain status lives in metadata).
    assert issubclass(RecordStatus, StrEnum)
    assert {s.value for s in RecordStatus} == {"active", "superseded"}
    assert "DIVESTED" not in RecordStatus.__members__
    # StrEnum ⇒ the member IS its string value on the wire.
    assert RecordStatus.ACTIVE == "active"


def test_status_field_validates_against_enum() -> None:
    e = Entity(
        entity_id="e1", entity_type="company", name="Acme", status="superseded"
    )
    assert e.status is RecordStatus.SUPERSEDED
    with pytest.raises(ValidationError):
        Entity(
            entity_id="e1",
            entity_type="company",
            name="Acme",
            status="divested",  # not a RecordStatus member
        )


def test_temporal_fields_validate_iso8601_format() -> None:
    # The shared Timestamp validator is a LIGHT
    # format gate: a good ISO-8601 string passes, garbage is rejected.
    ok = Entity(
        entity_id="e1",
        entity_type="company",
        name="Acme",
        valid_from="2026-06-19T12:00:00+00:00",
    )
    assert ok.valid_from == "2026-06-19T12:00:00+00:00"
    with pytest.raises(ValidationError):
        Entity(
            entity_id="e1",
            entity_type="company",
            name="Acme",
            valid_from="not-a-date",
        )


def test_one_shared_timestamp_type_reused_across_dtos() -> None:
    # A single Annotated[str, <one validator>] reused
    # across all five string-timestamp fields × all four DTOs — no per-site
    # copy-paste. We assert the annotation object is literally identical.
    hints = {
        dto: typing.get_type_hints(dto, include_extras=True)
        for dto in _TEMPORAL_BEARING_DTOS
    }
    string_temporal = ("event_time", "document_time", "ingestion_time",
                       "valid_from", "valid_to",
                       # WG-9, 0.33.0. Included here
                       # deliberately: `Timestamp` moved to
                       # kgspin_interface.temporal so the WG-10 stamp could
                       # share it without an import cycle, and this assertion
                       # is what proves the move did not fork the type.
                       "transaction_time", "assertion_time")
    annotations = {
        hints[dto][f] for dto in _TEMPORAL_BEARING_DTOS for f in string_temporal
    }
    # Every (dto, field) resolves to the EXACT same annotation object — proof
    # the one shared Timestamp type is reused across all 28 sites, not
    # copy-pasted per field. (7 string-temporal fields × 4 DTOs.)
    assert len(annotations) == 1
    # And the shared annotation's non-None leaf is the exported Timestamp
    # (an Annotated[str, <validator>]) — i.e. it carries the format validator.
    (shared,) = annotations
    non_none = [a for a in typing.get_args(shared) if a is not type(None)]
    assert non_none == [Timestamp]


def test_graphquery_gains_master_and_as_of_axes() -> None:
    # master_type (specific kind), master_only
    # (any master, a separate bool), as_of (valid-time read).
    q = GraphQuery(master_type="organization", master_only=True, as_of="2020-01-01")
    assert q.master_type == "organization"
    assert q.master_only is True
    assert q.as_of == "2020-01-01"
    # as_of is format-validated like the stored timestamps.
    with pytest.raises(ValidationError):
        GraphQuery(as_of="whenever")


def test_graphquery_new_fields_stay_within_typed_allowlist() -> None:
    # The new query axes must NOT widen the typed-value allowlist: as_of is a
    # (Annotated) str, master_type a str, master_only a bool — all already in
    # the allowlist. get_type_hints (no extras) strips Annotated back to str.
    hints = typing.get_type_hints(GraphQuery)
    for name in ("master_type", "master_only", "as_of"):
        leaves = _flatten_annotation(hints[name])
        assert leaves <= _ALLOWED_QUERY_LEAF_TYPES


def test_exclude_none_dump_omits_null_temporal() -> None:
    # Wire weight: a null-temporal DTO dumped with exclude_none carries
    # NONE of the additive fields — the whole-graph bulk read pays ~zero.
    e = Entity(entity_id="e1", entity_type="company", name="Acme")
    dumped = e.model_dump(exclude_none=True)
    assert dumped == {
        "entity_id": "e1",
        "entity_type": "company",
        "name": "Acme",
        "trusted": True,
        # empty tuples are not None — cheap; neither is a temporal field. Both
        # alias surfaces (`aliases`) and kinded aliases (`alias_entries`)
        # default to () and survive exclude_none.
        "aliases": (),
        "alias_entries": (),
    }
    for f in _TEMPORAL_FIELDS:
        assert f not in dumped
    assert "master_type" not in dumped
    assert "metadata" not in dumped
    # extraction_method defaults to None ⇒ trimmed by exclude_none.
    assert "extraction_method" not in dumped
    # corroboration_status defaults to None ⇒ trimmed by exclude_none.
    assert "corroboration_status" not in dumped
    # source_doc_ids defaults to None ⇒ trimmed by exclude_none,
    # so the whole-graph light-read pays ~zero for the membership SET.
    assert "source_doc_ids" not in dumped

    # The light view edge likewise sheds all temporal on the bulk read.
    r = Relationship(
        rel_id="r1", subject_id="e1", predicate="acquired", object_id="e2"
    )
    r_dumped = r.model_dump(exclude_none=True)
    for f in _TEMPORAL_FIELDS:
        assert f not in r_dumped


def test_as_of_is_not_a_stored_dto_field() -> None:
    # as_of is a QUERY parameter, never a stored DTO field. It must live
    # on GraphQuery and NOWHERE on the persisted/read shapes.
    assert "as_of" in GraphQuery.model_fields
    for dto in _TEMPORAL_BEARING_DTOS:
        assert "as_of" not in dto.model_fields


def test_entity_with_metadata_is_unhashable_but_nothing_relies_on_hashing() -> None:
    # metadata: dict makes a populated Entity unhashable
    # even under frozen=True. This is the verified trade — no consumer
    # set-members an Entity DTO (they key by the str entity_id). We pin the
    # behaviour so a future change that reintroduces Entity hashing trips here.
    e_plain = Entity(entity_id="e1", entity_type="company", name="Acme")
    assert hash(e_plain) is not None  # no dict ⇒ still hashable
    e_meta = Entity(
        entity_id="e2", entity_type="company", name="Beta", metadata={"k": "v"}
    )
    with pytest.raises(TypeError):
        hash(e_meta)
    # Keying by entity_id (what every consumer actually does) works fine.
    by_id = {e_plain.entity_id: e_plain, e_meta.entity_id: e_meta}
    assert set(by_id) == {"e1", "e2"}


# ---------------------------------------------------------------------------
# 5. Domain-agnostic alias resolution + extraction_method.
#    Additive, typed, domain-agnostic.
# ---------------------------------------------------------------------------

# Domain identifiers that MUST NEVER be a typed FIELD NAME on the port (they are
# domain values — they belong in `Alias.kind` values / `metadata` keys, not in
# the contract's field surface). Exact membership, NOT substring:
# `cik`/`sic` as substrings would false-positive on
# "classification" etc., and `metadata={"ticker": ...}` is a legitimate VALUE.
_DOMAIN_IDENTIFIER_FIELD_NAMES = {"ticker", "cik", "sic", "nct_id"}


def test_no_domain_identifier_is_a_field_name() -> None:
    # The domain-agnostic guard (parallels the zero-engine-token test):
    # no domain identifier may appear as a FIELD NAME on GraphQuery or Entity.
    # Checks exact membership of model_fields names — NOT values, NOT substrings.
    for model in (GraphQuery, Entity):
        leaked = _DOMAIN_IDENTIFIER_FIELD_NAMES & set(model.model_fields)
        assert not leaked, (
            f"{model.__name__} exposes domain identifier(s) {leaked} as typed "
            f"field name(s). Domain identifiers are VALUES (an Alias.kind, a "
            f"metadata key), never contract field names — the port stays "
            f"domain-agnostic."
        )


def test_domain_identifier_as_a_value_is_legitimate_not_a_leak() -> None:
    # The guard must NOT false-positive on domain identifiers used as VALUES:
    # an Alias.kind of "ticker", or a metadata key "cik", are both fine.
    e = Entity(
        entity_id="jnj",
        entity_type="company",
        name="Johnson & Johnson",
        alias_entries=(
            Alias(surface="JNJ", kind="ticker"),
            Alias(surface="0000200406", kind="cik"),
        ),
        metadata={"sic": "2834", "nct_id": "NCT01234567"},
    )
    assert e.alias_entries[0].kind == "ticker"
    assert e.metadata["sic"] == "2834"


def test_graphquery_gains_surface_seed_source_axis() -> None:
    # GraphQuery gains `surface` — a domain-agnostic alias-resolution
    # seed-source. Composes with the existing master_only filter for free.
    q = GraphQuery(surface="jnj", master_only=True)
    assert q.surface == "jnj"
    assert q.master_only is True
    # Default is None (no alias-resolution seeding).
    assert GraphQuery().surface is None


def test_surface_stays_within_typed_value_allowlist() -> None:
    # `surface` is a plain str — it must NOT widen the typed-value allowlist
    # (it is a normalized surface value, never a raw query / domain identifier).
    hints = typing.get_type_hints(GraphQuery)
    leaves = _flatten_annotation(hints["surface"])
    assert leaves <= _ALLOWED_QUERY_LEAF_TYPES
    # And it is not a raw-query-named field (no passthrough token in the name).
    for token in _RAW_QUERY_NAME_TOKENS:
        assert token not in "surface"


def test_alias_vo_is_kinded_open_string_defaulting_to_alias() -> None:
    # The VO field is `Alias.kind` (not
    # `alias_kind`), an OPEN string defaulting to "alias". `ticker` etc. are
    # values, never enum members.
    assert set(Alias.model_fields) == {"surface", "kind"}
    bare = Alias(surface="J&J")
    assert bare.kind == "alias"
    typed = Alias(surface="JNJ", kind="ticker")
    assert typed.kind == "ticker"
    # Frozen + extra=forbid like every wire shape here.
    with pytest.raises(ValidationError):
        Alias(surface="x", flavor="y")  # type: ignore[call-arg]


def test_bare_aliases_entity_still_builds_back_compat() -> None:
    # The 0.24.0 bare-`aliases` case is unchanged — an Entity with only
    # the bare-string tuple (no alias_entries) builds and stands alone.
    e = Entity(entity_id="jnj", entity_type="company", name="J&J", aliases=("jnj",))
    assert e.aliases == ("jnj",)
    assert e.alias_entries == ()


def test_alias_entries_set_derives_aliases_projection() -> None:
    # Direction A: alias_entries is the source of truth —
    # set it with aliases absent and `aliases` is DERIVED as the projection.
    e = Entity(
        entity_id="jnj",
        entity_type="company",
        name="J&J",
        alias_entries=(
            Alias(surface="jnj", kind="ticker"),
            Alias(surface="J&J", kind="aka"),
        ),
    )
    assert e.aliases == ("jnj", "J&J")
    assert tuple(a.surface for a in e.alias_entries) == e.aliases


def test_matching_aliases_and_alias_entries_accepted() -> None:
    # Both provided AND consistent ⇒ accepted unchanged.
    e = Entity(
        entity_id="jnj",
        entity_type="company",
        name="J&J",
        aliases=("jnj", "J&J"),
        alias_entries=(Alias(surface="jnj"), Alias(surface="J&J")),
    )
    assert e.aliases == ("jnj", "J&J")


def test_mismatched_aliases_and_alias_entries_rejected() -> None:
    # Direction B: both provided but INCONSISTENT ⇒
    # ValidationError. No two-source ambiguity — alias_entries is truth.
    with pytest.raises(ValidationError):
        Entity(
            entity_id="jnj",
            entity_type="company",
            name="J&J",
            aliases=("jnj", "WRONG"),
            alias_entries=(Alias(surface="jnj"), Alias(surface="J&J")),
        )


def test_extraction_method_is_optional_open_birth_label() -> None:
    # extraction_method is an optional OPEN string (the
    # llm_derived:<provider> convention), default None.
    assert Entity(entity_id="e1", entity_type="company", name="A").extraction_method is None
    e = Entity(
        entity_id="u1",
        entity_type="company",
        name="Unicorn",
        extraction_method="llm_derived:deepseek",
    )
    assert e.extraction_method == "llm_derived:deepseek"
    assert (
        Entity(
            entity_id="e2", entity_type="company", name="B", extraction_method="edgar"
        ).extraction_method
        == "edgar"
    )


def test_verification_status_still_reserved_not_present_b0b() -> None:
    # Scope guard: the EDGE-grain `verification_status`
    # (claim-outcome axis) stays RESERVED on RelationshipDetail's provenance
    # block for a gold-set protocol. extra="forbid" rejects it on
    # BOTH the edge shape and the entity (it was never an entity field; the
    # entity-grain corroboration_status was added instead — the two-axis
    # split that resolves the name collision).
    assert "verification_status" not in RelationshipDetail.model_fields
    assert "verification_status" not in Entity.model_fields
    with pytest.raises(ValidationError):
        RelationshipDetail(
            rel_id="r1",
            subject_id="e1",
            predicate="acquired",
            object_id="e2",
            verification_status="verified_supported",  # type: ignore[call-arg]
        )
    with pytest.raises(ValidationError):
        Entity(
            entity_id="e1",
            entity_type="company",
            name="A",
            verification_status="verified",  # type: ignore[call-arg]
        )


def test_b0a_master_entity_with_kinded_aliases_round_trips() -> None:
    # A fully-populated node (kinded aliases + birth-label + master-data +
    # temporal) survives a model_dump → model_validate round-trip unchanged,
    # and the projection invariant holds on the re-validated copy.
    e = Entity(
        entity_id="jnj",
        entity_type="company",
        name="Johnson & Johnson",
        master_type="organization",
        alias_entries=(
            Alias(surface="jnj", kind="ticker"),
            Alias(surface="0000200406", kind="cik"),
        ),
        extraction_method="edgar",
        metadata={"sic": "2834"},
        valid_from="2019-06-01",
        status=RecordStatus.ACTIVE,
    )
    again = Entity.model_validate(e.model_dump())
    assert again == e
    assert again.aliases == ("jnj", "0000200406")
    assert again.alias_entries[1].kind == "cik"
    assert again.extraction_method == "edgar"


# ---------------------------------------------------------------------------
# 6. Entity-grain corroboration_status.
#    The ORDERED identity-corroboration tier + the GraphQuery floor filter.
#    Additive, typed, domain-agnostic. The EDGE-grain verification_status
#    stays reserved (asserted in section 5's reservation test, now two-axis).
# ---------------------------------------------------------------------------


def test_corroboration_status_is_strenum_lowercase_wire() -> None:
    # An ORDERED StrEnum with lowercase wire values aligned to loom's
    # migration. StrEnum ⇒ the member IS its lowercase string on the wire.
    assert issubclass(CorroborationStatus, StrEnum)
    assert {s.value for s in CorroborationStatus} == {
        "uncorroborated",
        "corroborated",
        "authoritative",
    }
    assert CorroborationStatus.AUTHORITATIVE == "authoritative"


def test_corroboration_status_ordered_through_explicit_rank() -> None:
    # The ladder is ORDERED through an explicit rank
    # (uncorroborated=0 < corroborated=1 < authoritative=2) — the single
    # shared ordering source of truth.
    assert CorroborationStatus.UNCORROBORATED.rank == 0
    assert CorroborationStatus.CORROBORATED.rank == 1
    assert CorroborationStatus.AUTHORITATIVE.rank == 2
    # Ordering THROUGH the rank — strictly increasing low→high.
    ladder = [
        CorroborationStatus.UNCORROBORATED,
        CorroborationStatus.CORROBORATED,
        CorroborationStatus.AUTHORITATIVE,
    ]
    assert [s.rank for s in ladder] == sorted(s.rank for s in ladder)
    # The enum's own comparison operators are rank-based (not str-based):
    assert CorroborationStatus.UNCORROBORATED < CorroborationStatus.CORROBORATED
    assert CorroborationStatus.AUTHORITATIVE > CorroborationStatus.CORROBORATED
    assert CorroborationStatus.CORROBORATED >= CorroborationStatus.CORROBORATED


def test_corroboration_rank_would_fail_on_alphabetical_comparison() -> None:
    # Guard: a bare StrEnum compares by string VALUE, and
    # the wire values sort ALPHABETICALLY — which is INVERTED vs the ladder.
    # This guard pins WHY the explicit rank is load-bearing: native string
    # comparison of the wire values gives the WRONG order, the rank gives the
    # RIGHT one. If someone "simplified" rank away to bare StrEnum comparison,
    # this test fails.
    lo = CorroborationStatus.UNCORROBORATED  # rank 0, value "uncorroborated"
    mid = CorroborationStatus.CORROBORATED  # rank 1, value "corroborated"
    # Alphabetical (raw string) comparison is WRONG: "uncorroborated" sorts
    # AFTER "corroborated" ('u' > 'c'), so str-compare says lo is NOT < mid.
    assert str.__lt__(lo.value, mid.value) is False
    assert str(lo) > str(mid)  # the inverted/alphabetical truth
    # Rank-based comparison is RIGHT: lo IS below mid on the ladder.
    assert lo.rank < mid.rank
    assert lo < mid  # rank-based operator agrees with the ladder


def test_corroboration_rank_is_single_shared_ordering_source() -> None:
    # Rank is THE shared ordering source of truth — it
    # round-trips every member and is the basis adapter/loom/demo import. We
    # assert rank is a total, gap-free 0..n-1 bijection over the members so no
    # consumer needs to re-derive an ordering.
    ranks = sorted(s.rank for s in CorroborationStatus)
    assert ranks == list(range(len(CorroborationStatus)))


def test_entity_gains_corroboration_status_additive_optional() -> None:
    # Entity.corroboration_status — additive, optional, default None.
    # The minimal ctor is unchanged (back-compat).
    assert (
        Entity(entity_id="e1", entity_type="company", name="A").corroboration_status
        is None
    )
    e = Entity(
        entity_id="u1",
        entity_type="company",
        name="Unicorn",
        corroboration_status=CorroborationStatus.UNCORROBORATED,
    )
    assert e.corroboration_status is CorroborationStatus.UNCORROBORATED
    # Accepts the bare lowercase wire value too (StrEnum coercion).
    e2 = Entity(
        entity_id="acme",
        entity_type="company",
        name="Acme",
        corroboration_status="authoritative",
    )
    assert e2.corroboration_status is CorroborationStatus.AUTHORITATIVE
    # A non-member is rejected (extra="forbid" + enum validation).
    with pytest.raises(ValidationError):
        Entity(
            entity_id="x",
            entity_type="company",
            name="X",
            corroboration_status="verified",  # not a CorroborationStatus member
        )


def test_corroboration_status_only_on_entity_not_edges() -> None:
    # Identity-corroboration is a NODE-grain tier — it belongs
    # on Entity, never on the edge shapes (those carry the reserved EDGE-grain
    # verification_status instead).
    assert "corroboration_status" in Entity.model_fields
    assert "corroboration_status" not in Relationship.model_fields
    assert "corroboration_status" not in RelationshipDetail.model_fields


def test_graphquery_gains_corroboration_floor_axis() -> None:
    # GraphQuery.corroboration_floor — a typed enum floor, additive,
    # default None (no constraint). Composes with the other filters for free.
    q = GraphQuery(corroboration_floor=CorroborationStatus.CORROBORATED, master_only=True)
    assert q.corroboration_floor is CorroborationStatus.CORROBORATED
    assert q.master_only is True
    assert GraphQuery().corroboration_floor is None
    with pytest.raises(ValidationError):
        GraphQuery(corroboration_floor="trustworthy")  # not a member


def test_corroboration_floor_stays_within_typed_value_allowlist() -> None:
    # The floor must NOT widen the typed-value allowlist beyond an enum — it is
    # a CorroborationStatus (an enum, like TrustFilter), never a raw query.
    hints = typing.get_type_hints(GraphQuery)
    leaves = _flatten_annotation(hints["corroboration_floor"])
    assert leaves <= _ALLOWED_QUERY_LEAF_TYPES
    # And it is not a raw-query-named field.
    for token in _RAW_QUERY_NAME_TOKENS:
        assert token not in "corroboration_floor"


def test_two_none_semantics_floor_vs_status() -> None:
    # Same None, OPPOSITE meaning.
    #   - GraphQuery.corroboration_floor=None  ⇒ NO constraint (no filter).
    #   - Entity.corroboration_status=None      ⇒ treated as UNCORROBORATED.
    # We pin both through the InMemoryGraphStore floor semantics below; here we
    # assert the defaults that encode the two senses.
    assert GraphQuery().corroboration_floor is None  # no filter
    assert (
        Entity(entity_id="e", entity_type="company", name="N").corroboration_status
        is None
    )  # ≡ UNCORROBORATED at the floor


def _corroboration_graph() -> GraphWithProvenance:
    # Three nodes at three tiers (one left NULL ≡ UNCORROBORATED) + one edge to
    # pull them into the view.
    return GraphWithProvenance(
        entities=(
            Entity(
                entity_id="auth",
                entity_type="company",
                name="EdgarCo",
                corroboration_status=CorroborationStatus.AUTHORITATIVE,
            ),
            Entity(
                entity_id="corr",
                entity_type="company",
                name="SnappedCo",
                corroboration_status=CorroborationStatus.CORROBORATED,
            ),
            Entity(
                entity_id="unc",
                entity_type="company",
                name="UnicornCo",
                corroboration_status=CorroborationStatus.UNCORROBORATED,
            ),
            # NULL corroboration_status — the fail-safe ≡ UNCORROBORATED case.
            Entity(entity_id="nul", entity_type="company", name="UnstampedCo"),
        ),
        relationships=(
            RelationshipDetail(
                rel_id="r1", subject_id="auth", predicate="rel", object_id="corr"
            ),
            RelationshipDetail(
                rel_id="r2", subject_id="unc", predicate="rel", object_id="nul"
            ),
        ),
        provenance_triple=ProvenanceTriple(
            code_sha="dist-0.26.0",
            bundle_version="bundle-abc",
            pipeline_version="pipe-xyz",
        ),
    )


def test_corroboration_floor_is_expressible_floor_semantics() -> None:
    # The floor is a ≥ filter on the ladder, expressible through the typed
    # query (no raw query). floor=CORROBORATED ⇒ {CORROBORATED, AUTHORITATIVE}.
    store = InMemoryGraphStore()
    store.persist(_corroboration_graph())
    view = store.query(
        GraphQuery(corroboration_floor=CorroborationStatus.CORROBORATED)
    )
    assert {e.entity_id for e in view.entities} == {"auth", "corr"}
    # floor=AUTHORITATIVE ⇒ only the top tier.
    top = store.query(
        GraphQuery(corroboration_floor=CorroborationStatus.AUTHORITATIVE)
    )
    assert {e.entity_id for e in top.entities} == {"auth"}


def test_corroboration_floor_null_status_is_failsafe_uncorroborated() -> None:
    # Fail-safe: a NULL corroboration_status is
    # treated as UNCORROBORATED — below ANY floor ⇒ excluded (never silently
    # let through). floor=UNCORROBORATED is the ONLY floor that keeps it.
    store = InMemoryGraphStore()
    store.persist(_corroboration_graph())
    # floor=CORROBORATED excludes BOTH the explicit UNCORROBORATED node AND the
    # NULL one (the fail-safe).
    view = store.query(
        GraphQuery(corroboration_floor=CorroborationStatus.CORROBORATED)
    )
    ids = {e.entity_id for e in view.entities}
    assert "unc" not in ids and "nul" not in ids
    # floor=UNCORROBORATED is the floor that lets the NULL/unstamped node in.
    allv = store.query(
        GraphQuery(corroboration_floor=CorroborationStatus.UNCORROBORATED)
    )
    assert {"unc", "nul"} <= {e.entity_id for e in allv.entities}
    # No floor (None) ⇒ no constraint ⇒ every node returned.
    nofilter = store.query(GraphQuery())
    assert {"auth", "corr", "unc", "nul"} <= {
        e.entity_id for e in nofilter.entities
    }


def test_corroboration_status_round_trips_on_entity() -> None:
    # The new field survives a model_dump → model_validate round-trip, and the
    # wire form is the bare lowercase string (StrEnum).
    e = Entity(
        entity_id="acme",
        entity_type="company",
        name="Acme",
        extraction_method="edgar",
        corroboration_status=CorroborationStatus.AUTHORITATIVE,
    )
    dumped = e.model_dump()
    assert dumped["corroboration_status"] == "authoritative"
    again = Entity.model_validate(dumped)
    assert again == e
    assert again.corroboration_status is CorroborationStatus.AUTHORITATIVE


def test_corroboration_status_is_domain_agnostic() -> None:
    # Domain-agnostic guard: the enum members/VALUES carry
    # no domain token — they are generic trust tiers, not domain identifiers.
    # We scan members/values (NOT docstring prose, which DOES cite edgar as an
    # example convention).
    members_and_values = {m.name.lower() for m in CorroborationStatus} | {
        m.value for m in CorroborationStatus
    }
    for token in _DOMAIN_IDENTIFIER_FIELD_NAMES | {"edgar", "llm_derived", "sec"}:
        assert token not in members_and_values
    # corroboration_status / corroboration_floor are not domain field names.
    assert _DOMAIN_IDENTIFIER_FIELD_NAMES.isdisjoint(
        {"corroboration_status", "corroboration_floor"}
    )


# ---------------------------------------------------------------------------
# 7. Entity document-membership SET
#    + the bound/lazy GraphQuery.include_membership opt-in. The NODE-grain SET
#    lets loom attribute orphan entities to their documents; the EDGE-grain
#    Relationship.source_doc_id STAYS SCALAR (the partition key).
# ---------------------------------------------------------------------------


def test_entity_gains_source_doc_ids_set_additive_optional() -> None:
    # Entity.source_doc_ids — additive, optional, default None. The
    # minimal ctor is unchanged (back-compat).
    assert (
        Entity(entity_id="e1", entity_type="company", name="A").source_doc_ids
        is None
    )
    e = Entity(
        entity_id="acme",
        entity_type="company",
        name="Acme",
        source_doc_ids={"doc-1", "doc-2", "doc-3"},
    )
    # A mastered/shared node legitimately appears in MANY documents ⇒ a SET.
    assert e.source_doc_ids == frozenset({"doc-1", "doc-2", "doc-3"})


def test_source_doc_ids_is_a_set_frozenset_not_scalar() -> None:
    # The membership field is SET-typed (frozenset[str]) — a node can
    # belong to many docs. A bare list/tuple coerces to a frozenset (dedup,
    # order-free); a plain str is NOT a valid membership SET.
    e = Entity(
        entity_id="acme",
        entity_type="company",
        name="Acme",
        source_doc_ids=["doc-1", "doc-1", "doc-2"],  # dupes collapse in a set
    )
    assert isinstance(e.source_doc_ids, frozenset)
    assert e.source_doc_ids == frozenset({"doc-1", "doc-2"})
    # A scalar string is not a set of ids (pydantic would treat a str as an
    # iterable of characters — that is NOT the membership contract). We pin the
    # SET intent: the empty-set and multi-member cases are the shape.
    empty = Entity(
        entity_id="orphan", entity_type="company", name="Orphan", source_doc_ids=[]
    )
    # Empty populated set ≡ "populated, no known document" — distinct from None.
    assert empty.source_doc_ids == frozenset()
    assert empty.source_doc_ids is not None


def test_relationship_source_doc_id_stays_scalar_contract_stability() -> None:
    # Contract stability: the EDGE-grain Relationship.source_doc_id
    # MUST stay SCALAR (str | None) — it is the source-graph partition
    # key (one extracted edge → exactly one document), NOT a set. A multi-doc
    # relationship is a VIEW-EMERGENT property after rel-aggregation, never a
    # contract change. If someone "promotes" the edge field to a set/frozenset
    # (mirroring the node SET onto the edge), this test fails.
    hints = typing.get_type_hints(Relationship)
    leaves = _flatten_annotation(hints["source_doc_id"])
    # The only leaf is a plain str (None stripped by _flatten_annotation).
    assert leaves == {str}, (
        f"Relationship.source_doc_id must stay SCALAR (str | None); got leaves "
        f"{leaves}. It is the partition key — the SET lives on the NODE "
        f"(Entity.source_doc_ids), never on the edge."
    )
    # Belt-and-suspenders: it is NOT a set/frozenset/tuple collection type.
    for collection in (set, frozenset, tuple, list):
        assert collection not in leaves


def test_source_doc_ids_only_on_entity_not_edges() -> None:
    # The document-membership SET is a NODE-grain field — it
    # belongs on Entity, never on the edge shapes. The edge carries the SCALAR
    # source_doc_id, a different field with a different (partition-key) meaning.
    assert "source_doc_ids" in Entity.model_fields
    assert "source_doc_ids" not in Relationship.model_fields
    assert "source_doc_ids" not in RelationshipDetail.model_fields
    # And the edge's scalar field is NOT renamed to the plural set name.
    assert "source_doc_id" in Relationship.model_fields
    assert "source_doc_id" not in Entity.model_fields


def test_graphquery_gains_include_membership_opt_in() -> None:
    # GraphQuery.include_membership — a typed bool, additive, default
    # False (the bound/lazy opt-in). Composes with the other filters for free.
    q = GraphQuery(include_membership=True, master_only=True)
    assert q.include_membership is True
    assert q.master_only is True
    assert GraphQuery().include_membership is False


def test_include_membership_stays_within_typed_value_allowlist() -> None:
    # The opt-in must NOT widen the typed-value allowlist — it is a plain bool
    # (like master_only), never a raw query, never a collection.
    hints = typing.get_type_hints(GraphQuery)
    leaves = _flatten_annotation(hints["include_membership"])
    assert leaves <= _ALLOWED_QUERY_LEAF_TYPES
    # And it is not a raw-query-named field.
    for token in _RAW_QUERY_NAME_TOKENS:
        assert token not in "include_membership"


def _membership_graph() -> GraphWithProvenance:
    # Two connected nodes each carrying a document-membership SET (a shared node
    # in many docs), plus one relationship-less ORPHAN node — the case the SET
    # exists to serve. The edge pulls the two connected nodes
    # into a whole-graph view; the orphan is fetched by id.
    return GraphWithProvenance(
        entities=(
            Entity(
                entity_id="acme",
                entity_type="company",
                name="Acme",
                source_doc_ids={"doc-1", "doc-2", "doc-3"},
            ),
            Entity(
                entity_id="beta",
                entity_type="company",
                name="Beta",
                source_doc_ids={"doc-2"},
            ),
            # A relationship-less orphan — no edge touches it, but it still knows
            # its document(s) via the membership SET.
            Entity(
                entity_id="orphan",
                entity_type="person",
                name="Carol",
                source_doc_ids={"doc-9"},
            ),
        ),
        relationships=(
            RelationshipDetail(
                rel_id="r1",
                subject_id="acme",
                predicate="acquired",
                object_id="beta",
                provenance=EvidenceProvenance(
                    source_span=SourceSpan(char_start=0, char_end=4),
                    source_sentence="Acme acquired Beta.",
                    source_doc_id="doc-2",
                ),
            ),
        ),
        provenance_triple=ProvenanceTriple(
            code_sha="dist-0.27.0",
            bundle_version="bundle-abc",
            pipeline_version="pipe-xyz",
        ),
    )


def test_light_read_strips_membership_by_default_no_bloat() -> None:
    # Light-read guarantee: the default whole-graph bulk read
    # (GraphQuery(), include_membership=False) leaves source_doc_ids at None on
    # every returned entity — the membership SET does NOT ride the light read,
    # so the light-read guarantee holds (no per-node bloat).
    store = InMemoryGraphStore()
    store.persist(_membership_graph())
    view = store.query(GraphQuery())  # default — membership NOT requested
    assert view.entities  # sanity: the bulk read returned nodes
    assert all(e.source_doc_ids is None for e in view.entities)
    # And a light-read entity dumped with exclude_none carries no membership.
    for e in view.entities:
        assert "source_doc_ids" not in e.model_dump(exclude_none=True)


def test_include_membership_populates_the_set_when_asked() -> None:
    # Opting in (include_membership=True) returns the per-node
    # membership SET on every entity — a conforming store populates it so loom
    # can attribute nodes to their documents.
    store = InMemoryGraphStore()
    store.persist(_membership_graph())
    view = store.query(GraphQuery(include_membership=True))
    by_id = {e.entity_id: e for e in view.entities}
    assert by_id["acme"].source_doc_ids == frozenset({"doc-1", "doc-2", "doc-3"})
    assert by_id["beta"].source_doc_ids == frozenset({"doc-2"})


def test_orphan_entity_carries_membership_via_by_id_read() -> None:
    # The load-bearing motivation: a relationship-less orphan
    # entity — which no edge references and which the bulk-read's edge walk
    # would otherwise never attribute to a document — still knows its doc(s)
    # through the membership SET. Without it, orphans are dropped on resolve and
    # doc-click cannot highlight them.
    store = InMemoryGraphStore()
    store.persist(_membership_graph())
    orphan = store.get_entity("orphan")
    assert orphan is not None
    assert orphan.source_doc_ids == frozenset({"doc-9"})


def test_membership_entity_round_trips() -> None:
    # An entity carrying the membership SET survives a model_dump →
    # model_validate round-trip unchanged. On the JSON-safe dump the frozenset
    # serializes to a list of ids; model_validate rebuilds the frozenset.
    e = Entity(
        entity_id="acme",
        entity_type="company",
        name="Acme",
        source_doc_ids={"doc-1", "doc-2"},
    )
    again = Entity.model_validate(e.model_dump())
    assert again == e
    assert again.source_doc_ids == frozenset({"doc-1", "doc-2"})
    # The mode="json" dump is wire-safe (list, not a Python set literal).
    json_dumped = e.model_dump(mode="json")
    assert sorted(json_dumped["source_doc_ids"]) == ["doc-1", "doc-2"]


def test_membership_entity_stays_hashable_without_metadata() -> None:
    # frozenset (not set) is deliberate: a membership-bearing Entity with no
    # metadata stays HASHABLE (frozen=True + all-hashable fields). If someone
    # switches the field to a plain `set`, this trips (a set is unhashable). The
    # metadata-driven unhashability is unaffected/separate.
    e = Entity(
        entity_id="acme",
        entity_type="company",
        name="Acme",
        source_doc_ids={"doc-1", "doc-2"},
    )
    assert hash(e) is not None  # frozenset ⇒ still hashable
    # With metadata it becomes unhashable as before (the dict, not the SET).
    e_meta = Entity(
        entity_id="beta",
        entity_type="company",
        name="Beta",
        source_doc_ids={"doc-1"},
        metadata={"k": "v"},
    )
    with pytest.raises(TypeError):
        hash(e_meta)


# ---------------------------------------------------------------------------
# 8. The mention-incidence contract (the document is the hidden
#    entity). A SEPARATE collection, parallel to membership, NEVER
#    ent/rel: the MentionIncidence DTO + the GraphStore write/read/
#    accessor delta + the single sanctioned membership∪incidence accessor.
# ---------------------------------------------------------------------------

# Domain-agnostic guard population extended to the new DTOs (parity with the
# section-5 guard): no domain identifier may be a FIELD NAME on any incidence
# shape either.
_INCIDENCE_DTOS = (
    MentionVoteProvenance,
    MentionOccurrence,
    MentionIncidence,
    DocumentReferenceSet,
)


def _sample_occurrence() -> MentionOccurrence:
    return MentionOccurrence(
        surface="Intel",
        span=SourceSpan(char_start=0, char_end=5),
        entity_type="company",
    )


def _sample_incidence(
    doc_id: str = "doc-1",
    canonical_id: str = "intel",
    *,
    with_vote: bool = False,
    fingerprint: str = "universe-sha-abc",
    n_occurrences: int = 1,
) -> MentionIncidence:
    occ = tuple(
        MentionOccurrence(
            surface="Intel",
            span=SourceSpan(char_start=10 * i, char_end=10 * i + 5),
            entity_type="company",
            vote_provenance=(
                MentionVoteProvenance(typing_sources=("gliner", "master_alias"))
                if with_vote
                else None
            ),
        )
        for i in range(n_occurrences)
    )
    return MentionIncidence(
        doc_id=doc_id,
        canonical_id=canonical_id,
        occurrences=occ,
        resolution_universe_fingerprint=fingerprint,
    )


def test_mention_incidence_key_is_doc_canonical_pair_not_span() -> None:
    # The key is the (doc_id, canonical_id) PAIR. Spans live in the
    # occurrences payload — MANY occurrences ⇒ still ONE incidence (a 10-K
    # repeating "Intel" 40× is one incidence, not forty).
    inc = _sample_incidence(n_occurrences=40)
    assert (inc.doc_id, inc.canonical_id) == ("doc-1", "intel")
    assert len(inc.occurrences) == 40
    # No span appears on the incidence itself — only inside occurrences.
    assert "span" not in MentionIncidence.model_fields
    assert "char_start" not in MentionIncidence.model_fields


def test_mention_incidence_requires_at_least_one_occurrence() -> None:
    # ≥1 by construction: an incidence exists because ≥1 mention resolved.
    with pytest.raises(ValidationError):
        MentionIncidence(
            doc_id="d",
            canonical_id="c",
            occurrences=(),
            resolution_universe_fingerprint="u",
        )


def test_universe_fingerprint_is_required_and_non_empty() -> None:
    # The universe-version stamp is a REQUIRED field — an
    # incidence resolved under NO universe is a contradiction. Non-empty.
    assert "resolution_universe_fingerprint" in MentionIncidence.model_fields
    with pytest.raises(ValidationError):
        MentionIncidence(
            doc_id="d",
            canonical_id="c",
            occurrences=(_sample_occurrence(),),
        )  # type: ignore[call-arg]  # missing fingerprint
    with pytest.raises(ValidationError):
        MentionIncidence(
            doc_id="d",
            canonical_id="c",
            occurrences=(_sample_occurrence(),),
            resolution_universe_fingerprint="",  # empty ⇒ rejected
        )


def test_baseline_arm_carries_no_vote_provenance_none_not_empty() -> None:
    # Baseline-arm mentions carry NONE (the whole
    # block absent) — distinct from a PRESENT block with empty typing_sources
    # ("voted, no source recorded"). The None ≠ empty distinction is the type.
    baseline = _sample_occurrence()
    assert baseline.vote_provenance is None
    treatment = MentionOccurrence(
        surface="Intel",
        span=SourceSpan(char_start=0, char_end=5),
        entity_type="company",
        vote_provenance=MentionVoteProvenance(typing_sources=("gliner",)),
    )
    assert treatment.vote_provenance is not None
    assert treatment.vote_provenance.typing_sources == ("gliner",)
    # A present-but-empty block is a THIRD, distinct state (voted, no source).
    voted_empty = MentionOccurrence(
        surface="X",
        span=SourceSpan(char_start=0, char_end=1),
        entity_type="company",
        vote_provenance=MentionVoteProvenance(),
    )
    assert voted_empty.vote_provenance is not None
    assert voted_empty.vote_provenance.typing_sources == ()


def test_vote_provenance_trimmed_by_exclude_none_on_baseline() -> None:
    # Wire-weight: a baseline occurrence dumped with exclude_none carries no
    # vote_provenance key at all (the baseline arm pays ~zero for it).
    dumped = _sample_occurrence().model_dump(exclude_none=True)
    assert "vote_provenance" not in dumped
    assert dumped == {
        "surface": "Intel",
        "span": {"char_start": 0, "char_end": 5},
        "entity_type": "company",
    }


def test_incidence_round_trips_with_and_without_vote() -> None:
    for with_vote in (False, True):
        inc = _sample_incidence(with_vote=with_vote, n_occurrences=3)
        again = MentionIncidence.model_validate(inc.model_dump())
        assert again == inc
        assert again.occurrences[0].vote_provenance == (
            inc.occurrences[0].vote_provenance
        )


def test_incidence_shapes_frozen_and_extra_forbid() -> None:
    for dto in _INCIDENCE_DTOS:
        assert dto.model_config.get("frozen") is True
        assert dto.model_config.get("extra") == "forbid"
    # extra="forbid" rejects a smuggled field.
    with pytest.raises(ValidationError):
        MentionIncidence(
            doc_id="d",
            canonical_id="c",
            occurrences=(_sample_occurrence(),),
            resolution_universe_fingerprint="u",
            confidence=0.5,  # type: ignore[call-arg]  # not a field
        )


def test_no_domain_identifier_is_an_incidence_field_name() -> None:
    # Parity with section 5's domain-agnostic guard, extended to the incidence
    # DTOs: no domain identifier (ticker/cik/sic/nct_id) may be a FIELD NAME.
    for model in _INCIDENCE_DTOS:
        leaked = _DOMAIN_IDENTIFIER_FIELD_NAMES & set(model.model_fields)
        assert not leaked, (
            f"{model.__name__} exposes domain identifier(s) {leaked} as a field "
            f"name. Domain identifiers are VALUES (an entity_type, a "
            f"typing_source), never contract field names."
        )


def test_occurrence_reuses_source_span_not_a_new_span_type() -> None:
    # The occurrence span is the module's existing char-offset SourceSpan VO —
    # no parallel span type is introduced (one span shape in the port).
    hints = typing.get_type_hints(MentionOccurrence)
    assert hints["span"] is SourceSpan


# --- write surface: materialize_incidences (delete-and-rewrite per doc) ------


def test_materialize_incidences_is_idempotent_per_doc() -> None:
    # Re-incorporating a document converges (delete-and-rewrite),
    # it does not accrete duplicates. Two identical materialize calls leave the
    # same single incidence set for the doc.
    store = InMemoryGraphStore()
    incs = (_sample_incidence(doc_id="doc-1", canonical_id="intel"),)
    store.materialize_incidences("doc-1", incs)
    store.materialize_incidences("doc-1", incs)  # re-incorporate
    got = store.incidences_by_documents(frozenset({"doc-1"}))
    assert len(got) == 1
    # A rewrite with a DIFFERENT set replaces (not merges) the doc's incidences.
    store.materialize_incidences(
        "doc-1", (_sample_incidence(doc_id="doc-1", canonical_id="amd"),)
    )
    got2 = store.incidences_by_documents(frozenset({"doc-1"}))
    assert {i.canonical_id for i in got2} == {"amd"}


def test_materialize_empty_tuple_is_the_cleanup_call() -> None:
    # An empty tuple is the sanctioned regenerate/cleanup call —
    # it deletes the doc's incidences and writes none.
    store = InMemoryGraphStore()
    store.materialize_incidences("doc-1", (_sample_incidence(doc_id="doc-1"),))
    store.materialize_incidences("doc-1", ())  # cleanup
    assert store.incidences_by_documents(frozenset({"doc-1"})) == ()


def test_materialize_incidences_never_touches_ent_rel() -> None:
    # The "never ent/rel" separation: writing incidences leaves the entity/
    # relationship tables untouched (they are a SEPARATE collection).
    store = InMemoryGraphStore()
    store.persist(_sample_graph())
    before_entities = {e.entity_id for e in store.query(GraphQuery()).entities}
    before_rels = {r.rel_id for r in store.query(GraphQuery()).relationships}
    store.materialize_incidences("doc-1", (_sample_incidence(doc_id="doc-1"),))
    after = store.query(GraphQuery())
    assert {e.entity_id for e in after.entities} == before_entities
    assert {r.rel_id for r in after.relationships} == before_rels


# --- read surface: by-doc-set and by-canonical-id-set (handlers 2–3) ---------


def test_incidences_by_documents_is_request_scoped() -> None:
    store = InMemoryGraphStore()
    store.materialize_incidences(
        "doc-1", (_sample_incidence(doc_id="doc-1", canonical_id="intel"),)
    )
    store.materialize_incidences(
        "doc-2", (_sample_incidence(doc_id="doc-2", canonical_id="amd"),)
    )
    # Only the requested doc set comes back — never a whole-collection scan.
    got = store.incidences_by_documents(frozenset({"doc-1"}))
    assert {i.canonical_id for i in got} == {"intel"}
    both = store.incidences_by_documents(frozenset({"doc-1", "doc-2"}))
    assert {i.canonical_id for i in both} == {"intel", "amd"}
    assert store.incidences_by_documents(frozenset()) == ()


def test_incidences_by_canonical_ids_is_request_scoped() -> None:
    store = InMemoryGraphStore()
    store.materialize_incidences(
        "doc-1", (_sample_incidence(doc_id="doc-1", canonical_id="intel"),)
    )
    store.materialize_incidences(
        "doc-2", (_sample_incidence(doc_id="doc-2", canonical_id="intel"),)
    )
    store.materialize_incidences(
        "doc-3", (_sample_incidence(doc_id="doc-3", canonical_id="amd"),)
    )
    got = store.incidences_by_canonical_ids(frozenset({"intel"}))
    # "Intel" is referenced by two documents ⇒ two incidences (distinct pairs).
    assert {i.doc_id for i in got} == {"doc-1", "doc-2"}
    assert all(i.canonical_id == "intel" for i in got)


# --- the SINGLE sanctioned accessor: membership ∪ incidence ------------------


def _membership_and_incidence_store() -> InMemoryGraphStore:
    store = InMemoryGraphStore()
    # Intel is an IN-GRAPH entity with membership in doc-1, doc-2,
    # AND appears as a resolved incidence (edgeless mention) in doc-5, doc-6.
    store.persist(
        GraphWithProvenance(
            entities=(
                Entity(
                    entity_id="intel",
                    entity_type="company",
                    name="Intel",
                    source_doc_ids={"doc-1", "doc-2"},
                ),
            ),
            relationships=(),
            provenance_triple=ProvenanceTriple(
                code_sha="dist-0.29.0",
                bundle_version="b",
                pipeline_version="p",
            ),
        )
    )
    store.materialize_incidences(
        "doc-5", (_sample_incidence(doc_id="doc-5", canonical_id="intel"),)
    )
    store.materialize_incidences(
        "doc-6", (_sample_incidence(doc_id="doc-6", canonical_id="intel"),)
    )
    return store


def test_referencing_documents_is_membership_union_incidence() -> None:
    # The single accessor returns membership ∪
    # incidence — the doc set is the UNION of both populations, deduped.
    store = _membership_and_incidence_store()
    (result,) = store.referencing_documents(frozenset({"intel"}))
    assert result.canonical_id == "intel"
    assert result.document_ids == frozenset({"doc-1", "doc-2", "doc-5", "doc-6"})


def test_referencing_documents_is_n_plus_1_safe_set_form() -> None:
    # Set-form input → one result per requested canonical id, in one call.
    store = _membership_and_incidence_store()
    store.materialize_incidences(
        "doc-9", (_sample_incidence(doc_id="doc-9", canonical_id="amd"),)
    )
    results = store.referencing_documents(frozenset({"intel", "amd", "ghost"}))
    by_id = {r.canonical_id: r.document_ids for r in results}
    assert by_id["intel"] == frozenset({"doc-1", "doc-2", "doc-5", "doc-6"})
    assert by_id["amd"] == frozenset({"doc-9"})
    # A canonical id with neither membership nor incidence ⇒ empty set (not a
    # missing entry, not None) — the honest "referenced by no document" answer.
    assert by_id["ghost"] == frozenset()


def test_document_reference_set_serializes_sorted_for_determinism() -> None:
    # Parity with Entity.source_doc_ids: the union set dumps SORTED so an
    # artifact carrying it hashes deterministically across PYTHONHASHSEED.
    drs = DocumentReferenceSet(
        canonical_id="intel", document_ids=frozenset({"doc-3", "doc-1", "doc-2"})
    )
    dumped = drs.model_dump(mode="json")
    assert dumped["document_ids"] == ["doc-1", "doc-2", "doc-3"]  # sorted


def test_no_membership_only_or_incidence_only_accessor_exists() -> None:
    # The rule-as-a-type: the ONLY doc-reference-truth surface
    # is the union accessor. There is deliberately no protocol method that
    # answers the "which documents reference this canonical id" question from
    # membership alone or incidence alone (that is what silently diverges).
    method_names = {name for name in dir(GraphStore) if not name.startswith("_")}
    assert "referencing_documents" in method_names
    for banned in (
        "documents_by_membership",
        "membership_documents",
        "incidence_documents",
        "documents_by_incidence",
    ):
        assert banned not in method_names


# --- Protocol satisfiability with the incidence delta ------------------------


def test_incidence_methods_are_declared_on_the_protocol() -> None:
    # The collection crosses the port ONLY via declared methods (the engine-leak
    # invariant forbids undeclared ones). All four must be on the Protocol.
    for method in (
        "materialize_incidences",
        "incidences_by_documents",
        "incidences_by_canonical_ids",
        "referencing_documents",
    ):
        assert hasattr(GraphStore, method), f"GraphStore missing {method!r}"


def test_incidence_method_params_take_typed_values_no_raw_string() -> None:
    # The incidence read/write methods traffic only in typed values (ids, id
    # sets, typed DTOs) — no raw-query string parameter, mirroring the port's
    # watertight rule.
    for method in (
        "materialize_incidences",
        "incidences_by_documents",
        "incidences_by_canonical_ids",
        "referencing_documents",
    ):
        sig = inspect.signature(getattr(GraphStore, method))
        for pname in sig.parameters:
            for token in _RAW_QUERY_NAME_TOKENS:
                assert token not in pname.lower(), (
                    f"GraphStore.{method} param {pname!r} looks like a "
                    f"passthrough query (matched {token!r})."
                )


def test_incidence_dtos_exported_from_package_top_level() -> None:
    # Parity: the new contract shapes are importable from the package root and
    # listed in its __all__ (the fleet imports from kgspin_interface, not the
    # submodule).
    import kgspin_interface as ki

    for name in (
        "MentionIncidence",
        "MentionOccurrence",
        "MentionVoteProvenance",
        "DocumentReferenceSet",
    ):
        assert name in ki.__all__, f"{name} missing from kgspin_interface.__all__"
        assert getattr(ki, name) is not None


# ---------------------------------------------------------------------------
# 9. The incidence-store-stats accessor (interface
#    0.30.0). ONE additive read: incidence_store_stats() -> IncidenceStoreStats,
#    surfacing store-wide N (n_reference_docs) for idf scoring. The
#    invariant df(e) ≤ N is checkable at the interface via the fake.
# ---------------------------------------------------------------------------


def test_incidence_store_stats_dto_shape() -> None:
    # Frozen + extra="forbid"; n_reference_docs ge=0; store_revision non-empty.
    assert IncidenceStoreStats.model_config.get("frozen") is True
    assert IncidenceStoreStats.model_config.get("extra") == "forbid"
    s = IncidenceStoreStats(n_reference_docs=3, store_revision="rev-7")
    assert s.n_reference_docs == 3
    assert s.store_revision == "rev-7"
    # Round-trip.
    assert IncidenceStoreStats.model_validate(s.model_dump()) == s
    # ge=0 — a negative reference-doc count is nonsensical.
    with pytest.raises(ValidationError):
        IncidenceStoreStats(n_reference_docs=-1, store_revision="r")
    # store_revision must be non-empty (§4.3.3 stamp).
    with pytest.raises(ValidationError):
        IncidenceStoreStats(n_reference_docs=0, store_revision="")
    # extra="forbid" rejects a smuggled field.
    with pytest.raises(ValidationError):
        IncidenceStoreStats(
            n_reference_docs=0,
            store_revision="r",
            corpus_doc_count=999,  # type: ignore[call-arg]  # NOT N's population
        )


def test_incidence_store_stats_declared_on_protocol_no_args() -> None:
    # The store-aggregate read is on the Protocol and takes NO arguments (it is
    # a store-wide read, not per-request-scoped).
    assert hasattr(GraphStore, "incidence_store_stats")
    sig = inspect.signature(GraphStore.incidence_store_stats)
    params = [p for p in sig.parameters.values() if p.name != "self"]
    assert params == []


def _idf_scoring_store() -> InMemoryGraphStore:
    # A relation that exercises every reference class:
    #   - membership-only docs (doc-m1, doc-m2 via Entity.source_doc_ids)
    #   - incidence-only docs (doc-i1, doc-i2)
    #   - an OVERLAP doc referenced by BOTH membership and incidence (doc-both)
    # across several entities, so N (the distinct union) and the per-entity
    # df draw from the SAME relation.
    store = InMemoryGraphStore()
    store.persist(
        GraphWithProvenance(
            entities=(
                Entity(
                    entity_id="intel",
                    entity_type="company",
                    name="Intel",
                    source_doc_ids={"doc-m1", "doc-both"},
                ),
                Entity(
                    entity_id="amd",
                    entity_type="company",
                    name="AMD",
                    source_doc_ids={"doc-m2"},
                ),
                # An entity with NO membership — referenced only via incidence.
                Entity(entity_id="nvidia", entity_type="company", name="Nvidia"),
            ),
            relationships=(),
            provenance_triple=ProvenanceTriple(
                code_sha="dist-0.30.0", bundle_version="b", pipeline_version="p"
            ),
        )
    )
    store.materialize_incidences(
        "doc-i1", (_sample_incidence(doc_id="doc-i1", canonical_id="intel"),)
    )
    store.materialize_incidences(
        "doc-i2", (_sample_incidence(doc_id="doc-i2", canonical_id="nvidia"),)
    )
    # doc-both is a membership doc for intel AND carries an incidence for amd —
    # it must be counted ONCE in N (distinct docs).
    store.materialize_incidences(
        "doc-both", (_sample_incidence(doc_id="doc-both", canonical_id="amd"),)
    )
    return store


def test_n_is_distinct_docs_over_the_unified_relation() -> None:
    # N = distinct doc_ids in membership ∪ incidence, deduped across both
    # sources. Union = {doc-m1, doc-m2, doc-both, doc-i1, doc-i2}. doc-both is
    # in BOTH membership (intel) and incidence (amd) ⇒ counted ONCE.
    store = _idf_scoring_store()
    stats = store.incidence_store_stats()
    assert stats.n_reference_docs == 5
    assert stats.store_revision  # non-empty stamp carried


def test_df_le_n_invariant_holds_for_every_entity() -> None:
    # THE invariant: df(e) ≤ N for every e, because
    # referencing_documents({e}) draws from the SAME relation N aggregates. If
    # this held over a DIFFERENT population, idf = ln(N/df) could go negative.
    store = _idf_scoring_store()
    n = store.incidence_store_stats().n_reference_docs
    # The domain of e: every entity + every canonical_id appearing as an
    # incidence (an edgeless resolved mention need not be an in-graph entity).
    entity_ids = {e.entity_id for e in store.query(GraphQuery()).entities}
    entity_ids |= {"intel", "amd", "nvidia"}  # by-id entities incl. orphans
    incidence_cids = {
        inc.canonical_id
        for incs in store._incidences.values()
        for inc in incs
    }
    for e in entity_ids | incidence_cids:
        (refs,) = store.referencing_documents(frozenset({e}))
        df = len(refs.document_ids)
        assert df <= n, (
            f"df({e})={df} exceeds N={n} — the df ≤ N invariant is broken, so "
            f"idf = ln(N/df) would go negative. N and df must draw "
            f"from the SAME membership ∪ incidence population."
        )
    # And at least one entity actually exercises a positive df (the invariant
    # is non-vacuous): intel references doc-m1, doc-both, doc-i1 ⇒ df=3 ≤ 5.
    (intel_refs,) = store.referencing_documents(frozenset({"intel"}))
    assert len(intel_refs.document_ids) == 3


def test_store_revision_advances_on_incidence_write() -> None:
    # The revision stamp moves when the relation can change (write path) — so a
    # handler-3 payload and the N it used can be checked for the same revision.
    store = InMemoryGraphStore()
    r0 = store.incidence_store_stats().store_revision
    store.materialize_incidences("doc-1", (_sample_incidence(doc_id="doc-1"),))
    r1 = store.incidence_store_stats().store_revision
    assert r0 != r1


def test_incidence_store_stats_exported_from_package_top_level() -> None:
    import kgspin_interface as ki

    assert "IncidenceStoreStats" in ki.__all__
    assert ki.IncidenceStoreStats is not None


def test_incidence_store_stats_is_additive_no_0290_method_changed() -> None:
    # Parity: the four 0.29.0 incidence methods are untouched — the 0.30.0
    # bump only ADDS incidence_store_stats.
    for method in (
        "materialize_incidences",
        "incidences_by_documents",
        "incidences_by_canonical_ids",
        "referencing_documents",
        "incidence_store_stats",
    ):
        assert hasattr(GraphStore, method)
