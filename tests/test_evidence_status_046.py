"""``EvidenceProvenance`` says whether its evidence was verified.

0.46.0. Coverage:

- round-trip of a provenance with and without the five new fields — the
  with/without payloads come from ``scripts/demo/evidence_status_046.py``;
- the ``Literal`` sets are exactly the specified ones, strict (no ``str``
  fallback), and every status ↔ reason ↔ span rule has a MUST-FAIL;
- backward compatibility: a 0.45 payload validates unchanged, and a plain
  dump of a record that does not set the new keys emits none of them (a
  0.45 ``extra="forbid"`` reader still accepts it);
- the three part spans reuse ``SourceSpan``; ``doc_text_digest`` accepts the
  ``sha256:`` convention and the bare 0.45 form, in the model and the kit.
"""

from __future__ import annotations

import importlib.util
import json
import typing
from pathlib import Path

import pytest
from pydantic import ValidationError

import kgspin_interface
from kgspin_interface.graph_store import (
    EVIDENCE_REASONS,
    EVIDENCE_STATUSES,
    EvidenceProvenance,
    EvidenceReason,
    EvidenceStatus,
    RelationshipDetail,
    SourceSpan,
)
from kgspin_interface.testing import assert_evidence_span

_DEMO = Path(__file__).resolve().parents[1] / "scripts" / "demo" / "evidence_status_046.py"
_spec = importlib.util.spec_from_file_location("evidence_status_046_demo", _DEMO)
assert _spec is not None and _spec.loader is not None
demo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(demo)

_NEW_KEYS = {"evidence_status", "evidence_reason", "subject_span", "object_span", "cue_span"}
_UNVERIFIED_REASONS = [r for r in EVIDENCE_REASONS if r != "located"]


def _wire(ev: EvidenceProvenance) -> dict:
    return ev.model_dump(mode="json", exclude_none=True)


# ---------------------------------------------------------------------------
# Round-trip, with and without the new fields
# ---------------------------------------------------------------------------


def test_046_payload_round_trips_with_every_new_field() -> None:
    payload = demo.payload_046()
    assert set(payload) >= _NEW_KEYS
    ev = EvidenceProvenance.model_validate(payload)
    assert ev.evidence_status == "verified" and ev.evidence_reason == "located"
    assert _wire(ev) == payload
    again = EvidenceProvenance.model_validate_json(ev.model_dump_json())
    assert again == ev
    # The part spans index the prepared text, document-absolute.
    for name, surface in (
        ("subject_span", "Pat Example"),
        ("object_span", "Example Org"),
        ("cue_span", "was appointed"),
    ):
        span = getattr(again, name)
        assert isinstance(span, SourceSpan)
        assert demo.TEXT[span.char_start : span.char_end] == surface


def test_046_payload_rides_the_relationship_envelope() -> None:
    detail = RelationshipDetail.model_validate(
        {
            "rel_id": "r1",
            "subject_id": "e1",
            "predicate": "example_predicate",
            "object_id": "e2",
            "provenance": demo.payload_046(),
        }
    )
    again = RelationshipDetail.model_validate_json(detail.model_dump_json())
    assert again == detail
    assert again.provenance is not None
    assert again.provenance.evidence_status == "verified"


def test_unverified_round_trip_keeps_the_edge_and_its_reason() -> None:
    # An unverified edge is kept, not dropped; spans unknown.
    payload = demo.payload_045() | {
        "evidence_status": "unverified",
        "evidence_reason": "quote_not_found",
    }
    ev = EvidenceProvenance.model_validate(payload)
    assert ev.subject_span is None and ev.object_span is None and ev.cue_span is None
    assert _wire(EvidenceProvenance.model_validate_json(ev.model_dump_json())) == payload


@pytest.mark.parametrize("reason", _UNVERIFIED_REASONS)
def test_every_unverified_reason_validates(reason: str) -> None:
    payload = demo.payload_045() | {"evidence_status": "unverified", "evidence_reason": reason}
    assert EvidenceProvenance.model_validate(payload).evidence_reason == reason


# ---------------------------------------------------------------------------
# The Literal sets — exactly the specified ones, strict
# ---------------------------------------------------------------------------


