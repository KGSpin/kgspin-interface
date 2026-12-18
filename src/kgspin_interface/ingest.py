"""World ingest: the contract between an extract and the store.

Every write into the world store goes through the storage
adapter, behind **ingest APIs**. A consumer (the demo today, an API or MCP server tomorrow)
builds an :class:`IngestRequest` and calls ``ingest_extract``. It holds no write logic. **World
always equals the extracts**: nothing between the :class:`ExtractDocument` and the store changes
the data. Display shaping is done at query time, by views, and never at write time.

This module declares the request, the result, the typed refusals and the two payloads (one
document's extract, one master-data set). The adapter implements :class:`IngestStore`.
:class:`~kgspin_interface.testing.InMemoryIngest` is the fake, and it refuses exactly what the
adapter refuses: both run :data:`~kgspin_interface.testing.INGEST_REFUSAL_CASES`.

## Refuse when unsure

An ingest that cannot confirm a write is safe raises :class:`IngestRefused` with one
:class:`IngestRefusalReason`. The caller re-queues the document. **There is no legacy write path
to fall back to**: a refusal is a queue event, never a silent downgrade. The store counts
refusals by reason (``IngestStore.ingest_refusals``) so that a mass refusal surfaces within
minutes rather than as a growing queue.

## Protection is a property of the data model

A target is *protected* (never cascaded, never swept, never collected) when its **kind** is
registered as protected in the store's kind registry. The kind of an entity is its
:data:`KIND_FIELD` (``master_type``). :func:`is_protected` is the one predicate, and the adapter,
the binder and the fake all use it. Callers no longer pass field names
(``ProtectedTargets(fields_present=…)`` is retired for ingest). A target whose kind has no
registry entry cannot be judged: :func:`is_protected` refuses with ``kind_unregistered`` rather
than guess.

## Sidecar kinds come from this contract

Each payload kind that an ingest writes beside the store is declared here, on the model that
carries it (:data:`SIDECAR_KIND` on a model, or ``json_schema_extra={"sidecar_kind": …}`` on a
field), together with its role:

- ``source``: a replay reads it, so the file is never collected;
- ``derived``: ingest writes it and rows name it, so it may be collected only when no row names it.

:func:`sidecar_kinds` derives the full map by walking the models. Nobody enumerates the kinds by
hand. A sidecar GC that finds a kind on disk which is missing from this map refuses to run.

Engine-free and domain-agnostic, like ``source_links.py``: no engine token, no instance name,
no class vocabulary.
"""

from __future__ import annotations

import enum
import re
import typing
from collections.abc import Mapping, Sequence
from typing import Any, ClassVar, Literal, Protocol, runtime_checkable

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    ValidationError,
    field_validator,
    model_serializer,
    model_validator,
)

from kgspin_interface.exceptions import KGSpinInterfaceError, UnknownFormatVersion
from kgspin_interface.graph_store import Entity, RelationshipDetail
from kgspin_interface.hashing import sha256_hex
from kgspin_interface.master_binding import BindingState, MasterBinding, provisional_id
from kgspin_interface.master_growth import (
    GrowthDecision,
    GrowthStep,
    MasterGrowth,
    MasterStateRef,
)
from kgspin_interface.provenance import (
    PROVENANCE_UNRESOLVABLE_PREFIX,
    ProvenanceTriple,
    check_master_version,
    master_version_problem,
)
from kgspin_interface.source_links import LinkDecision, LinkScope, PayloadRef

# ---------------------------------------------------------------------------
# Versions, kinds, roles
# ---------------------------------------------------------------------------

_SHA256_HEX = re.compile(r"[0-9a-f]{64}")

INGEST_CONTRACT_VERSION = 1
"""The highest :attr:`ExtractDocument.schema_version` / :attr:`MasterSet.schema_version` this
reader knows. A higher one is refused with ``contract_version_unknown``."""

KIND_FIELD = "master_type"
"""The column of a stored target that carries its kind. Extracted entities
leave it unset: they have no kind and are never protected. A master's kind is its set's
:attr:`MasterSet.kind`."""

SidecarRole = Literal["source", "derived"]
SIDECAR_ROLES: tuple[str, ...] = typing.get_args(SidecarRole)


class IngestRefusalReason(enum.StrEnum):
    """Why an ingest refused. Each refusal is re-queued by the caller."""

    MIGRATION_STATE_UNREADABLE = "migration_state_unreadable"
    """The destination's migration state could not be read."""
    MIGRATION_PARTIAL = "migration_partial"
    """The destination is not fully migrated, or its counters were never initialised."""
    GUARD_UNRESOLVABLE = "guard_unresolvable"
    """The destination's data model holds no kind registry, so protection cannot be resolved."""
    KIND_UNREGISTERED = "kind_unregistered"
    """A target carries a kind the registry does not know: protection cannot be judged."""
    CHUNK_MAP_MISMATCH = "chunk_map_mismatch"
    """The extract's chunk map disagrees with the recomputation, or with its own fingerprint."""
    CHUNK_MAP_ABSENT = "chunk_map_absent"
    """The extract has no chunk map, and none can be recomputed (no text, or no chunker)."""
    PROVENANCE_MISSING = "provenance_missing"
    """The provenance triple is missing, or one of its identities is unresolved (unhashed)."""
    CONTRACT_VERSION_UNKNOWN = "contract_version_unknown"
    """The payload's schema version is newer than this reader knows."""
    CONTRACT_VIOLATION = "contract_violation"
    """The payload breaks the contract: invalid shape, a dangling reference, a scope or
    destination that does not match."""
    BINDER_UNAVAILABLE = "binder_unavailable"
    """0.56.0: :attr:`IngestRequest.bind_master_version` is set but the binder could not be run
    (no binder hook configured, or the binder program failed). Nothing is written: binding fails
    loud and never persists a document unbound."""
    BINDER_VERSION_MISMATCH = "binder_version_mismatch"
    """0.56.0: the binder's reported master version, or the ``master_version`` of any
    ingest-time binding, differs from :attr:`IngestRequest.bind_master_version`
    (:func:`ingest_binding_conflict`)."""
    NO_INGEST_RECORD = "no_ingest_record"
    """0.56.0: a re-bind targets a document with no stored ingest record (it was last written by
    a plain replace, or its extract is not stored). The store never falls back to re-extracting."""


