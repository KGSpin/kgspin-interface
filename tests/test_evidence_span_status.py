"""0.45.0 — ``EvidenceProvenance`` says how its span was located.

Acceptance map:

- AC1 — a round-trip per ``SpanStatus``; every validator rule (amendment 2)
  has a MUST-FAIL: ``unlocated`` not ``0–0``, ``unlocated`` with a
  ``surface_span``, ``ambiguous`` without / with too few ``occurrences``,
  ``located`` with ``occurrences`` > 1.
- AC2 — back-compat: a pre-0.45 payload validates unchanged, dumps no new
  key (even under a plain ``model_dump()``, so a pre-0.45 ``extra="forbid"``
  reader still accepts it), and ``span_status=None`` adds no restriction.
- AC3 — ``assert_evidence_span`` positive and MUST-FAIL tests.
- Amendment 3 (AC5) — the three demo payloads in ``demo-output.md`` are the
  ones exercised here (``_demo_payloads``), validated by the model and kit.
"""

from __future__ import annotations

import hashlib
import json

import pytest
from pydantic import ValidationError

import kgspin_interface
from kgspin_interface.graph_store import (
    EvidenceProvenance,
    RelationshipDetail,
    SourceSpan,
    SpanStatus,
)
from kgspin_interface.testing import assert_evidence_span

# A generic prepared text. The located sentence occurs once; the repeated
# name-only "sentence" occurs three times (a signature block); the third
# sentence is NOT in the text.
_LOCATED = "Pat Example was appointed Chief Example Officer of Example Org."
_REPEATED = "Pat Example"
_TEXT = (
    "Cover page.\n"
    f"{_REPEATED}\n"
    "Item 1.  Pat Example was appointed\n"
    "Chief Example Officer of Example Org.\n"
    f"Signatures. {_REPEATED}\n"
    f"{_REPEATED}\n"
)
_DIGEST = hashlib.sha256(_TEXT.encode("utf-8")).hexdigest()


def _span_of(needle_start: str, needle_end: str) -> dict[str, int]:
    start = _TEXT.index(needle_start)
    end = _TEXT.index(needle_end, start) + len(needle_end)
    return {"char_start": start, "char_end": end}


def _located() -> dict:
    return {
        "source_span": _span_of("Pat Example was appointed", "Example Org."),
        "source_sentence": _LOCATED,
        "source_doc_id": "doc-0001",
        "span_status": "located",
        "surface_span": {"char_start": 0, "char_end": 11},
        "doc_text_digest": _DIGEST,
    }


def _ambiguous() -> dict:
    start = _TEXT.index(_REPEATED)
    return {
        "source_span": {"char_start": start, "char_end": start + len(_REPEATED)},
        "source_sentence": _REPEATED,
        "source_doc_id": "doc-0001",
        "span_status": "ambiguous",
        "occurrences": 4,
        "surface_span": {"char_start": 0, "char_end": len(_REPEATED)},
        "doc_text_digest": _DIGEST,
    }


def _unlocated() -> dict:
    return {
        "source_span": {"char_start": 0, "char_end": 0},
        "source_sentence": "A sentence the prepared text does not contain.",
        "source_doc_id": "doc-0001",
        "span_status": "unlocated",
        "doc_text_digest": _DIGEST,
    }


def _legacy() -> dict:
    # The pre-0.45 shape the demo landing wrote: offsets INSIDE the sentence.
    return {
        "source_span": {"char_start": 0, "char_end": 11},
        "source_sentence": _LOCATED,
        "source_doc_id": "doc-0001",
    }


# ---------------------------------------------------------------------------
# AC1 — round-trip per status
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "factory, status",
    [(_located, SpanStatus.LOCATED), (_ambiguous, SpanStatus.AMBIGUOUS), (_unlocated, SpanStatus.UNLOCATED)],
    ids=["located", "ambiguous", "unlocated"],
)
def test_round_trip_per_status(factory, status) -> None:
    payload = factory()
    ev = EvidenceProvenance.model_validate(payload)
    assert ev.span_status is status
    wire = ev.model_dump(mode="json", exclude_none=True)
    assert wire == payload
    assert wire["span_status"] == status.value  # plain lowercase wire string
    again = EvidenceProvenance.model_validate_json(json.dumps(wire))
    assert again == ev