def test_literal_sets_are_exactly_the_adr_sets() -> None:
    assert EVIDENCE_STATUSES == ("verified", "unverified")
    assert EVIDENCE_REASONS == (
        "located",
        "quote_not_found",
        "surface_missing",
        "position_out_of_bounds",
        "no_evidence_returned",
        "ambiguous",
        "digest_mismatch",
    )
    assert typing.get_args(EvidenceStatus) == EVIDENCE_STATUSES
    assert typing.get_args(EvidenceReason) == EVIDENCE_REASONS
    for name in ("EvidenceStatus", "EvidenceReason", "EVIDENCE_STATUSES", "EVIDENCE_REASONS"):
        assert name in kgspin_interface.__all__
        assert getattr(kgspin_interface, name) is globals()[name]


def test_json_schema_pins_the_enums() -> None:
    props = EvidenceProvenance.model_json_schema()["properties"]

    def _enum(prop: dict) -> list[str]:
        return next(branch["enum"] for branch in prop["anyOf"] if "enum" in branch)

    assert _enum(props["evidence_status"]) == list(EVIDENCE_STATUSES)
    assert _enum(props["evidence_reason"]) == list(EVIDENCE_REASONS)


@pytest.mark.parametrize(
    "field, value",
    [
        ("evidence_status", "partially_verified"),
        ("evidence_status", "VERIFIED"),
        ("evidence_reason", "paraphrase"),
        ("evidence_reason", ""),
    ],
)
def test_values_outside_the_literal_sets_are_refused(field: str, value: str) -> None:
    payload = demo.payload_046() | {field: value}
    with pytest.raises(ValidationError):
        EvidenceProvenance.model_validate(payload)


# ---------------------------------------------------------------------------
# status ↔ reason ↔ span rules — MUST-FAIL
# ---------------------------------------------------------------------------


def test_reason_without_status_is_refused() -> None:
    payload = demo.payload_045() | {"evidence_reason": "located"}
    with pytest.raises(ValidationError, match="requires evidence_status"):
        EvidenceProvenance.model_validate(payload)


@pytest.mark.parametrize("status", EVIDENCE_STATUSES)
def test_status_without_reason_is_refused(status: str) -> None:
    payload = demo.payload_045() | {"evidence_status": status}
    with pytest.raises(ValidationError, match="requires an evidence_reason"):
        EvidenceProvenance.model_validate(payload)


@pytest.mark.parametrize("reason", _UNVERIFIED_REASONS)
def test_verified_requires_located(reason: str) -> None:
    payload = demo.payload_046() | {"evidence_reason": reason}
    with pytest.raises(ValidationError, match="requires evidence_reason='located'"):
        EvidenceProvenance.model_validate(payload)


def test_unverified_refuses_located() -> None:
    payload = demo.payload_045() | {"evidence_status": "unverified", "evidence_reason": "located"}
    with pytest.raises(ValidationError, match="'verified' reason"):
        EvidenceProvenance.model_validate(payload)


def test_verified_contradicts_unlocated_span_status() -> None:
    payload = {
        "source_span": {"char_start": 0, "char_end": 0},
        "source_sentence": demo.SENTENCE,
        "source_doc_id": "doc-0001",
        "span_status": "unlocated",
        "evidence_status": "verified",
        "evidence_reason": "located",
    }
    with pytest.raises(ValidationError, match="contradicts span_status='unlocated'"):
        EvidenceProvenance.model_validate(payload)


@pytest.mark.parametrize("name", ["subject_span", "object_span", "cue_span"])
def test_verified_part_span_must_lie_inside_source_span(name: str) -> None:
    payload = demo.payload_046() | {name: {"char_start": 0, "char_end": 5}}
    with pytest.raises(ValidationError, match=f"{name} 0-5 lies outside source_span"):
        EvidenceProvenance.model_validate(payload)


def test_unverified_part_spans_are_not_containment_checked() -> None:
    # surface_missing: a producer may record where it found a surface
    # elsewhere; containment is only promised by `verified`.
    payload = demo.payload_045() | {
        "evidence_status": "unverified",
        "evidence_reason": "surface_missing",
        "subject_span": {"char_start": 0, "char_end": 5},
    }
    assert EvidenceProvenance.model_validate(payload).subject_span == SourceSpan(
        char_start=0, char_end=5
    )