INGEST_REFUSAL_REASONS: tuple[str, ...] = tuple(r.value for r in IngestRefusalReason)


class IngestRefused(KGSpinInterfaceError):
    """An ingest refused to write. Nothing was written; the caller re-queues.

    ``reason`` is the typed :class:`IngestRefusalReason`, ``doc_id`` the document (``None`` for a
    master set), ``detail`` a human-readable message (never credentials, never payload bodies).
    """

    def __init__(self, reason: IngestRefusalReason | str, detail: str, *,
                 doc_id: str | None = None) -> None:
        self.reason = IngestRefusalReason(reason)
        self.detail = detail
        self.doc_id = doc_id
        where = f" ({doc_id})" if doc_id else ""
        super().__init__(f"ingest refused{where}: {self.reason.value}: {detail}")

    def __reduce__(self):  # type: ignore[no-untyped-def]
        return (_rebuild_refused, (self.reason.value, self.detail, self.doc_id))


def _rebuild_refused(reason: str, detail: str, doc_id: str | None) -> IngestRefused:
    return IngestRefused(reason, detail, doc_id=doc_id)


class BindingUnresolvable(KGSpinInterfaceError):
    """``bindings_for_masters`` met a ``master_binding`` link whose binding record names no bound
    entity (a payload written before the ingest API, e.g. world's B0 bindings before MIG-001).
    The read refuses rather than guess the entity from spans. ``link_ids`` are the bind links."""

    def __init__(self, link_ids: Sequence[str]) -> None:
        self.link_ids = tuple(link_ids)
        first = self.link_ids[0] if self.link_ids else "-"
        super().__init__(f"{len(self.link_ids)} bind link(s) name no bound entity in their "
                         f"binding record (first: {first})")

    def __reduce__(self):  # type: ignore[no-untyped-def]
        return (BindingUnresolvable, (self.link_ids,))


def _sidecar(kind: str, role: SidecarRole) -> dict[str, str]:
    return {"sidecar_kind": kind, "sidecar_role": role}


# ---------------------------------------------------------------------------
# The chunk map
# ---------------------------------------------------------------------------


def chunk_map_fingerprint(chunker_fp: str, text_digest: str,
                          spans: tuple[tuple[int, int], ...]) -> str:
    """The fingerprint of one document's chunk map: ``sha256_hex`` of the canonical JSON object
    ``{"chunker_fp", "spans", "text_digest"}`` (``spans`` as ``[[start, end], …]``). Core
    emits it, and the store checks it against the chunk rows it writes."""
    return sha256_hex({"chunker_fp": chunker_fp, "spans": [list(s) for s in spans],
                       "text_digest": text_digest})


class ChunkMap(BaseModel):
    """One document's chunk plan: the chunker's fingerprint, the digest of the text it cut, and
    the ``[start, end)`` spans, in order. ``fingerprint`` must equal :func:`chunk_map_fingerprint`
    of the other three (a map that disagrees with itself is refused on read)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    chunker_fp: str = Field(min_length=1)
    text_digest: str = Field(min_length=1, description="Bare sha256 hex of the prepared text.")
    spans: tuple[tuple[int, int], ...]
    fingerprint: str = Field(min_length=1)

    @model_validator(mode="after")
    def _check(self) -> ChunkMap:
        for start, end in self.spans:
            if start < 0 or end < start:
                raise ValueError(f"ChunkMap span [{start}, {end}) is not a valid span")
        want = chunk_map_fingerprint(self.chunker_fp, self.text_digest, self.spans)
        if self.fingerprint != want:
            raise ValueError("ChunkMap.fingerprint does not match its chunker_fp, text_digest "
                             "and spans")
        return self

    @classmethod
    def of(cls, chunker_fp: str, text_digest: str,
           spans: typing.Iterable[tuple[int, int]]) -> ChunkMap:
        cut = tuple((int(a), int(b)) for a, b in spans)
        return cls(chunker_fp=chunker_fp, text_digest=text_digest, spans=cut,
                   fingerprint=chunk_map_fingerprint(chunker_fp, text_digest, cut))


# ---------------------------------------------------------------------------
# The extract
# ---------------------------------------------------------------------------


class DecisionRecord(BaseModel):
    """The ledger decision that admitted one relationship: the summary the evidence link
    carries, and the full record (event content + reads) written beside the store."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    decision: LinkDecision
    payload: dict[str, Any] | None = Field(
        default=None, json_schema_extra=_sidecar("decision-record", "derived"),
        description="The full decision record; written to the sidecar tier, named by the link.")


