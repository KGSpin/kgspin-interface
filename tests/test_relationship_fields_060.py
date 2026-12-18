"""0.60.0 (experimental): relationship fields and the mentions record.

Pins: the field entry and its five value shapes; that every value's raw text slices out of its
own assertion's located sentence; the roll-up on the fact is built only from the assertions and
shows two producers that disagree; the refusals (unknown field, wrong shape, raw not in the
sentence, edited roll-up, undeclared field); the mentions record is its own record with its own
schema name; the flag gate hides the new slot; the generated schemas and vectors file is
current and its digests are pinned.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

import kgspin_interface
from kgspin_interface.config.flags import ExtractionFlags
from kgspin_interface.graph_store import (
    EvidenceProvenance,
    FactAssertion,
    RelationshipDetail,
    SourceSpan,
    SpanStatus,
)
from kgspin_interface.ingest import ExtractDocument
from kgspin_interface.relationship_fields import (
    FIELD_NAMES,
    MENTIONS_SCHEMA_REF,
    REL_FIELDS_SCHEMA_REF,
    AmountValue,
    MentionsRecord,
    RelationshipFieldEntry,
    WhenValue,
    assertion_fields,
    assertion_fields_container,
    build_fact_rollup,
    check_declared_fields,
    check_mentions_text,
    load_mentions_record,
    render_relationship_fields_json,
)
from kgspin_interface.serializers import serialize_gated
from kgspin_interface.serializers.defaults import GATED_FIELDS
from kgspin_interface.testing import (
    FIXTURE_FIELDS_MODEL_BY,
    FIXTURE_FIELDS_RULES_BY,
    FIXTURE_FIELDS_TEXT,
    fixture_fields_entry,
    fixture_fields_evidence,
    fixture_fields_relationship,
    fixture_mentions_record,
)

REPO = Path(__file__).resolve().parents[1]
VECTORS = REPO / "src" / "kgspin_interface" / "schemas" / "relationship-fields-v0.json"
FACT_SHA256 = "a413cd475dbd757b6c7008e90331a3c0cec648e3e6f984e34745e0781153a004"
MENTIONS_SHA256 = "41899e7975f2a1f8e51d9fcb92daf6990aea46c9c2af9b46ae1cfa0540e94659"

entry = fixture_fields_entry


def _assertion(sentence: int, *entries: RelationshipFieldEntry,
               evidence: EvidenceProvenance | None = None) -> FactAssertion:
    return FactAssertion(provenance=evidence or fixture_fields_evidence(sentence),
                         typed_metadata=assertion_fields_container("acquired", entries))


def _detail(*assertions: FactAssertion, rollup: Any = "build") -> RelationshipDetail:
    held = build_fact_rollup("acquired", assertions) if rollup == "build" else rollup
    return RelationshipDetail(rel_id="rel-f001", subject_id="obj-f001", predicate="acquired",
                              object_id="obj-f002", provenance=assertions[0].provenance,
                              assertions=assertions, typed_metadata=held)


def _entry_dict(**overrides: Any) -> dict[str, Any]:
    base = entry("tense", "acquired", "past").model_dump(mode="json")
    return {**base, **overrides}


# --- surface ----------------------------------------------------------------


def test_names_are_exported_and_the_schema_names_say_experimental() -> None:
    for name in ("RelationshipFieldEntry", "AssertionFields", "FactFieldsRollup", "RollupRow",
                 "WhenValue", "AmountValue", "MentionsRecord", "LabelledMention", "EdgeVerb",
                 "build_fact_rollup", "check_declared_fields", "REL_FIELDS_SCHEMA_REF"):
        assert name in kgspin_interface.__all__, name
    assert REL_FIELDS_SCHEMA_REF.endswith(".v0-experimental")
    assert MENTIONS_SCHEMA_REF.endswith(".v0-experimental")
    assert FIELD_NAMES == ("when", "tense", "version", "amount", "title")


def test_the_entry_carries_exactly_these_fields() -> None:
    assert tuple(RelationshipFieldEntry.model_fields) == (
        "field", "value", "raw", "span", "status", "by", "experimental")


# --- the fixture: per sentence, rolled up, two producers --------------------


def test_the_fixture_fact_validates_and_round_trips() -> None:
    fact = fixture_fields_relationship()
    again = RelationshipDetail.model_validate_json(fact.model_dump_json())
    assert again == fact
    assert [a.typed_metadata.schema_ref for a in fact.assertions] == [REL_FIELDS_SCHEMA_REF] * 2


def test_the_rollup_shows_two_producers_disagreeing_and_agreeing() -> None:
    rows = fixture_fields_relationship().typed_metadata.payload["rollup"]
    when = [(r["value"], r["by"], r["assertions"]) for r in rows if r["field"] == "when"]
    assert ({"on": "2023-09-01"}, FIXTURE_FIELDS_MODEL_BY, [0]) in when
    assert ({"on": "2023-09"}, FIXTURE_FIELDS_RULES_BY, [0]) in when      # disagreement kept
    assert ({"on": "2023"}, FIXTURE_FIELDS_MODEL_BY, [1]) in when
    assert ({"on": "2023-06"}, FIXTURE_FIELDS_MODEL_BY, [1]) in when
    tense = [(r["by"], r["assertions"]) for r in rows if r["field"] == "tense"]
    assert tense == [(FIXTURE_FIELDS_MODEL_BY, [0, 1]), (FIXTURE_FIELDS_RULES_BY, [0])]


def test_the_rollup_is_the_same_bytes_whatever_order_the_entries_arrive_in() -> None:
    entries = [entry("amount", "about $47.6 million",
                     {"value": 47600000, "currency": "USD", "approximate": True}),
               entry("tense", "acquired", "past"),
               entry("when", "1 September 2023", {"on": "2023-09-01"})]
    one = _detail(_assertion(0, *entries))
    two = _detail(_assertion(0, *reversed(entries)))
    assert one.model_dump_json() == two.model_dump_json()
    assert one.typed_metadata.payload["rollup"][0]["field"] == "when"


def test_unparsed_entries_stay_on_the_sentence_and_are_not_rolled_up() -> None:
    fact = _detail(_assertion(1, entry("when", "in 2023"), entry("tense", "completed", "past")))
    [row] = fact.typed_metadata.payload["rollup"]
    assert row["field"] == "tense"
    [first, _] = assertion_fields(fact.assertions[0].typed_metadata).fields
    assert (first.status, first.value, first.raw) == ("unparsed", None, "in 2023")
    assert "value" not in fact.assertions[0].typed_metadata.payload["fields"][0]


def test_two_dates_in_one_sentence_are_two_entries() -> None:
    fact = _detail(_assertion(1, entry("when", "June 2023", {"on": "2023-06"}, sentence=1),
                              entry("when", "2023", {"on": "2023"}, sentence=1, occurrence=1)))
    raws = [e.raw for e in assertion_fields(fact.assertions[0].typed_metadata).fields]
    assert raws == ["June 2023", "2023"]
    assert len(fact.typed_metadata.payload["rollup"]) == 2


# --- the value shapes -----------------------------------------------------------


@pytest.mark.parametrize("value", [
    {"on": "2023"}, {"on": "2023-09"}, {"on": "2024-02-29"}, {"start": "2022-09", "end": "2024-08"},
    {"start": "2022"}, {"end": "2024-08"}, {"start": "2023-09", "end": "2023"},
])
def test_when_accepts_a_date_or_a_range(value: dict[str, str]) -> None:
    assert WhenValue.model_validate(value).model_dump() == value          # absent ends left out


@pytest.mark.parametrize("value", [
    {}, {"on": "2023-9"}, {"on": "23"}, {"on": "2023-02-30"}, {"on": "2023-13"},
    {"on": "2023", "start": "2022"}, {"start": "2024", "end": "2023-12"}, {"on": 2023},
    {"start": "2023-09", "end": "2023-09"}, {"start": "2023", "end": "2023"},
    {"on": "next year"},
])
def test_when_refuses_any_other_shape(value: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        WhenValue.model_validate(value)


@pytest.mark.parametrize("value", ["47600000", "0.5", "0", 1200, "9" * 40])
def test_amount_is_decimal_text(value: Any) -> None:
    assert AmountValue(value=value, currency="USD").value == str(value)


@pytest.mark.parametrize(("value", "currency"), [
    (47.6, "USD"), ("47.60", "USD"), ("9" * 41, "USD"), ("088", "USD"), ("-5", "USD"),
    ("1e6", "USD"),
    ("5", "usd"), ("5", "US"), ("5", "$"), (True, "USD"),
])
def test_amount_refuses_floats_signs_exponents_and_bad_codes(value: Any, currency: str) -> None:
    with pytest.raises(ValidationError):
        AmountValue(value=value, currency=currency)


@pytest.mark.parametrize(("field", "value"), [
    ("tense", "soon"), ("tense", {"on": "2023"}), ("when", "2023"), ("amount", "47600000"),
    ("version", {"on": "4"}), ("title", 7), ("when", {"value": "1", "currency": "USD"}),
])
def test_an_entry_refuses_a_value_of_the_wrong_shape(field: str, value: Any) -> None:
    with pytest.raises(ValidationError, match="wrong shape|valid string"):
        RelationshipFieldEntry.model_validate(_entry_dict(field=field, value=value))


def test_an_entry_refuses_an_unknown_field() -> None:
    with pytest.raises(ValidationError, match="literal_error|Input should be"):
        RelationshipFieldEntry.model_validate(_entry_dict(field="deal_status"))
    with pytest.raises(ValidationError):
        RelationshipFieldEntry.model_validate({**_entry_dict(), "confidence": 0.9})


def test_an_entry_status_matches_its_value_and_its_span_matches_raw() -> None:
    with pytest.raises(ValidationError, match="parsed"):
        RelationshipFieldEntry.model_validate(_entry_dict(status="unparsed"))
    with pytest.raises(ValidationError, match="parsed"):
        RelationshipFieldEntry.model_validate(_entry_dict(value=None))
    with pytest.raises(ValidationError, match="span length"):
        RelationshipFieldEntry.model_validate(_entry_dict(span={"char_start": 0,
                                                                "char_end": 3}))
    with pytest.raises(ValidationError):
        RelationshipFieldEntry.model_validate(_entry_dict(experimental="yes"))


@pytest.mark.parametrize("field", ["version", "title"])
@pytest.mark.parametrize("value", ["", " ", "\t "])
def test_a_written_value_may_not_be_empty_or_whitespace(field: str, value: str) -> None:
    with pytest.raises(ValidationError, match="wrong shape"):
        RelationshipFieldEntry.model_validate(_entry_dict(field=field, value=value))


def test_a_written_value_must_occur_in_raw() -> None:
    ok = RelationshipFieldEntry.model_validate(_entry_dict(field="title", value="acquired"))
    assert ok.value == "acquired"
    with pytest.raises(ValidationError, match="not written in raw"):
        RelationshipFieldEntry.model_validate(_entry_dict(field="version", value="4th Gen"))


# --- raw text must be in the sentence span --------------------------------------


def test_a_value_whose_raw_is_in_another_sentence_is_refused() -> None:
    other = entry("when", "2023", {"on": "2023"}, sentence=1)
    with pytest.raises(ValidationError, match="outside the sentence"):
        _assertion(0, other)


def test_a_value_whose_raw_does_not_match_the_text_at_its_span_is_refused() -> None:
    good = entry("tense", "acquired", "past")
    forged = good.model_dump(mode="json") | {"raw": "acquires"}
    bad = RelationshipFieldEntry.model_validate(forged)
    with pytest.raises(ValidationError, match="is not the sentence text"):
        _assertion(0, bad)


@pytest.mark.parametrize("status", [None, SpanStatus.UNLOCATED])
def test_fields_need_a_located_sentence(status: SpanStatus | None) -> None:
    evidence = fixture_fields_evidence(0)
    if status is SpanStatus.UNLOCATED:
        evidence = evidence.model_copy(update={
            "span_status": status, "source_span": SourceSpan(char_start=0, char_end=0)})
    else:
        evidence = evidence.model_copy(update={"span_status": None})
    with pytest.raises(ValidationError, match="located sentence"):
        _assertion(0, entry("tense", "acquired", "past"), evidence=evidence)
    with pytest.raises(ValidationError, match="located sentence"):
        FactAssertion(typed_metadata=assertion_fields_container(
            "acquired", (entry("tense", "acquired", "past"),)))


def test_the_assertion_slot_holds_relationship_fields_only_in_canonical_form() -> None:
    container = assertion_fields_container("acquired", (entry("tense", "acquired", "past"),))
    other = container.model_copy(update={"schema_ref": "example.other.v1"})
    with pytest.raises(ValidationError, match="relationship fields only"):
        FactAssertion(provenance=fixture_fields_evidence(0), typed_metadata=other)
    two = assertion_fields_container("acquired", (entry("tense", "acquired", "past"),
                                                  entry("when", "September 2023",
                                                        {"on": "2023-09"})))
    unsorted = two.model_copy(update={"payload": {"fields": two.payload["fields"][::-1]}})
    with pytest.raises(ValidationError, match="declared order"):
        FactAssertion(provenance=fixture_fields_evidence(0), typed_metadata=unsorted)
    unparsed = assertion_fields_container("acquired", (entry("when", "September 2023"),))
    with_null = unparsed.model_copy(update={"payload": {"fields": [
        {**unparsed.payload["fields"][0], "value": None}]}})       # same entry, not canonical
    with pytest.raises(ValidationError, match="canonical form"):
        FactAssertion(provenance=fixture_fields_evidence(0), typed_metadata=with_null)


# --- the roll-up is derived -------------------------------------------------------


def test_a_fact_without_its_rollup_or_with_an_edited_one_is_refused() -> None:
    a0 = _assertion(0, entry("tense", "acquired", "past"))
    with pytest.raises(ValidationError, match="roll-up of its assertions"):
        _detail(a0, rollup=None)
    built = build_fact_rollup("acquired", (a0,))
    row = {**built.payload["rollup"][0], "value": "present"}
    with pytest.raises(ValidationError, match="roll-up of its assertions"):
        _detail(a0, rollup=built.model_copy(update={"payload": {"rollup": [row]}}))


def test_a_rollup_with_nothing_to_roll_up_is_refused() -> None:
    plain = FactAssertion(provenance=fixture_fields_evidence(0))
    stale = fixture_fields_relationship().typed_metadata
    with pytest.raises(ValidationError, match="no assertion has a parsed field"):
        _detail(plain, rollup=stale)


def test_an_assertion_must_name_the_facts_predicate() -> None:
    a0 = FactAssertion(provenance=fixture_fields_evidence(0),
                       typed_metadata=assertion_fields_container(
                           "divested", (entry("tense", "acquired", "past"),)))
    with pytest.raises(ValidationError, match="not the predicate"):
        _detail(a0)


def test_one_field_cannot_be_experimental_on_one_sentence_and_not_another() -> None:
    a0 = _assertion(0, entry("tense", "acquired", "past"))
    a1 = _assertion(1, entry("tense", "completed", "past", sentence=1, experimental=False))
    with pytest.raises(ValueError, match="experimental"):
        build_fact_rollup("acquired", (a0, a1))


def test_a_fact_with_no_fields_keeps_any_other_container() -> None:
    from kgspin_interface.extraction_batch import JsonMetadataContainer

    other = JsonMetadataContainer(type_name="acquired", schema_ref="example.other.v1",
                                  payload={"k": 1})
    plain = FactAssertion(provenance=fixture_fields_evidence(0))
    assert _detail(plain, rollup=other).typed_metadata == other


def test_undeclared_fields_are_refused_against_the_bundle_declaration() -> None:
    fact = fixture_fields_relationship()
    check_declared_fields(fact, {"acquired": ("when", "tense", "amount")})
    with pytest.raises(ValueError, match="does not declare"):
        check_declared_fields(fact, {"acquired": ("when", "tense")})
    with pytest.raises(ValueError, match="does not declare"):
        check_declared_fields(fact, {})


def test_the_light_edge_refuses_a_forged_rollup() -> None:
    from kgspin_interface.graph_store import Relationship

    real = fixture_fields_relationship().typed_metadata
    light = {"rel_id": "rel-f001", "subject_id": "obj-f001", "predicate": "acquired",
             "object_id": "obj-f002"}
    assert Relationship(**light, typed_metadata=real).typed_metadata == real
    rows = real.payload["rollup"]
    forged = [
        {"rollup": [{**rows[0], "value": {"on": "2023-02-30"}}]},          # not a date
        {"rollup": [{**rows[0], "field": "deal_status"}]},                  # unknown field
        {"rollup": rows[::-1]},                                             # out of order
        {"rollup": [{**rows[0], "assertions": []}]},                        # states nothing
        {"fields": []},                                                     # not a roll-up
    ]
    for payload in forged:
        with pytest.raises(ValidationError):
            Relationship(**light, typed_metadata=real.model_copy(update={"payload": payload}))


# --- the flag gate -------------------------------------------------------------------


def test_the_slot_is_invisible_while_the_metadata_flag_is_off() -> None:
    fact = fixture_fields_relationship()
    off = serialize_gated(fact)
    assert "typed_metadata" not in off
    assert all("typed_metadata" not in a for a in off["assertions"])
    RelationshipDetail.model_validate(off)                    # still a valid fact
    [flag] = [name for name, gated in GATED_FIELDS.items() if "typed_metadata" in gated]
    on = serialize_gated(fact, ExtractionFlags.from_mapping({flag: True}))
    assert RelationshipDetail.model_validate(on) == fact


# --- the mentions record -----------------------------------------------------------


def test_the_mentions_record_is_its_own_record() -> None:
    record = fixture_mentions_record()
    check_mentions_text(record, FIXTURE_FIELDS_TEXT)
    assert load_mentions_record(record.model_dump_json()) == record
    assert record.schema_ref == MENTIONS_SCHEMA_REF
    for shape in (RelationshipDetail, FactAssertion, ExtractDocument):
        assert not {"mentions", "mentions_record"} & set(shape.model_fields), shape


def test_the_mentions_record_refuses_another_schema_name_and_stray_labels() -> None:
    wire = fixture_mentions_record().model_dump(mode="json")
    with pytest.raises(ValidationError):
        MentionsRecord.model_validate({**wire, "schema_ref": REL_FIELDS_SCHEMA_REF})
    with pytest.raises(ValidationError, match="not kept"):
        MentionsRecord.model_validate({**wire, "labels": ["DATE", "ORG"]})
    with pytest.raises(ValidationError, match="order"):
        MentionsRecord.model_validate({**wire, "mentions": wire["mentions"][::-1]})
    with pytest.raises(ValidationError, match="sha256"):
        MentionsRecord.model_validate({**wire, "doc_text_digest": "0" * 64})


def test_the_mentions_record_refuses_unsorted_morphology_and_is_capped() -> None:
    from kgspin_interface.relationship_fields import MAX_LABELS

    wire = fixture_mentions_record().model_dump(mode="json")
    verb = {**wire["edge_verbs"][0], "morphology": {"VerbForm": "Fin", "Tense": "Past"}}
    with pytest.raises(ValidationError, match="name order"):
        MentionsRecord.model_validate({**wire, "edge_verbs": [verb, *wire["edge_verbs"][1:]]})
    labels = sorted(f"L{i:03d}" for i in range(MAX_LABELS + 1))
    with pytest.raises(ValidationError):
        MentionsRecord.model_validate({**wire, "labels": labels, "mentions": []})
    with pytest.raises(ValidationError):
        MentionsRecord.model_validate({**wire, "doc_id": "d" * 257})


def test_the_mentions_record_must_match_its_text() -> None:
    record = fixture_mentions_record()
    with pytest.raises(ValueError, match="another text"):
        check_mentions_text(record, FIXTURE_FIELDS_TEXT + " ")
    wire = record.model_dump(mode="json")
    moved = dict(wire["mentions"][2])
    moved["span"] = {"char_start": moved["span"]["char_start"] + 1,
                     "char_end": moved["span"]["char_end"] + 1}
    shifted = MentionsRecord.model_validate(
        {**wire, "mentions": [*wire["mentions"][:2], moved, *wire["mentions"][3:]]})
    with pytest.raises(ValueError, match="is not the text at"):
        check_mentions_text(shifted, FIXTURE_FIELDS_TEXT)


# --- generated schemas and pinned digests -----------------------------------------


def test_the_shipped_file_is_the_generator_output() -> None:
    assert VECTORS.read_text(encoding="utf-8") == render_relationship_fields_json()
    result = subprocess.run([sys.executable, str(REPO / "scripts" / "gen_relationship_fields.py"),
                             "--check"], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr


def test_the_vector_digests_are_pinned() -> None:
    vectors = json.loads(VECTORS.read_text(encoding="utf-8"))["vectors"]
    assert vectors["fact"]["sha256"] == FACT_SHA256
    assert vectors["mentions"]["sha256"] == MENTIONS_SHA256
    assert RelationshipDetail.model_validate(vectors["fact"]["wire"]) == (
        fixture_fields_relationship())
    assert load_mentions_record(vectors["mentions"]["wire"]) == fixture_mentions_record()


def test_the_published_schemas_name_the_five_fields() -> None:
    schemas = json.loads(VECTORS.read_text(encoding="utf-8"))["json_schemas"]
    assert set(schemas) == {"AssertionFields", "FactFieldsRollup", "MentionsRecord"}
    entry_schema = schemas["AssertionFields"]["$defs"]["RelationshipFieldEntry"]
    assert entry_schema["properties"]["field"]["enum"] == list(FIELD_NAMES)