@pytest.mark.parametrize("source_span", [None, "absent"], ids=["null", "absent"])
def test_verified_record_without_source_span_is_refused(source_span) -> None:
    # `source_span` stays a REQUIRED SourceSpan, so the
    # containment check never sees None — field validation refuses it first.
    payload = demo.payload_046()
    if source_span == "absent":
        payload.pop("source_span")
    else:
        payload["source_span"] = None
    with pytest.raises(ValidationError, match="source_span"):
        EvidenceProvenance.model_validate(payload)


def test_part_spans_reuse_source_span_and_its_ordering_rule() -> None:
    for name in ("subject_span", "object_span", "cue_span"):
        annotation = EvidenceProvenance.model_fields[name].annotation
        assert set(typing.get_args(annotation)) == {SourceSpan, type(None)}
    payload = demo.payload_046() | {"cue_span": {"char_start": 40, "char_end": 32}}
    with pytest.raises(ValidationError, match="must be >="):
        EvidenceProvenance.model_validate(payload)
    payload = demo.payload_046() | {"cue_span": {"char_start": 32, "char_end": 45, "len": 13}}
    with pytest.raises(ValidationError):
        EvidenceProvenance.model_validate(payload)


def test_status_none_with_spans_is_allowed() -> None:
    # Spans are independent of validation: None status = not validated.
    payload = demo.payload_045() | {"subject_span": {"char_start": 20, "char_end": 31}}
    assert EvidenceProvenance.model_validate(payload).evidence_status is None


# ---------------------------------------------------------------------------
# Backward compatibility — a 0.45 payload validates unchanged
# ---------------------------------------------------------------------------


def test_045_payload_validates_unchanged() -> None:
    payload = demo.payload_045()
    ev = EvidenceProvenance.model_validate(payload)
    assert all(getattr(ev, k) is None for k in _NEW_KEYS)
    assert _wire(ev) == payload


def test_plain_dump_of_045_record_emits_no_046_key() -> None:
    # A reader on interface 0.45 is extra="forbid": even "evidence_status":
    # null would be refused, so a plain dump must omit the keys while None.
    ev = EvidenceProvenance.model_validate(demo.payload_045())
    assert not _NEW_KEYS & set(ev.model_dump())
    assert not _NEW_KEYS & set(json.loads(ev.model_dump_json()))
    assert set(
        EvidenceProvenance.model_json_schema(mode="serialization")["properties"]
    ) >= _NEW_KEYS


def test_plain_dump_keeps_only_the_set_046_keys() -> None:
    payload = demo.payload_045() | {"evidence_status": "unverified", "evidence_reason": "ambiguous"}
    dumped = EvidenceProvenance.model_validate(payload).model_dump(mode="json")
    assert dumped["evidence_status"] == "unverified"
    assert dumped["evidence_reason"] == "ambiguous"
    assert not {"subject_span", "object_span", "cue_span"} & set(dumped)


def test_pre_045_legacy_payload_still_validates() -> None:
    legacy = {
        "source_span": {"char_start": 0, "char_end": 11},
        "source_sentence": demo.SENTENCE,
        "source_doc_id": "doc-0001",
    }
    ev = EvidenceProvenance.model_validate(legacy)
    assert ev.span_status is None and ev.evidence_status is None
    assert _wire(ev) == legacy


# ---------------------------------------------------------------------------
# doc_text_digest — the sha256: convention, and the bare 0.45 form
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("digest", [f"sha256:{demo.HEX}", demo.HEX], ids=["prefixed", "bare"])
def test_kit_accepts_both_digest_forms(digest: str) -> None:
    payload = demo.payload_046() | {"doc_text_digest": digest}
    assert_evidence_span(payload, text=demo.TEXT)


def test_kit_still_catches_a_wrong_prefixed_digest() -> None:
    payload = demo.payload_046() | {"doc_text_digest": "sha256:" + "0" * 64}
    with pytest.raises(AssertionError, match="doc_text_digest"):
        assert_evidence_span(payload, text=demo.TEXT)


def test_demo_script_runs(capsys: pytest.CaptureFixture[str]) -> None:
    demo.main()
    out = capsys.readouterr().out
    assert "round-trip equal: True; wire == input: True" in out
    assert "0.46 keys in a plain model_dump_json(): []" in out