class BindingRecord(BaseModel):
    """One master-binding decision, made either by core at extract time
    (carried in :attr:`ExtractDocument.bindings`) or, 0.56.0, at ingest time by the store running
    core's binder program against :attr:`IngestRequest.bind_master_version`.

    A ``bound`` binding of record becomes an evidence link from the document to the master, at
    the mention span when one is given. It never rewrites the extracted entity. Other states are
    kept in the record and add no link. Under an ingest-time binding the extract's own bindings
    are kept as ``extract_binding`` provenance (:data:`BindingRole`) and are never linked.

    ``ledger_event_id`` is core's ``event_id()`` of the bind event in both cases: the event core
    emitted at extract time, or the one core's binder program emitted at ingest. There is one
    event-id concept.

    ``growth_decision`` (0.58.0; format 2 in 0.60.0): the binder's
    :class:`~kgspin_interface.master_growth.GrowthDecision` for a *due* entity under
    :attr:`IngestRequest.master_growth` ``on`` (an entity of a ``grow`` or ``snap_only`` type the
    curated ladder left unbound, whichever growth step fired). Core's binder decides; the
    candidate source searches and stores. It agrees with ``binding``
    (:func:`growth_decision_binding_conflict`). Written to the sidecar tier; omitted from the
    dump while ``None``, so a 0.57.x record re-dumps byte-equal."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ledger_event_id: str = Field(min_length=1)
    binding: MasterBinding = Field(json_schema_extra=_sidecar("master_binding", "derived"))
    char_start: int | None = Field(default=None, ge=0)
    char_end: int | None = Field(default=None, ge=0)
    growth_decision: GrowthDecision | None = Field(
        default=None, json_schema_extra=_sidecar("growth-decision", "derived"),
        description="0.58.0: the growth decision behind an ingest-time binding of a due entity "
        "(format 2 since 0.60.0). Omitted from the dump while None.")

    @model_validator(mode="after")
    def _span(self) -> BindingRecord:
        if (self.char_start is None) != (self.char_end is None):
            raise ValueError("BindingRecord needs both char_start and char_end, or neither")
        if self.char_start is not None and self.char_end < self.char_start:  # type: ignore[operator]
            raise ValueError("BindingRecord char_end must be >= char_start")
        if self.growth_decision is not None:
            conflict = growth_decision_binding_conflict(self.growth_decision, self.binding)
            if conflict:
                raise ValueError(f"BindingRecord.growth_decision: {conflict}")
        return self

    # No return annotation on purpose (see EvidenceProvenance in graph_store).
    @model_serializer(mode="wrap")
    def _omit_unset_growth_decision(self, handler: SerializerFunctionWrapHandler):  # type: ignore[no-untyped-def]
        """0.58.0: an unset growth decision is absent from the dump, never null."""
        data = handler(self)
        if isinstance(data, dict) and data.get("growth_decision", "") is None:
            del data["growth_decision"]
        return data


def growth_decision_binding_conflict(decision: GrowthDecision,
                                     binding: MasterBinding) -> str | None:
    """Why a growth decision disagrees with the binding it stands behind, or ``None`` (0.58.0).

    The state is the same; a bound binding names the decision's ``resulting_id`` as its master
    and the step's rule (``exact_alias`` / ``fuzzy_alias`` / ``grown_entity``); an unbound
    binding's provisional key gives the decision's ``resulting_id``; and the binding's
    ``master_version`` is the decision's base snapshot (growth never moves it)."""
    if decision.state != binding.state:
        return f"decision state {decision.state!r} != binding state {binding.state!r}"
    if binding.master_id is not None:
        if binding.master_id != decision.resulting_id:
            return (f"binding master {binding.master_id!r} != decision resulting_id "
                    f"{decision.resulting_id!r}")
        if binding.rule != decision.rule:
            return f"binding rule {binding.rule!r} != the step's rule {decision.rule!r}"
    elif binding.provisional is not None:
        want = provisional_id(decision.entity_type, binding.provisional)
        if want != decision.resulting_id:
            return (f"binding provisional id {want!r} != decision resulting_id "
                    f"{decision.resulting_id!r}")
    if binding.master_version != decision.master_before.snapshot_id:
        return (f"binding master_version {binding.master_version!r} != the decision's base "
                f"snapshot {decision.master_before.snapshot_id!r}")
    return None


class ExtractDocument(BaseModel):
    """What one document's extract must carry to be ingested.

    The integration contract between core (the producer) and the store. Versioned by
    ``schema_version``; a version above :data:`INGEST_CONTRACT_VERSION` is refused.

    - ``provenance_triple``: the scope the extract was produced under. Optional here
      only so that a missing one is refused with ``provenance_missing`` rather than as a shape
      error.
    - ``text`` + ``chunk_map``: the prepared text, and core's chunk map when core supplies
      one; otherwise the store recomputes the map from ``text``. When both exist they must
      agree.
    - ``entities`` / ``relationships``: the typed graph, exactly as extracted. Every relationship
      endpoint names an entity of this document.
    - ``decisions``: keyed by ledger event id (= the relationship's
      ``rule_provenance.event_id``). ``bindings``: keyed by the extracted entity id.
    - ``master_version`` (0.54.0): the MasterSnapshot id the extract ran
      against, the quadruple's fourth axis beside ``provenance_triple``. Every binding's
      ``master_version`` must equal it (the master-version rule;
      :func:`master_version_conflict`).
      Omitted from the dump while ``None``.
    - ``bindings`` are the bindings core made at extract time. 0.56.0: when the request sets
      :attr:`IngestRequest.bind_master_version`, the store binds at ingest instead; these
      extract bindings are then kept as ``extract_binding`` row provenance, never linked and
      never merged, and the document (the source sidecar) is not rewritten. The master-version
      rule above still holds on them.

    The whole document is written to the sidecar tier as the replay source.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    SIDECAR_KIND: ClassVar[str] = "extract-document"
    SIDECAR_ROLE: ClassVar[SidecarRole] = "source"

    schema_version: int = Field(default=INGEST_CONTRACT_VERSION, ge=1)
    doc_id: str = Field(min_length=1)
    provenance_triple: ProvenanceTriple | None = None
    text: str | None = Field(default=None,
                             json_schema_extra=_sidecar("document-text", "derived"))
    chunk_map: ChunkMap | None = None
    entities: tuple[Entity, ...] = ()
    relationships: tuple[RelationshipDetail, ...] = ()
    decisions: dict[str, DecisionRecord] = Field(default_factory=dict)
    bindings: dict[str, BindingRecord] = Field(default_factory=dict)
    master_version: str | None = Field(
        default=None,
        description="The MasterSnapshot id (64 lowercase hex) the extract ran against; never "
        "@current. None = no master layer; omitted from the dump while None.")

    @field_validator("schema_version", mode="before")
    @classmethod
    def _gate_version(cls, value: Any) -> Any:
        if isinstance(value, int) and not isinstance(value, bool) and value > INGEST_CONTRACT_VERSION:
            raise UnknownFormatVersion(value, INGEST_CONTRACT_VERSION)
        return value

    @field_validator("master_version")
    @classmethod
    def _check_master_version(cls, value: str | None) -> str | None:
        return check_master_version(value)

    # No return annotation on purpose (see EvidenceProvenance in graph_store).
    @model_serializer(mode="wrap")
    def _omit_unset_master_version(self, handler: SerializerFunctionWrapHandler):  # type: ignore[no-untyped-def]
        """0.54.0: an unset master version is absent from the dump, never null."""
        data = handler(self)
        if isinstance(data, dict) and data.get("master_version", "") is None:
            del data["master_version"]
        return data

    @model_validator(mode="after")
    def _references(self) -> ExtractDocument:
        if not self.doc_id.strip():
            raise ValueError("ExtractDocument.doc_id must be non-blank")
        ids = [e.entity_id for e in self.entities]
        if len(set(ids)) != len(ids):
            raise ValueError("ExtractDocument repeats an entity id")
        rel_ids = [r.rel_id for r in self.relationships]
        if len(set(rel_ids)) != len(rel_ids):
            raise ValueError("ExtractDocument repeats a relationship id")
        known = set(ids)
        for r in self.relationships:
            for end in (r.subject_id, r.object_id):
                if end not in known:
                    raise ValueError(f"relationship {r.rel_id!r} names {end!r}, which is not an "
                                     "entity of this document")
        for event, record in self.decisions.items():
            if record.decision.ledger_event_id != event:
                raise ValueError(f"decisions[{event!r}] carries ledger_event_id "
                                 f"{record.decision.ledger_event_id!r}")
        for eid in self.bindings:
            if eid not in known:
                raise ValueError(f"bindings[{eid!r}] names no entity of this document")
        conflict = master_version_conflict(self)
        if conflict:
            raise ValueError(conflict)
        return self


class MasterSet(BaseModel):
    """One master-data set, loaded as protected targets of one ``kind``.

    Every entity carries ``master_type == kind``. ``source`` is the triple of the set's producer.
    **No master data about individuals**; this is the caller's rule, and the store cannot
    tell. The set is written to the sidecar tier as its replay source."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    SIDECAR_KIND: ClassVar[str] = "master-set"
    SIDECAR_ROLE: ClassVar[SidecarRole] = "source"

    schema_version: int = Field(default=INGEST_CONTRACT_VERSION, ge=1)
    kind: str = Field(min_length=1)
    source: ProvenanceTriple
    is_protected: bool = True
    entities: tuple[Entity, ...] = ()

    @field_validator("schema_version", mode="before")
    @classmethod
    def _gate_version(cls, value: Any) -> Any:
        if isinstance(value, int) and not isinstance(value, bool) and value > INGEST_CONTRACT_VERSION:
            raise UnknownFormatVersion(value, INGEST_CONTRACT_VERSION)
        return value

    @model_validator(mode="after")
    def _kinds(self) -> MasterSet:
        if not self.kind.strip():
            raise ValueError("MasterSet.kind must be non-blank")
        ids = [e.entity_id for e in self.entities]
        if len(set(ids)) != len(ids):
            raise ValueError("MasterSet repeats an entity id")
        for e in self.entities:
            if e.master_type != self.kind:
                raise ValueError(f"MasterSet entity {e.entity_id!r} has master_type "
                                 f"{e.master_type!r}, not the set's kind {self.kind!r}")
        return self


