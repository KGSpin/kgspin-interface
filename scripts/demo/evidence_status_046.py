"""Demo payloads for interface 0.46.0 — evidence status.

Prints two JSON payloads:

1. a 0.45-shaped ``EvidenceProvenance`` (span status, no evidence status),
   validating unchanged and dumping byte-identically — no 0.46 key appears;
2. a 0.46 ``EvidenceProvenance`` with every new field set
   (``evidence_status``, ``evidence_reason``, ``subject_span``,
   ``object_span``, ``cue_span``, plus the ``sha256:``-prefixed
   ``doc_text_digest``), round-tripped through JSON.

``tests/test_evidence_status_046.py`` exercises these same builders. All
values are synthetic placeholders, not any real organization or person.

    uv run python scripts/demo/evidence_status_046.py
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from kgspin_interface import __version__
from kgspin_interface.graph_store import EvidenceProvenance
from kgspin_interface.testing import assert_evidence_span

SENTENCE = "Pat Example was appointed Chief Example Officer of Example Org."
TEXT = f"Cover page.\nItem 1. {SENTENCE}\nSignatures.\n"
HEX = hashlib.sha256(TEXT.encode("utf-8")).hexdigest()

_START = TEXT.index(SENTENCE)

NEW_KEYS = ("evidence_status", "evidence_reason", "subject_span", "object_span", "cue_span")
"""The 0.46.0 keys on ``EvidenceProvenance``."""


def _span(needle: str) -> dict[str, int]:
    start = TEXT.index(needle, _START)
    return {"char_start": start, "char_end": start + len(needle)}


def payload_045() -> dict[str, Any]:
    """The 0.45.0 shape: span status + bare-hex digest, no evidence status."""
    return {
        "source_span": _span(SENTENCE),
        "source_sentence": SENTENCE,
        "source_doc_id": "doc-0001",
        "span_status": "located",
        "surface_span": {"char_start": 0, "char_end": 11},
        "doc_text_digest": HEX,
    }


def payload_046() -> dict[str, Any]:
    """Every 0.46.0 field set: a verified edge with its three part spans."""
    return payload_045() | {
        "doc_text_digest": f"sha256:{HEX}",
        "evidence_status": "verified",
        "evidence_reason": "located",
        "subject_span": _span("Pat Example"),
        "object_span": _span("Example Org"),
        "cue_span": _span("was appointed"),
    }


def main() -> None:
    print(f"kgspin_interface {__version__}\n")

    old = payload_045()
    ev = EvidenceProvenance.model_validate(old)
    dumped = ev.model_dump(mode="json", exclude_none=True)
    assert dumped == old, "0.45 payload did not round-trip unchanged"
    plain = json.loads(ev.model_dump_json())
    leaked = sorted(set(plain) & set(NEW_KEYS))
    assert not leaked, f"plain dump emitted 0.46 keys {leaked}"
    assert_evidence_span(ev, text=TEXT)
    print("## 1. 0.45-shaped payload — validates unchanged, plain dump emits no 0.46 key\n")
    print(json.dumps(dumped, indent=2))
    print(f"\n0.46 keys in a plain model_dump_json(): {leaked}")
    print(f"\nnew fields on the model: evidence_status={ev.evidence_status!r} "
          f"evidence_reason={ev.evidence_reason!r} subject_span={ev.subject_span!r} "
          f"object_span={ev.object_span!r} cue_span={ev.cue_span!r}")
    print(f"exclude_none dump == input: {dumped == old}\n")

    new = payload_046()
    ev2 = EvidenceProvenance.model_validate(new)
    wire = ev2.model_dump_json(exclude_none=True)
    again = EvidenceProvenance.model_validate_json(wire)
    assert again == ev2 and json.loads(wire) == new
    assert_evidence_span(ev2, text=TEXT)
    print("## 2. 0.46 payload — all new fields set, JSON round-trip\n")
    print(json.dumps(json.loads(wire), indent=2))
    for name in ("subject_span", "object_span", "cue_span"):
        s = getattr(again, name)
        print(f"{name}: TEXT[{s.char_start}:{s.char_end}] = {TEXT[s.char_start:s.char_end]!r}")
    print(f"round-trip equal: {again == ev2}; wire == input: {json.loads(wire) == new}")


if __name__ == "__main__":
    main()
