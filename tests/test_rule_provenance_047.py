"""Interface 0.47.0 — ``RuleProvenanceSummary`` on ``RelationshipDetail`` and ``Entity``.

Before 0.47.0 the persist DTOs had
no slot for core's ``rule_provenance`` (``extra="forbid"``), so the record could not
ride to a store. Pins: the summary's shape, the projection from core's record, and that
the change is additive.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

import kgspin_interface
from kgspin_interface.graph_store import (
    Entity,
    GraphWithProvenance,
    Relationship,
    RelationshipDetail,
    RuleProvenanceSummary,
)
from kgspin_interface.provenance import ProvenanceTriple

#: The shape core writes at ``admit`` (``execution/_rule_provenance.provenance_record``).
CORE_EDGE_RECORD = {
    "event_id": "0123456789abcdef",
    "mechanism": "edge_admission",
    "step": "admit",
    "formation_step": "bind_relationships",
    "reads": ["relationships.r1.cues.tokens", "relationships.r1.seats"],
    "direction": {"basis": "bind", "determined": True, "first_seat": "subject"},
}
CORE_ENTITY_RECORD = {
    "event_id": "fedcba9876543210",
    "mechanism": "graduation_gate",
    "step": "graduate",
    "reads": ["ontology.T.T.evidence_weights.f.value"],
}


def test_version_is_at_least_0_47_0_and_the_name_is_exported() -> None:
    # At least, not equal: a pin to one version breaks on the next minor
    # (0.48.0). The exact version is pinned
    # by tests/test_models_doc_sync.py against the generated docs.
    major, minor, *_ = (int(p) for p in kgspin_interface.__version__.split("."))
    assert (major, minor) >= (0, 47)
    assert kgspin_interface.RuleProvenanceSummary is RuleProvenanceSummary
    assert "RuleProvenanceSummary" in kgspin_interface.__all__


def test_the_summary_fields_are_exactly_these() -> None:
    assert tuple(RuleProvenanceSummary.model_fields) == (
        "event_id", "mechanism", "step", "formation_step",
        "direction_basis", "direction_determined",
    )
    assert RuleProvenanceSummary.model_fields["event_id"].is_required()
    assert all(not f.is_required() for n, f in RuleProvenanceSummary.model_fields.items()
               if n != "event_id")


def test_from_record_drops_reads_and_flattens_direction() -> None:
    s = RuleProvenanceSummary.from_record(CORE_EDGE_RECORD)
    assert s.model_dump() == {
        "event_id": "0123456789abcdef", "mechanism": "edge_admission", "step": "admit",
        "formation_step": "bind_relationships", "direction_basis": "bind",
        "direction_determined": True,
    }
    e = RuleProvenanceSummary.from_record(CORE_ENTITY_RECORD)
    assert e.formation_step is None and e.direction_basis is None
    assert e.direction_determined is None
    assert RuleProvenanceSummary.from_record(None) is None
    assert RuleProvenanceSummary.from_record({}) is None


def test_event_id_is_required_and_non_empty() -> None:
    with pytest.raises(ValidationError):
        RuleProvenanceSummary(mechanism="edge_admission")
    with pytest.raises(ValidationError):
        RuleProvenanceSummary(event_id="")
    with pytest.raises(ValidationError):
        RuleProvenanceSummary.from_record({"mechanism": "edge_admission"})


def test_frozen_and_extra_forbid() -> None:
    s = RuleProvenanceSummary(event_id="e1")
    with pytest.raises(ValidationError):
        s.event_id = "e2"  # type: ignore[misc]
    # ``reads`` is not a field: it stays with the ledger.
    with pytest.raises(ValidationError):
        RuleProvenanceSummary(event_id="e1", reads=["x"])


def test_rides_on_relationship_detail_and_entity_round_trip() -> None:
    s = RuleProvenanceSummary.from_record(CORE_EDGE_RECORD)
    rel = RelationshipDetail(rel_id="r", subject_id="a", predicate="p", object_id="b",
                             rule_provenance=s)
    ent = Entity(entity_id="a", entity_type="T", name="A",
                 rule_provenance=RuleProvenanceSummary.from_record(CORE_ENTITY_RECORD))
    gwp = GraphWithProvenance(
        entities=(ent,), relationships=(rel,),
        provenance_triple=ProvenanceTriple(code_sha="c", bundle_version="b",
                                           pipeline_version="p"))
    back = GraphWithProvenance.model_validate_json(gwp.model_dump_json())
    assert back == gwp
    assert back.relationships[0].rule_provenance.event_id == "0123456789abcdef"
    # A dict of the summary's shape validates into the model (the wire form).
    assert RelationshipDetail.model_validate(
        {**rel.model_dump(), "rule_provenance": s.model_dump()}) == rel


def test_additive_defaults_none_and_trimmed_on_the_wire() -> None:
    rel = RelationshipDetail(rel_id="r", subject_id="a", predicate="p", object_id="b")
    ent = Entity(entity_id="a", entity_type="T", name="A")
    assert rel.rule_provenance is None and ent.rule_provenance is None
    assert "rule_provenance" not in rel.model_dump(exclude_none=True)
    assert "rule_provenance" not in ent.model_dump(exclude_none=True)


def test_not_on_the_light_relationship() -> None:
    assert "rule_provenance" not in Relationship.model_fields