# ---------------------------------------------------------------------------
# Request and results
# ---------------------------------------------------------------------------


class IngestRequest(BaseModel):
    """``ingest_extract(source, destination, scope)`` as one value.

    ``destination`` is the store's ``namespace/database`` label (:attr:`IngestStore.destination`).
    A request for another destination is refused, so a store never writes a database it was not
    asked to write. ``scope`` is the caller's ``(pipeline, family)``; its pipeline must be the
    document triple's ``pipeline_version``.

    ``bind_master_version`` (0.56.0) is the MasterSnapshot id the store
    binds the document against **at ingest**, by running core's binder program. It is an
    explicit 64-lowercase-hex id: ``@current``, pointers and truncated or uppercase digests are
    refused (``contract_violation``; resolving ``@current`` is the caller's job). ``None`` (the
    default, omitted from the dump) means no ingest-time binding: the extract's own
    ``bindings`` are linked, as before 0.56.0.

    The basis rule (ingest-time binding wins): with ``bind_master_version`` set, the
    ingest-time bindings are the bindings of record and the only ones linked. The extract's
    own ``bindings`` are accepted, kept as ``extract_binding`` provenance, never linked, and
    the extract is not rewritten. Every ingest-time binding must name this version
    (:func:`ingest_binding_conflict`; ``binder_version_mismatch``).

    ``master_growth`` (0.58.0): ``on`` runs the binder's growth step for the types whose
    growth mode (0.60.0, :class:`~kgspin_interface.master_growth.MasterGrowthSettings`) is
    ``grow`` or ``snap_only``; valid only with
    ``bind_master_version`` set (else ``contract_violation``). ``None`` (omitted from the dump)
    and ``off`` mean no growth; a frozen reload is ``off``. Under growth every binding still
    names ``bind_master_version`` (the base snapshot); the moved state is
    :attr:`IngestResult.master_after`, never a moving snapshot id."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    document: ExtractDocument
    destination: str = Field(min_length=1)
    scope: LinkScope
    bind_master_version: str | None = Field(
        default=None,
        description="0.56.0: the MasterSnapshot id (64 lowercase hex) the store binds against at "
        "ingest; never @current. None = no ingest-time binding; omitted from the dump while None.")
    master_growth: MasterGrowth | None = Field(
        default=None,
        description="0.58.0: 'on' runs the growth step for grow / snap_only types; needs "
        "bind_master_version. None = off; omitted from the dump while None.")

    @field_validator("bind_master_version")
    @classmethod
    def _check_bind_master_version(cls, value: str | None) -> str | None:
        return check_master_version(value)

    @model_validator(mode="after")
    def _growth_needs_binding(self) -> IngestRequest:
        problem = master_growth_problem(self)
        if problem:
            raise ValueError(problem)
        return self

    @property
    def growth_on(self) -> bool:
        """0.58.0: True when this ingest grows masters."""
        return self.master_growth == "on"

    # No return annotation on purpose (see EvidenceProvenance in graph_store).
    @model_serializer(mode="wrap")
    def _omit_unset_bind_master_version(self, handler: SerializerFunctionWrapHandler):  # type: ignore[no-untyped-def]
        """0.56.0: an unset binding snapshot is absent from the dump, never null (0.58.0: and
        an unset ``master_growth``)."""
        data = handler(self)
        if isinstance(data, dict):
            for key in ("bind_master_version", "master_growth"):
                if data.get(key, "") is None:
                    del data[key]
        return data


def master_growth_problem(request: Any) -> str | None:
    """0.58.0: why a request's ``master_growth`` is invalid, or ``None``: ``on`` needs
    ``bind_master_version`` (growth happens only in an ingest-time binding)."""
    growth = getattr(request, "master_growth", None)
    if growth not in (None, "off", "on"):
        return f"IngestRequest.master_growth {growth!r} is not one of None, 'off', 'on'"
    if growth == "on" and getattr(request, "bind_master_version", None) is None:
        return ("IngestRequest.master_growth 'on' needs bind_master_version: masters grow only "
                "in an ingest-time binding")
    return None


ChunkMapBasis = Literal["recomputed", "emitted"]

BindingBasis = Literal["none", "extract", "ingest"]
"""0.56.0: where an ingest's bindings of record came from. ``ingest``: the store bound at ingest
(:attr:`IngestRequest.bind_master_version` was set). ``extract``: the extract's own bindings
were linked. ``none``: there were no bindings."""
BINDING_BASES: tuple[str, ...] = typing.get_args(BindingBasis)

BindingRole = Literal["linked", "extract_binding"]
"""0.56.0: the role of a binding counted in :attr:`IngestResult.bindings_by_state`.
``linked``: a binding of record, which produced links (under basis ``ingest`` the ingest-time
bindings; under basis ``extract`` the extract's). ``extract_binding``: an extract-carried
binding retained as row provenance under an ingest-time binding, never linked (basis
``ingest`` only)."""
BINDING_ROLES: tuple[str, ...] = typing.get_args(BindingRole)


class IngestResult(BaseModel):
    """What one ``ingest_extract`` did. An identical second ingest writes the same rows and
    deletes nothing (``links_removed == 0``, ``targets_deleted == 0``).

    0.56.0 binding fields, each omitted from the dump while unset, so a 0.55.x result re-dumps
    byte-equal:

    - ``binding_basis``: :data:`BindingBasis`. ``None`` on a result written before 0.56.0; read
      :attr:`effective_binding_basis` for the derived value.
    - ``bound_with``: the MasterSnapshot id the ingest bound with; set iff the basis is
      ``ingest``.
    - ``bindings_by_state``: ``{role: {state: count}}`` keyed by :data:`BindingRole`, then by
      :data:`~kgspin_interface.master_binding.BindingState`. ``extract_binding`` appears only
      under basis ``ingest``; basis ``none`` has an empty map.

    0.57.0, omitted while unset as well, so a 0.56.x result re-dumps byte-equal:

    - ``binding_service_hash``: the SHA-256 (64 lowercase hex) of the snapshot's
      ``binding-service.json`` the binder ran with, qualifying ``bound_with``. It may be set
      only beside ``bound_with``; ``None`` = the binder reported none (a snapshot without the
      file, or a pre-0.57 result).

    0.58.0, omitted while unset, so a 0.57.x result re-dumps byte-equal; both set
    together, only beside ``binding_basis == 'ingest'`` under ``master_growth`` ``on``:

    - ``growth_by_step``: the document's growth decisions counted by
      :data:`~kgspin_interface.master_growth.GrowthStep`.
    - ``master_after``: the :class:`~kgspin_interface.master_growth.MasterStateRef` after this
      document (base snapshot = ``bound_with``; growth-log position and head).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    doc_id: str
    links_written: int = Field(ge=0)
    links_deleted: int = Field(ge=0, description="Links of the scope read before the write.")
    links_removed: int = Field(ge=0, description="Of those, the ones not re-written.")
    chunks_written: int = Field(ge=0)
    chunks_deleted: int = Field(ge=0)
    targets_deleted: int = Field(ge=0)
    attempts: int = Field(ge=1)
    chunk_map_basis: ChunkMapBasis
    chunk_map_fingerprint: str
    admit_mention_only: bool = Field(
        description="The DECLARED admission filter the ingest ran under: when "
        "False, entities no relationship names are not written. World equals the extracts under "
        "this declared setting, and the world-against-extract reconciliation applies the same "
        "filter on both sides.")
    entities_not_admitted: int = Field(
        ge=0, description="Entities of the extract the declared filter left out (0 when admitting).")
    input_ref: PayloadRef | None = Field(
        default=None, json_schema_extra=_sidecar("replace-input", "source"),
        description="The replace input the store journaled (the replay record).")
    binding_basis: BindingBasis | None = Field(
        default=None,
        description="0.56.0: where the bindings of record came from (ingest / extract / none). "
        "None on a pre-0.56 result; omitted from the dump while None.")
    bound_with: str | None = Field(
        default=None,
        description="0.56.0: the MasterSnapshot id the ingest bound with; set iff "
        "binding_basis == 'ingest'. Omitted from the dump while None.")
    bindings_by_state: dict[BindingRole, dict[BindingState, int]] = Field(
        default_factory=dict,
        description="0.56.0: binding counts by role (linked / extract_binding), then by state. "
        "Omitted from the dump while empty.")

    binding_service_hash: str | None = Field(
        default=None,
        description="0.57.0: SHA-256 (64 lowercase hex) of the binding-service.json the "
        "ingest-time binder ran with; qualifies bound_with and is set only beside it. Omitted "
        "from the dump while None.")
    growth_by_step: dict[GrowthStep, int] | None = Field(
        default=None,
        description="0.58.0: growth decisions by step; set with master_after, only under an "
        "ingest-time binding with growth on. Omitted from the dump while None.")
    master_after: MasterStateRef | None = Field(
        default=None,
        description="0.58.0: the master state after this document (base = bound_with). Omitted "
        "from the dump while None.")

    _OMIT_WHEN_UNSET: ClassVar[tuple[str, ...]] = (
        "binding_basis", "bound_with", "bindings_by_state", "binding_service_hash",
        "growth_by_step", "master_after")

    @field_validator("binding_service_hash")
    @classmethod
    def _check_binding_service_hash(cls, value: str | None) -> str | None:
        if value is not None and not _SHA256_HEX.fullmatch(value):
            raise ValueError("IngestResult.binding_service_hash must be 64 lowercase hex "
                             f"(a SHA-256); got {value!r}")
        return value

    @field_validator("bound_with")
    @classmethod
    def _check_bound_with(cls, value: str | None) -> str | None:
        return check_master_version(value)

    @field_validator("bindings_by_state")
    @classmethod
    def _check_counts(cls, value: dict[str, dict[str, int]]) -> dict[str, dict[str, int]]:
        for role, counts in value.items():
            for state, n in counts.items():
                if n < 0:
                    raise ValueError(f"bindings_by_state[{role!r}][{state!r}] is negative ({n})")
        return value

    @model_validator(mode="after")
    def _binding_consistency(self) -> IngestResult:
        basis = self.binding_basis
        if (basis == "ingest") != (self.bound_with is not None):
            raise ValueError("IngestResult.bound_with is set iff binding_basis == 'ingest' "
                             f"(basis {basis!r}, bound_with {self.bound_with!r})")
        if "extract_binding" in self.bindings_by_state and basis != "ingest":
            raise ValueError("IngestResult.bindings_by_state['extract_binding'] requires "
                             f"binding_basis 'ingest' (basis {basis!r})")
        if self.binding_service_hash is not None and self.bound_with is None:
            raise ValueError("IngestResult.binding_service_hash is set only beside bound_with "
                             f"(basis {basis!r})")
        if basis == "none" and self.bindings_by_state:
            raise ValueError("IngestResult.binding_basis 'none' requires an empty "
                             "bindings_by_state")
        if (self.growth_by_step is None) != (self.master_after is None):
            raise ValueError("IngestResult.growth_by_step and master_after are set together")
        if self.master_after is not None:
            if basis != "ingest":
                raise ValueError("IngestResult growth fields need binding_basis 'ingest' "
                                 f"(basis {basis!r})")
            if self.master_after.snapshot_id != self.bound_with:
                raise ValueError(f"IngestResult.master_after names base snapshot "
                                 f"{self.master_after.snapshot_id!r}, not bound_with "
                                 f"{self.bound_with!r}")
        for step, n in (self.growth_by_step or {}).items():
            if n < 0:
                raise ValueError(f"growth_by_step[{step!r}] is negative ({n})")
        return self

    # No return annotation on purpose (see EvidenceProvenance in graph_store).
    @model_serializer(mode="wrap")
    def _omit_unset_binding_fields(self, handler: SerializerFunctionWrapHandler):  # type: ignore[no-untyped-def]
        """0.56.0: the binding fields are absent from the dump while None or empty, never null."""
        data = handler(self)
        if isinstance(data, dict):
            for name in self._OMIT_WHEN_UNSET:
                if name in data and data[name] in (None, {}):
                    del data[name]
        return data

    @property
    def effective_binding_basis(self) -> BindingBasis:
        """The basis, derived for a pre-0.56 result: ``binding_basis`` when set; otherwise
        ``extract`` if the result counted bindings, ``none`` if not."""
        if self.binding_basis is not None:
            return self.binding_basis
        return "extract" if self.bindings_by_state else "none"


class MasterIngestResult(BaseModel):
    """What one ``ingest_master`` did."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: str
    is_protected: bool
    entities_written: int = Field(ge=0)
    registry_written: bool
    input_ref: PayloadRef | None = None


class KindEntry(BaseModel):
    """One row of a store's kind registry: ``kind`` (the key), ``is_protected``, and ``source``
    (the identity of the master set that registered it)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: str = Field(min_length=1)
    is_protected: bool
    source: str = Field(min_length=1)


# ---------------------------------------------------------------------------
# The shared predicates
# ---------------------------------------------------------------------------


def kind_of(record: Mapping[str, Any] | Entity) -> str | None:
    """The kind of a stored target: its top-level :data:`KIND_FIELD`, or ``None``. A metadata key
    never makes a kind (the data model has one place for it)."""
    value = getattr(record, KIND_FIELD, None) if isinstance(record, Entity) else record.get(KIND_FIELD)
    if value is None:
        return None
    text = str(value)
    return text if text.strip() else None


def is_protected(kind: str | None, registry: Mapping[str, KindEntry | bool]) -> bool:
    """Whether a target of ``kind`` is protected, per the store's kind registry.

    ``None`` (an extracted target) is never protected. A kind the registry does not hold raises
    :class:`IngestRefused` (``kind_unregistered``): protection that cannot be judged is never
    guessed. ``registry`` maps kind to its :class:`KindEntry` (or directly to ``is_protected``)."""
    if kind is None:
        return False
    if kind not in registry:
        raise IngestRefused(IngestRefusalReason.KIND_UNREGISTERED,
                            f"kind {kind!r} has no kind_registry entry")
    entry = registry[kind]
    return entry.is_protected if isinstance(entry, KindEntry) else bool(entry)


def provenance_problem(triple: ProvenanceTriple | None) -> str | None:
    """Why a triple cannot scope a write, or ``None``: missing, or an identity left as the
    unresolvable sentinel (it was never hashed)."""
    if triple is None:
        return "the extract carries no provenance triple"
    for name in ("code_sha", "bundle_version", "pipeline_version"):
        if getattr(triple, name).startswith(PROVENANCE_UNRESOLVABLE_PREFIX):
            return f"provenance_triple.{name} is unresolved ({getattr(triple, name)!r})"
    return None


def master_version_conflict(document: ExtractDocument) -> str | None:
    """Why a document's master versions disagree, or ``None`` (0.54.0).

    The document's ``master_version`` must be a valid snapshot id (or unset), and every
    binding's ``MasterBinding.master_version`` must EQUAL it (both unset counts as equal): a
    mention → master assertion names the snapshot the document ran against, never another.
    A store refuses a conflict as ``contract_violation`` (a document built without validation
    can carry one)."""
    if document.master_version is not None:
        problem = master_version_problem(document.master_version)
        if problem:
            return f"ExtractDocument.master_version: {problem}"
    for eid, record in sorted(document.bindings.items()):
        if record.binding.master_version != document.master_version:
            return (f"bindings[{eid!r}] master_version {record.binding.master_version!r} "
                    f"differs from the document's master_version {document.master_version!r}")
    return None


def ingest_binding_conflict(request: IngestRequest,
                            bindings: Mapping[str, BindingRecord] | Sequence[BindingRecord]
                            ) -> str | None:
    """Why ingest-time bindings disagree with the request, or ``None`` (the ingest-time
    master-version rule, 0.56.0).

    Every ingest-time binding's ``MasterBinding.master_version`` must EQUAL
    :attr:`IngestRequest.bind_master_version`. Neither the document's ``master_version`` nor its
    extract-carried bindings are compared: they are the extract's own axis
    (:func:`master_version_conflict`). The store calls this after the binder returns and before
    any row is written, and refuses a conflict as ``binder_version_mismatch``. A request with no
    ``bind_master_version`` has no ingest-time bindings, so any binding offered is a conflict.

    0.58.0: the rule is unchanged under growth (every binding names the base snapshot). A
    growth decision is offered only under ``master_growth`` ``on``, and a mapping's key must be
    its decision's ``entity_id``."""
    keyed = isinstance(bindings, Mapping)
    items = (sorted(bindings.items()) if isinstance(bindings, Mapping)
             else [(str(i), b) for i, b in enumerate(bindings)])
    want = request.bind_master_version
    if want is None:
        return ("ingest-time bindings were offered but the request sets no bind_master_version"
                if items else None)
    growth = getattr(request, "master_growth", None) == "on"
    for key, record in items:
        if record.binding.master_version != want:
            return (f"ingest-time binding [{key!r}] master_version "
                    f"{record.binding.master_version!r} differs from the request's "
                    f"bind_master_version {want!r}")
        decision = getattr(record, "growth_decision", None)
        if decision is not None:
            if not growth:
                return (f"ingest-time binding [{key!r}] carries a growth decision but the "
                        "request's master_growth is not 'on'")
            if keyed and decision.entity_id != key:
                return (f"ingest-time binding [{key!r}] carries the growth decision of entity "
                        f"{decision.entity_id!r}")
    return None


def check_request(request: IngestRequest, destination: str) -> None:
    """The store-independent refusals, in a fixed order, shared by every implementation:
    contract version, destination, provenance, scope, master version (0.54.0), binding
    snapshot (0.56.0: a ``bind_master_version`` that is not a 64-hex id, e.g. ``@current``, in
    a request built without validation). Raises :class:`IngestRefused`.

    There is no basis refusal (0.56.0): a document whose extract carries ``bindings`` is
    accepted under an ingest-time binding; the master-version rule still runs on those extract
    bindings."""
    doc = request.document
    if doc.schema_version > INGEST_CONTRACT_VERSION:
        raise IngestRefused(IngestRefusalReason.CONTRACT_VERSION_UNKNOWN,
                            f"schema_version {doc.schema_version} > {INGEST_CONTRACT_VERSION}",
                            doc_id=doc.doc_id)
    if request.destination != destination:
        raise IngestRefused(IngestRefusalReason.CONTRACT_VIOLATION,
                            f"request names destination {request.destination!r}; this store is "
                            f"{destination!r}", doc_id=doc.doc_id)
    problem = provenance_problem(doc.provenance_triple)
    if problem:
        raise IngestRefused(IngestRefusalReason.PROVENANCE_MISSING, problem, doc_id=doc.doc_id)
    assert doc.provenance_triple is not None
    if request.scope.pipeline != doc.provenance_triple.pipeline_version:
        raise IngestRefused(IngestRefusalReason.CONTRACT_VIOLATION,
                            f"scope.pipeline {request.scope.pipeline!r} is not the triple's "
                            f"pipeline_version {doc.provenance_triple.pipeline_version!r}",
                            doc_id=doc.doc_id)
    conflict = master_version_conflict(doc)
    if conflict:
        raise IngestRefused(IngestRefusalReason.CONTRACT_VIOLATION, conflict, doc_id=doc.doc_id)
    bind = getattr(request, "bind_master_version", None)
    if bind is not None:
        problem = master_version_problem(bind)
        if problem:
            raise IngestRefused(IngestRefusalReason.CONTRACT_VIOLATION,
                                f"IngestRequest.bind_master_version {bind!r}: {problem}",
                                doc_id=doc.doc_id)
    problem = master_growth_problem(request)
    if problem:
        raise IngestRefused(IngestRefusalReason.CONTRACT_VIOLATION, problem, doc_id=doc.doc_id)


def text_digest(text: str) -> str:
    """The bare sha256 hex of a prepared text (the digest a chunk map names)."""
    import hashlib

    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def resolve_chunk_map(document: ExtractDocument,
                      recomputed: ChunkMap | None) -> tuple[ChunkMap, ChunkMapBasis]:
    """The chunk map an ingest uses, or a refusal.

    ``recomputed`` is the store's own cut of ``document.text``, or ``None`` when it has
    no chunker. Both present: they must be equal, byte for byte (``chunk_map_mismatch``). Only
    the emitted map: it must name the digest of ``document.text`` and fit inside it. Neither:
    ``chunk_map_absent``."""
    emitted = document.chunk_map
    doc_id = document.doc_id
    if recomputed is not None:
        if emitted is not None and emitted.fingerprint != recomputed.fingerprint:
            raise IngestRefused(IngestRefusalReason.CHUNK_MAP_MISMATCH,
                                f"emitted chunk map {emitted.fingerprint[:12]} != recomputed "
                                f"{recomputed.fingerprint[:12]}", doc_id=doc_id)
        return recomputed, "recomputed"
    if emitted is None:
        raise IngestRefused(IngestRefusalReason.CHUNK_MAP_ABSENT,
                            "no chunk map in the extract and none recomputed (no text or no "
                            "chunker)", doc_id=doc_id)
    if document.text is None:
        raise IngestRefused(IngestRefusalReason.CHUNK_MAP_ABSENT,
                            "an emitted chunk map without the text it cut cannot be checked",
                            doc_id=doc_id)
    if emitted.text_digest != text_digest(document.text):
        raise IngestRefused(IngestRefusalReason.CHUNK_MAP_MISMATCH,
                            "the emitted chunk map names another text", doc_id=doc_id)
    if any(end > len(document.text) for _start, end in emitted.spans):
        raise IngestRefused(IngestRefusalReason.CHUNK_MAP_MISMATCH,
                            "an emitted chunk span runs past the text", doc_id=doc_id)
    return emitted, "emitted"


def load_extract_document(data: Mapping[str, Any] | str | bytes) -> ExtractDocument:
    """Validate an extract (a mapping, or its JSON) into an :class:`ExtractDocument`, mapping
    every failure to a typed :class:`IngestRefused`: a newer schema version to
    ``contract_version_unknown``, anything else to ``contract_violation``."""
    import json

    doc_id = None
    try:
        obj = json.loads(data) if isinstance(data, (str, bytes)) else data
        if isinstance(obj, Mapping):
            doc_id = obj.get("doc_id") if isinstance(obj.get("doc_id"), str) else None
        return ExtractDocument.model_validate(obj)
    except UnknownFormatVersion as exc:
        raise IngestRefused(IngestRefusalReason.CONTRACT_VERSION_UNKNOWN, str(exc),
                            doc_id=doc_id) from exc
    except (ValidationError, ValueError, TypeError) as exc:
        if isinstance(exc, ValidationError):
            for err in exc.errors():
                if isinstance(err.get("ctx", {}).get("error"), UnknownFormatVersion):
                    raise IngestRefused(IngestRefusalReason.CONTRACT_VERSION_UNKNOWN, str(exc),
                                        doc_id=doc_id) from exc
        raise IngestRefused(IngestRefusalReason.CONTRACT_VIOLATION,
                            f"{type(exc).__name__}: {str(exc)[:500]}", doc_id=doc_id) from exc


# ---------------------------------------------------------------------------
# Sidecar kinds, derived
# ---------------------------------------------------------------------------

_CONTRACT_ROOTS: tuple[type[BaseModel], ...] = ()  # set below, after every model exists


def _models_in(annotation: Any) -> typing.Iterator[type[BaseModel]]:
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        yield annotation
        return
    for arg in typing.get_args(annotation):
        yield from _models_in(arg)


def sidecar_kinds() -> dict[str, SidecarRole]:
    """Every sidecar kind the ingest contract writes, mapped to its role (``source`` /
    ``derived``), derived by walking the contract's models. A kind is declared once, where its
    payload lives. If two declarations disagree on the role, that is a contract bug and this
    raises."""
    out: dict[str, SidecarRole] = {}
    seen: set[type[BaseModel]] = set()

    def note(kind: str, role: str, where: str) -> None:
        if role not in SIDECAR_ROLES:
            raise AssertionError(f"{where}: sidecar role {role!r} is not one of {SIDECAR_ROLES}")
        if out.get(kind, role) != role:
            raise AssertionError(f"{where}: sidecar kind {kind!r} declared both "
                                 f"{out[kind]!r} and {role!r}")
        out[kind] = role  # type: ignore[assignment]

    def walk(model: type[BaseModel]) -> None:
        if model in seen:
            return
        seen.add(model)
        kind = getattr(model, "SIDECAR_KIND", None)
        if isinstance(kind, str):
            note(kind, getattr(model, "SIDECAR_ROLE", ""), model.__name__)
        for name, info in model.model_fields.items():
            extra = info.json_schema_extra
            if isinstance(extra, dict) and "sidecar_kind" in extra:
                note(str(extra["sidecar_kind"]), str(extra.get("sidecar_role")),
                     f"{model.__name__}.{name}")
            for inner in _models_in(info.annotation):
                if inner.__module__ == __name__:
                    walk(inner)

    for root in _CONTRACT_ROOTS:
        walk(root)
    return dict(sorted(out.items()))


_CONTRACT_ROOTS = (ExtractDocument, MasterSet, IngestResult, MasterIngestResult)


# ---------------------------------------------------------------------------
# The port
# ---------------------------------------------------------------------------


@runtime_checkable
class IngestStore(Protocol):
    """The ingest port. A store that implements it is the only door into
    world: a consumer resolves the store as usual (``build_graph_store``) and checks
    ``isinstance(store, IngestStore)``. It needs no adapter import."""

    @property
    def destination(self) -> str:
        """The ``namespace/database`` label this store writes."""
        ...

    def ingest_extract(self, request: IngestRequest) -> IngestResult:
        """Replay one document's extract into the destination in ONE transaction: delete the
        document's prior contribution in ``scope``, write its targets, chunks and links (and the
        binding links to masters), cascade zero-link targets, never touch a protected one.
        Idempotent. Raises :class:`IngestRefused`; nothing is written then.

        The binding links come from the bindings of record (0.56.0). Without
        ``request.bind_master_version`` they are the document's own ``bindings`` (core bound at
        extract time). With it, the store runs core's binder program against that snapshot,
        checks the result (:func:`ingest_binding_conflict`), and links only those ingest-time
        bindings; the extract's bindings are kept as ``extract_binding`` row provenance and
        never linked. The result reports ``binding_basis``, ``bound_with`` and
        ``bindings_by_state``. Binder refusals: ``binder_unavailable``,
        ``binder_version_mismatch``, ``no_ingest_record``."""
        ...

    def ingest_master(self, master_set: MasterSet, destination: str) -> MasterIngestResult:
        """Register ``master_set.kind`` in the kind registry and load its entities as targets
        of that kind. Idempotent. Raises :class:`IngestRefused`."""
        ...

    def ingest_refusals(self) -> dict[str, int]:
        """Refusals since the store was opened, by :class:`IngestRefusalReason` value (every
        reason present, zeros included)."""
        ...

    def bindings_for_masters(
        self, master_ids: frozenset[str]
    ) -> dict[str, tuple[tuple[str, str], ...]]:
        """``{master_id: ((doc_id, entity_id), ...)}``: the extracted entities bound to each
        master, read master ← bind link ← binding record. Pairs are sorted; masters with no
        binding are absent. One call for the whole set. Raises :class:`BindingUnresolvable`
        when a bind link's record names no entity (0.52.0)."""
        ...


__all__ = [
    "BINDING_BASES",
    "BINDING_ROLES",
    "BindingBasis",
    "BindingRecord",
    "BindingRole",
    "BindingUnresolvable",
    "ChunkMap",
    "ChunkMapBasis",
    "DecisionRecord",
    "ExtractDocument",
    "INGEST_CONTRACT_VERSION",
    "INGEST_REFUSAL_REASONS",
    "IngestRefusalReason",
    "IngestRefused",
    "IngestRequest",
    "IngestResult",
    "IngestStore",
    "KIND_FIELD",
    "KindEntry",
    "MasterIngestResult",
    "MasterSet",
    "SIDECAR_ROLES",
    "SidecarRole",
    "check_request",
    "chunk_map_fingerprint",
    "growth_decision_binding_conflict",
    "ingest_binding_conflict",
    "is_protected",
    "kind_of",
    "load_extract_document",
    "master_growth_problem",
    "master_version_conflict",
    "provenance_problem",
    "resolve_chunk_map",
    "sidecar_kinds",
    "text_digest",
]
