"""Shared maximal-payload builder for the extraction-batch demo scripts.

One builder, two callers (`serialize_maximal.py`, `ablation.py`), so the
byte-identity check and the ablation counts are provably talking about the
same payload. Kept out of `src/` because it is demo scaffolding, not
contract surface.

The payload deliberately populates **every** pre-batch field the four
temporal-bearing DTOs carry, plus every extraction-batch field, so that:

- ``build(with_batch_fields=False)`` is a faithful pre-batch payload, and
- ``build(with_batch_fields=True)`` differs from it *only* by the new
  fields.

Their serialized equality under flags-OFF is the whole product promise.

All values are synthetic placeholders (`e1`, `acme`, `doc-1`). They are
generic tokens, not any real organization, ticker, or registry id — this
repo is the domain-agnostic contract layer and demo scaffolding must not
introduce instance vocabulary into it.
"""

from __future__ import annotations

from typing import Any

from kgspin_interface.graph_store import (
    Entity,
    EvidenceProvenance,
    GraphView,
    Relationship,
    RelationshipDetail,
    SourceSpan,
)

_TEMPORAL: dict[str, Any] = {
    "event_time": "2019-04-01",
    "document_time": "2026-02-14",
    "ingestion_time": "2026-08-01T09:00:00+00:00",
    "valid_from": "2019-04-01",
    "valid_to": None,
    "superseded_by": None,
    "status": "active",
}

_BATCH_TEMPORAL: dict[str, Any] = {
    "transaction_time": "2026-08-11T12:00:00+00:00",
    "assertion_time": "2026-02-14",
}

_STAMP: dict[str, Any] = {
    "source_record_id": "rec-0001",
    "extracted_at": "2026-08-01T09:05:00+00:00",
    "extractor_version": "0.4.2",
    "extraction_job_id": "job-77",
}

_SEMANTICS: dict[str, Any] = {
    "polarity": "positive",
    "quantification": "specific",
    "modality": "actual",
}


def _entity(with_batch_fields: bool) -> Entity:
    extra: dict[str, Any] = {}
    if with_batch_fields:
        extra = {
            **_BATCH_TEMPORAL,
            "provenance_stamp": {"name": _STAMP, "master_type": _STAMP},
            "typed_metadata": {
                "type_name": "company",
                "schema_ref": "resource://metadata/company/v1",
                "payload": {"employees": 1200, "public": True},
            },
        }
    return Entity(
        entity_id="e1",
        entity_type="company",
        name="Acme",
        trusted=True,
        master_type="organization",
        metadata={"legacy_bag": "untouched"},
        **_TEMPORAL,
        **extra,
    )


def _relationship(with_batch_fields: bool) -> Relationship:
    extra: dict[str, Any] = {}
    if with_batch_fields:
        extra = {
            **_BATCH_TEMPORAL,
            "provenance_stamp": {"predicate": _STAMP},
            "assertion_semantics": _SEMANTICS,
            "typed_metadata": {
                "type_name": "acquired",
                "schema_ref": "resource://metadata/acquired/v1",
                "payload": {"consideration": "cash"},
            },
        }
    return Relationship(
        rel_id="r1",
        subject_id="e1",
        predicate="acquired",
        object_id="e2",
        trusted=True,
        source_doc_id="doc-1",
        **_TEMPORAL,
        **extra,
    )


def _relationship_detail(with_batch_fields: bool) -> RelationshipDetail:
    extra: dict[str, Any] = {}
    if with_batch_fields:
        extra = {
            **_BATCH_TEMPORAL,
            "provenance_stamp": {"confidence": _STAMP},
            "assertion_semantics": _SEMANTICS,
            "typed_metadata": {
                "type_name": "acquired",
                "payload": {"consideration": "cash"},
            },
        }
    return RelationshipDetail(
        rel_id="r1",
        subject_id="e1",
        predicate="acquired",
        object_id="e2",
        trusted=True,
        confidence=0.91,
        provenance=_evidence(with_batch_fields),
        **_TEMPORAL,
        **extra,
    )


def _evidence(with_batch_fields: bool) -> EvidenceProvenance:
    extra: dict[str, Any] = {}
    if with_batch_fields:
        extra = {
            **_BATCH_TEMPORAL,
            "provenance_stamp": {"source_sentence": _STAMP},
        }
    return EvidenceProvenance(
        source_span=SourceSpan(char_start=10, char_end=42),
        source_sentence="Acme acquired Beta in April 2019.",
        source_doc_id="doc-1",
        **_TEMPORAL,
        **extra,
    )


def build_graph_view(with_batch_fields: bool) -> GraphView:
    """A nested `GraphView` — the recursion case the serializer must handle."""
    return GraphView(
        entities=[_entity(with_batch_fields)],
        relationships=[_relationship(with_batch_fields)],
    )


def build_maximal(with_batch_fields: bool) -> dict[str, Any]:
    """The full demo payload: a graph view plus a standalone detail view.

    A plain dict rather than a single DTO so the payload exercises every
    temporal-bearing shape, including `RelationshipDetail` and the
    `EvidenceProvenance` bodies nested inside it, in one artifact.
    """
    return {
        "graph": build_graph_view(with_batch_fields).model_dump(mode="json"),
        "detail": _relationship_detail(with_batch_fields).model_dump(mode="json"),
    }
