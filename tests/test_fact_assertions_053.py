"""0.53.0 — ``FactAssertion`` and ``RelationshipDetail.assertions``.

Under the world-store model the fact is the identity and each admitted row that asserts it is an
assertion with its own evidence. Pins: the assertion's shape, that the field is additive (a record
without it serializes as before), the lead-first rule (``assertions[0].provenance == provenance``),
the JSON round trip, and that the fake links every assertion.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

import kgspin_interface
from kgspin_interface.graph_store import (
    EvidenceProvenance,
    FactAssertion,
    RelationshipDetail,
    SourceSpan,
    SpanStatus,
)
from kgspin_interface.ingest import DecisionRecord, load_extract_document, text_digest
from kgspin_interface.source_links import LinkDecision
from kgspin_interface.testing import (
    FIXTURE_DOCUMENT_TEXT,
    FixtureChunker,
    InMemoryIngest,
    fixture_extract_document,
    fixture_ingest_request,
    fixture_master_set,
)

DEST = "fake/fake"
TEXT = FIXTURE_DOCUMENT_TEXT
SECOND = "Example Org is located in Sample City."
EVENT_2 = "evt-" + "f" * 16


def _evidence(sentence: str) -> EvidenceProvenance:
    start = TEXT.index(sentence)
    return EvidenceProvenance(
        source_span=SourceSpan(char_start=start, char_end=start + len(sentence)),
        source_sentence=sentence, source_doc_id="doc-0001", span_status=SpanStatus.LOCATED,
        doc_text_digest=text_digest(TEXT))


def _two_assertion_document():
    """The fixture document with rel-0001 asserted twice: its lead sentence and a second one."""
    doc = fixture_extract_document()
    lead_rel = doc.relationships[0]
    lead_event = lead_rel.rule_provenance.event_id
    rel = lead_rel.model_copy(update={"assertions": (
        FactAssertion(provenance=lead_rel.provenance, confidence=0.81, ledger_event_id=lead_event),
        FactAssertion(provenance=_evidence(SECOND), confidence=0.42, ledger_event_id=EVENT_2),
    )})
    rel = RelationshipDetail.model_validate(rel.model_dump())          # re-run validation
    decisions = dict(doc.decisions)
    decisions[EVENT_2] = DecisionRecord(
        decision=LinkDecision(ledger_event_id=EVENT_2, mechanism="example", step="admit"))
    return doc.model_copy(update={"relationships": (rel, *doc.relationships[1:]),
                                  "decisions": decisions})


def _store() -> InMemoryIngest:
    store = InMemoryIngest(DEST, chunker=FixtureChunker())
    store.ingest_master(fixture_master_set(), DEST)
    return store


def test_version_is_at_least_0_53_0_and_the_name_is_exported() -> None:
    major, minor, *_ = (int(p) for p in kgspin_interface.__version__.split("."))
    assert (major, minor) >= (0, 53)
    assert kgspin_interface.FactAssertion is FactAssertion
    assert "FactAssertion" in kgspin_interface.__all__


def test_the_assertion_fields_are_exactly_these_and_all_optional() -> None:
    # 0.60.0 (experimental) adds the relationship-fields slot, also optional.
    assert tuple(FactAssertion.model_fields) == ("provenance", "confidence", "ledger_event_id",
                                                 "typed_metadata")
    assert not any(f.is_required() for f in FactAssertion.model_fields.values())
    with pytest.raises(ValidationError):
        FactAssertion(ledger_event_id="")
    with pytest.raises(ValidationError):
        FactAssertion(confidence=0.5, reason="x")                     # extra="forbid"


def test_the_field_is_additive_a_record_without_it_dumps_as_before() -> None:
    rel = fixture_extract_document().relationships[0]
    assert rel.assertions is None
    assert "assertions" not in rel.model_dump(exclude_none=True)


def test_the_lead_assertion_is_the_provenance() -> None:
    rel = fixture_extract_document().relationships[0]
    with pytest.raises(ValidationError, match="lead assertion"):
        RelationshipDetail.model_validate({**rel.model_dump(), "assertions": [
            {"provenance": _evidence(SECOND).model_dump(), "confidence": 0.4}]})
    with pytest.raises(ValidationError):
        RelationshipDetail.model_validate({**rel.model_dump(), "assertions": []})


def test_assertions_round_trip_through_the_contract() -> None:
    doc = _two_assertion_document()
    again = load_extract_document(doc.model_dump_json())
    assert again == doc
    [lead, second] = again.relationships[0].assertions
    lead_event = doc.relationships[0].rule_provenance.event_id
    assert (lead.ledger_event_id, second.ledger_event_id) == (lead_event, EVENT_2)
    assert second.provenance.source_sentence == SECOND and second.confidence == 0.42


def test_the_fake_links_every_assertion_and_the_decision_on_the_lead_only() -> None:
    # 0.53.1: one link per assertion span; the decision is the fact's
    # (rule_provenance) and rides the lead's link only, so a further assertion is source_text.
    doc = _two_assertion_document()
    store = _store()
    store.ingest_extract(fixture_ingest_request(DEST, doc))
    links = [lnk for lnk in store.links.values()
             if lnk.target_kind == "relationship" and lnk.target_id == "rel-0001"]
    got = sorted(((lnk.char_start, lnk.char_end), lnk.link_class,
                  lnk.decision.ledger_event_id if lnk.decision else None) for lnk in links)
    [lead, second] = doc.relationships[0].assertions
    s1, s2 = lead.provenance.source_span, second.provenance.source_span
    lead_event = doc.relationships[0].rule_provenance.event_id
    assert got == sorted([((s1.char_start, s1.char_end), "evidence", lead_event),
                          ((s2.char_start, s2.char_end), "source_text", None)])


def test_an_assertion_on_the_lead_span_shares_the_lead_link_and_its_decision() -> None:
    doc = _two_assertion_document()
    rel = doc.relationships[0]
    lead = rel.assertions[0]
    again = rel.model_copy(update={"assertions": (lead, lead.model_copy(
        update={"confidence": 0.3, "ledger_event_id": EVENT_2}))})
    doc = doc.model_copy(update={"relationships": (again, *doc.relationships[1:])})
    store = _store()
    store.ingest_extract(fixture_ingest_request(DEST, doc))
    links = [lnk for lnk in store.links.values()
             if lnk.target_kind == "relationship" and lnk.target_id == "rel-0001"]
    assert [(lnk.link_class, lnk.decision.ledger_event_id) for lnk in links] == [
        ("evidence", rel.rule_provenance.event_id)]


def test_two_assertions_quoting_one_span_give_one_link_and_both_stay_on_the_fact() -> None:
    # Links are keyed by span; the fact's assertions keep both rows
    doc = fixture_extract_document()
    lead_rel = doc.relationships[0]
    lead_event = lead_rel.rule_provenance.event_id
    rel = RelationshipDetail.model_validate({**lead_rel.model_dump(), "assertions": [
        FactAssertion(provenance=lead_rel.provenance, confidence=0.81, ledger_event_id=lead_event),
        FactAssertion(provenance=lead_rel.provenance, confidence=0.30, ledger_event_id=EVENT_2),
    ]})
    decisions = {**doc.decisions, EVENT_2: DecisionRecord(
        decision=LinkDecision(ledger_event_id=EVENT_2, mechanism="example", step="admit"))}
    doc = doc.model_copy(update={"relationships": (rel, *doc.relationships[1:]),
                                 "decisions": decisions})
    store = _store()
    store.ingest_extract(fixture_ingest_request(DEST, doc))
    links = [lnk for lnk in store.links.values()
             if lnk.target_kind == "relationship" and lnk.target_id == "rel-0001"]
    assert len(links) == 1
    again = load_extract_document(doc.model_dump_json())
    kept = [(a.confidence, a.ledger_event_id) for a in again.relationships[0].assertions]
    assert kept == [(0.81, lead_event), (0.30, EVENT_2)]


def test_a_document_without_assertions_links_as_before() -> None:
    plain, store = fixture_extract_document(), _store()
    store.ingest_extract(fixture_ingest_request(DEST, plain))
    rel_links = [lnk for lnk in store.links.values() if lnk.target_kind == "relationship"]
    assert sorted(lnk.target_id for lnk in rel_links) == ["rel-0001", "rel-0002"]