def test_span_status_wire_values() -> None:
    assert [s.value for s in SpanStatus] == ["located", "ambiguous", "unlocated"]
    assert "SpanStatus" in kgspin_interface.__all__
    assert kgspin_interface.SpanStatus is SpanStatus


def test_relationship_detail_carries_the_new_fields() -> None:
    detail = RelationshipDetail.model_validate(
        {
            "rel_id": "r1",
            "subject_id": "e1",
            "predicate": "example_predicate",
            "object_id": "e2",
            "provenance": _located(),
        }
    )
    assert detail.provenance is not None
    assert detail.provenance.span_status is SpanStatus.LOCATED


# ---------------------------------------------------------------------------
# AC1 / amendment 2 — every validator rule MUST-FAIL
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda p: p.update(source_span={"char_start": 0, "char_end": 5}), "requires source_span 0-0"),
        (lambda p: p.update(source_span={"char_start": 7, "char_end": 7}), "requires source_span 0-0"),
        (lambda p: p.update(surface_span={"char_start": 0, "char_end": 3}), "surface_span is allowed only"),
    ],
    ids=["unlocated-span-not-0-0", "unlocated-empty-span-not-at-0", "unlocated-with-surface-span"],
)
def test_unlocated_must_fail(mutate, message) -> None:
    payload = _unlocated()
    mutate(payload)
    with pytest.raises(ValidationError, match=message):
        EvidenceProvenance.model_validate(payload)


@pytest.mark.parametrize("occurrences", [None, 1], ids=["missing", "one"])
def test_ambiguous_without_enough_occurrences_must_fail(occurrences) -> None:
    payload = _ambiguous()
    payload.pop("occurrences")
    if occurrences is not None:
        payload["occurrences"] = occurrences
    with pytest.raises(ValidationError, match="requires occurrences >= 2"):
        EvidenceProvenance.model_validate(payload)


def test_located_with_repeated_occurrences_must_fail() -> None:
    payload = _located() | {"occurrences": 2}
    with pytest.raises(ValidationError, match="allows occurrences None or 1"):
        EvidenceProvenance.model_validate(payload)


def test_located_with_one_occurrence_is_fine() -> None:
    assert EvidenceProvenance.model_validate(_located() | {"occurrences": 1}).occurrences == 1


@pytest.mark.parametrize(
    "field, value",
    [("occurrences", 0), ("doc_text_digest", ""), ("span_status", "found")],
)
def test_field_level_bounds_must_fail(field, value) -> None:
    with pytest.raises(ValidationError):
        EvidenceProvenance.model_validate(_located() | {field: value})


# ---------------------------------------------------------------------------
# AC2 — back-compat: legacy payloads unchanged
# ---------------------------------------------------------------------------


def test_legacy_payload_validates_and_dumps_no_new_key() -> None:
    ev = EvidenceProvenance.model_validate(_legacy())
    assert ev.span_status is None
    assert ev.surface_span is None and ev.occurrences is None and ev.doc_text_digest is None
    assert ev.model_dump(mode="json", exclude_none=True) == _legacy()


def test_plain_dump_of_legacy_record_emits_no_new_key() -> None:
    # A reader on interface < 0.45.0 is extra="forbid": even "span_status":
    # null would be refused. Plain model_dump / model_dump_json must not emit
    # the new keys while they are None (the flags-OFF baseline also pins it).
    ev = EvidenceProvenance.model_validate(_legacy())
    new_keys = {"span_status", "surface_span", "occurrences", "doc_text_digest"}
    assert not new_keys & set(ev.model_dump())
    assert not new_keys & set(json.loads(ev.model_dump_json()))
    assert new_keys <= set(EvidenceProvenance.model_json_schema(mode="serialization")["properties"])


def test_plain_dump_keeps_the_new_keys_once_set() -> None:
    dumped = EvidenceProvenance.model_validate(_unlocated()).model_dump(mode="json")
    assert dumped["span_status"] == "unlocated"
    assert dumped["doc_text_digest"] == _DIGEST
    assert "surface_span" not in dumped and "occurrences" not in dumped


def test_legacy_status_none_adds_no_restriction() -> None:
    # None = legacy: occurrences / surface_span / any span are all accepted.
    payload = _legacy() | {
        "occurrences": 5,
        "surface_span": {"char_start": 0, "char_end": 3},
        "source_span": {"char_start": 3, "char_end": 9},
    }
    assert EvidenceProvenance.model_validate(payload).span_status is None


def test_source_span_stays_required() -> None:
    payload = _unlocated()
    payload.pop("source_span")
    with pytest.raises(ValidationError):
        EvidenceProvenance.model_validate(payload)


def test_source_span_model_is_unchanged() -> None:
    assert set(SourceSpan.model_fields) == {"char_start", "char_end"}


# ---------------------------------------------------------------------------
# AC3 — assert_evidence_span
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("factory", [_located, _ambiguous, _unlocated], ids=["located", "ambiguous", "unlocated"])
def test_kit_accepts_each_status_with_and_without_text(factory) -> None:
    payload = factory()
    assert assert_evidence_span(payload).span_status is not None
    assert assert_evidence_span(payload, text=_TEXT) == EvidenceProvenance.model_validate(payload)
    assert assert_evidence_span(json.dumps(payload), text=_TEXT).span_status is not None
    assert assert_evidence_span(EvidenceProvenance.model_validate(payload), text=_TEXT)


def test_kit_located_matches_up_to_whitespace() -> None:
    # The prepared text breaks the sentence over a newline, doubles a space
    # and carries a non-breaking space; the sentence has none of them.
    sliced = _TEXT[_located()["source_span"]["char_start"] : _located()["source_span"]["char_end"]]
    assert sliced != _LOCATED
    assert_evidence_span(_located(), text=_TEXT)


def test_kit_legacy_must_fail() -> None:
    with pytest.raises(AssertionError, match="legacy record"):
        assert_evidence_span(_legacy())


def test_kit_wrong_slice_must_fail() -> None:
    payload = _located()
    payload["source_span"] = {"char_start": 0, "char_end": 11}  # "Cover page."
    with pytest.raises(AssertionError, match="does not equal source_sentence"):
        assert_evidence_span(payload, text=_TEXT)


def test_kit_sentence_relative_span_must_fail() -> None:
    # The pre-0.45.0 defect: a surface span inside the sentence, labelled located.
    payload = _located() | {"source_span": {"char_start": 0, "char_end": 11}}
    with pytest.raises(AssertionError, match="does not equal source_sentence"):
        assert_evidence_span(payload, text=_TEXT)


def test_kit_span_past_text_must_fail() -> None:
    payload = _located() | {"source_span": {"char_start": 5, "char_end": len(_TEXT) + 1}}
    with pytest.raises(AssertionError, match="runs past the text"):
        assert_evidence_span(payload, text=_TEXT)


def test_kit_digest_mismatch_must_fail() -> None:
    with pytest.raises(AssertionError, match="is not the given text's sha256"):
        assert_evidence_span(_located(), text=_TEXT + "x")


def test_kit_empty_located_span_must_fail() -> None:
    payload = _located() | {"source_span": {"char_start": 4, "char_end": 4}}
    with pytest.raises(AssertionError, match="is empty"):
        assert_evidence_span(payload)


def test_kit_surface_span_past_sentence_must_fail() -> None:
    payload = _located() | {"surface_span": {"char_start": 0, "char_end": len(_LOCATED) + 1}}
    with pytest.raises(AssertionError, match="runs past source_sentence"):
        assert_evidence_span(payload)


def test_kit_model_invariant_must_fail_even_via_model_construct() -> None:
    bad = EvidenceProvenance.model_construct(
        source_span=SourceSpan(char_start=0, char_end=5),
        source_sentence="x",
        source_doc_id="doc-0001",
        span_status=SpanStatus.UNLOCATED,
    )
    with pytest.raises(AssertionError, match="not a valid EvidenceProvenance"):
        assert_evidence_span(bad)


def test_kit_is_exported() -> None:
    from kgspin_interface import testing

    assert "assert_evidence_span" in testing.__all__
