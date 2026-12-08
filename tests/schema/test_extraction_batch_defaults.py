"""Empty/absent default enforcement for the extraction-batch fields.

The contract under test: with a flag OFF, its fields are **physically absent**
from the serialized payload — not present-and-null. Plus combinatorial
coverage (four orthogonal flags share one payload surface, so per-flag tests
cannot prove orthogonality) and absent-vs-None input handling.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from kgspin_interface.config.flags import EXTRACTION_FLAG_NAMES, ExtractionFlags
from kgspin_interface.graph_store import (
    Entity,
    EvidenceProvenance,
    GraphView,
    Relationship,
    RelationshipDetail,
    SourceSpan,
)
from kgspin_interface.serializers.defaults import (
    GATED_FIELDS,
    gated_field_names,
    serialize_gated,
    strip_gated,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_BASELINE = _REPO_ROOT / "tests" / "fixtures" / "baseline-pre-batch.json"
_BASELINE_SHA = _REPO_ROOT / "tests" / "fixtures" / "baseline-pre-batch.json.sha256"
_SERIALIZE_MAXIMAL = _REPO_ROOT / "scripts" / "demo" / "serialize_maximal.py"

_ALL_GATED = gated_field_names()

_STAMP = {"source_record_id": "r1", "extracted_at": "2026-08-11"}
_SEMANTICS = {"polarity": "negative", "modality": "hypothetical"}
_METADATA = {"type_name": "company", "payload": {"k": "v"}}


def _populated_entity() -> Entity:
    return Entity(
        entity_id="e1",
        entity_type="company",
        name="Acme",
        valid_from="2019-04-01",
        transaction_time="2026-08-11T12:00:00+00:00",
        assertion_time="2026-02-14",
        provenance_stamp={"name": _STAMP},
        typed_metadata=_METADATA,
    )


def _populated_detail() -> RelationshipDetail:
    return RelationshipDetail(
        rel_id="r1",
        subject_id="e1",
        predicate="acquired",
        object_id="e2",
        provenance=EvidenceProvenance(
            source_span=SourceSpan(char_start=0, char_end=5),
            source_sentence="Acme acquired Beta.",
            source_doc_id="doc-1",
            transaction_time="2026-08-11T12:00:00+00:00",
            provenance_stamp={"source_sentence": _STAMP},
        ),
        transaction_time="2026-08-11T12:00:00+00:00",
        assertion_time="2026-02-14",
        provenance_stamp={"predicate": _STAMP},
        assertion_semantics=_SEMANTICS,
        typed_metadata={"type_name": "acquired", "payload": {"k": "v"}},
    )


def _keys_at_every_level(node: Any) -> set[str]:
    """Every mapping key anywhere in the structure."""
    found: set[str] = set()
    if isinstance(node, dict):
        for key, value in node.items():
            found.add(key)
            found |= _keys_at_every_level(value)
    elif isinstance(node, list):
        for item in node:
            found |= _keys_at_every_level(item)
    return found


# ---------------------------------------------------------------------------
# 1. Flag-OFF byte-identical contract (Test Plan §1, AC "Empty/absent default")
# ---------------------------------------------------------------------------


def test_flags_off_output_is_byte_identical_to_committed_baseline() -> None:
    """`serialize_maximal.py --flags OFF` == the committed baseline, byte for byte."""
    completed = subprocess.run(  # noqa: S603
        [sys.executable, str(_SERIALIZE_MAXIMAL), "--flags", "OFF"],
        capture_output=True,
        text=True,
        check=True,
        cwd=_REPO_ROOT,
    )
    assert completed.stdout == _BASELINE.read_text(encoding="utf-8")


def test_flags_off_sha256_matches_committed_hash() -> None:
    completed = subprocess.run(  # noqa: S603
        [sys.executable, str(_SERIALIZE_MAXIMAL), "--flags", "OFF"],
        capture_output=True,
        text=True,
        check=True,
        cwd=_REPO_ROOT,
    )
    actual = hashlib.sha256(completed.stdout.encode("utf-8")).hexdigest()
    expected = _BASELINE_SHA.read_text(encoding="utf-8").split()[0]
    assert actual == expected, (
        f"flag-OFF payload hash {actual} != committed baseline {expected}"
    )


def test_committed_baseline_contains_no_batch_key() -> None:
    """Guards the fixture itself — a baseline carrying a new key is worthless."""
    baseline = json.loads(_BASELINE.read_text(encoding="utf-8"))
    assert _keys_at_every_level(baseline) & _ALL_GATED == set()


# ---------------------------------------------------------------------------
# 2. Flag-ON unary round-trip (Test Plan §2)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("flag_name", EXTRACTION_FLAG_NAMES)
def test_single_flag_on_surfaces_only_its_own_fields(flag_name: str) -> None:
    """One flag ON ⇒ exactly that flag's fields appear; the others stay absent."""
    attr = flag_name.removeprefix("extraction.")
    payload = serialize_gated(_populated_detail(), ExtractionFlags(**{attr: True}))
    present = _keys_at_every_level(payload) & _ALL_GATED
    assert present == GATED_FIELDS[flag_name], (
        f"{flag_name} ON surfaced {sorted(present)}, "
        f"expected {sorted(GATED_FIELDS[flag_name])}"
    )


@pytest.mark.parametrize("flag_name", EXTRACTION_FLAG_NAMES)
def test_single_flag_round_trips_through_json(flag_name: str) -> None:
    """Serialize → JSON → re-validate → the values survive intact."""
    attr = flag_name.removeprefix("extraction.")
    original = _populated_detail()
    payload = serialize_gated(original, ExtractionFlags(**{attr: True}))
    restored = RelationshipDetail.model_validate(json.loads(json.dumps(payload)))
    for field in GATED_FIELDS[flag_name]:
        assert getattr(restored, field) == getattr(original, field)


# ---------------------------------------------------------------------------
# 3. Multi-flag combinatorial serialization
# ---------------------------------------------------------------------------


def test_combinatorial_serialization() -> None:
    """Full 2^4 matrix: no cross-field contamination, no empty-structure leakage.

    The plan's matrix is {ALL_OFF, ALL_ON, (ON,ON,OFF,OFF), (OFF,OFF,ON,ON)};
    all sixteen cells are cheap, so all sixteen run. Emits
    `combinatorial_leak_count = 0` per cell — a leak is any gated key present
    whose flag is OFF, or any present-but-empty gated key.
    """
    detail = _populated_detail()
    total_leaks = 0

    for states in itertools.product([False, True], repeat=len(EXTRACTION_FLAG_NAMES)):
        flags = ExtractionFlags(
            **{
                name.removeprefix("extraction."): state
                for name, state in zip(EXTRACTION_FLAG_NAMES, states, strict=True)
            }
        )
        payload = serialize_gated(detail, flags)

        expected = {
            field
            for name, state in zip(EXTRACTION_FLAG_NAMES, states, strict=True)
            if state
            for field in GATED_FIELDS[name]
        }
        present = _keys_at_every_level(payload) & _ALL_GATED

        leaks = present - expected
        # An ON flag whose field is populated must actually appear; and no key
        # may arrive carrying an empty structure.
        empties = {
            key
            for key, value in payload.items()
            if key in _ALL_GATED and value in (None, {}, [])
        }
        combinatorial_leak_count = len(leaks) + len(empties)
        total_leaks += combinatorial_leak_count

        assert combinatorial_leak_count == 0, (
            f"cell {flags.as_mapping()}: combinatorial_leak_count = "
            f"{combinatorial_leak_count} (leaked {sorted(leaks)}, "
            f"empty {sorted(empties)})"
        )

    assert total_leaks == 0


def test_all_on_is_a_superset_of_every_partial_state() -> None:
    """Turning a second flag on never removes the first flag's keys."""
    detail = _populated_detail()
    all_on_keys = _keys_at_every_level(serialize_gated(detail, ExtractionFlags.all_on()))
    for flag_name in EXTRACTION_FLAG_NAMES:
        attr = flag_name.removeprefix("extraction.")
        single = _keys_at_every_level(
            serialize_gated(detail, ExtractionFlags(**{attr: True}))
        )
        assert single <= all_on_keys


def test_nested_dtos_are_gated_too() -> None:
    """A gated key one level down must not survive a top-level-only strip."""
    detail = _populated_detail()
    off = serialize_gated(detail, ExtractionFlags())
    assert off["provenance"].get("provenance_stamp") is None
    assert "provenance_stamp" not in off["provenance"]

    view = GraphView(entities=[_populated_entity()], relationships=[])
    off_view = serialize_gated(view, ExtractionFlags())
    assert _keys_at_every_level(off_view) & _ALL_GATED == set()


# ---------------------------------------------------------------------------
# 4. Absent-vs-None input handling
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("flag_name", EXTRACTION_FLAG_NAMES)
def test_omitted_and_explicit_none_serialize_identically(flag_name: str) -> None:
    """Field omitted entirely == field passed as None, with the flag OFF."""
    omitted = Entity(entity_id="e1", entity_type="company", name="Acme")
    explicit = Entity(
        entity_id="e1",
        entity_type="company",
        name="Acme",
        transaction_time=None,
        assertion_time=None,
        provenance_stamp=None,
        typed_metadata=None,
    )
    attr = flag_name.removeprefix("extraction.")
    flags = ExtractionFlags(**{attr: True})

    # Identical both with the flag OFF and with it ON — an ON flag over
    # unpopulated data must not perturb the payload either.
    assert serialize_gated(omitted) == serialize_gated(explicit)
    assert serialize_gated(omitted, flags) == serialize_gated(explicit, flags)


def test_new_keys_are_physically_absent_not_null() -> None:
    """The literal AC assertion: the intersection with the new key set is empty."""
    output = json.dumps(serialize_gated(_populated_detail()))
    keys = set(json.loads(output).keys())
    assert keys.intersection(
        {
            "valid_time",
            "transaction_time",
            "assertion_time",
            "provenance_stamp",
            "assertion_modality",
            "assertion_semantics",
            "typed_metadata",
        }
    ) == set()


def test_valid_from_and_valid_to_are_never_gated() -> None:
    """The accepted valid-time axis stays visible.

    The extraction-batch flags extend the master-data temporal DTOs; gating the fields
    it already shipped would hide an accepted contract behind a new flag and
    break every consumer reading them today.
    """
    assert "valid_from" not in _ALL_GATED
    assert "valid_to" not in _ALL_GATED
    off = serialize_gated(_populated_entity())
    assert off["valid_from"] == "2019-04-01"
    assert "valid_to" in off


def test_all_null_containers_never_leak_even_with_flag_on() -> None:
    """A wholly-null container is dropped rather than emitted as `{...: null}`."""
    entity = Entity(
        entity_id="e1",
        entity_type="company",
        name="Acme",
        provenance_stamp={"name": {}},
    )
    on = serialize_gated(entity, ExtractionFlags.all_on())
    assert "provenance_stamp" not in on


def test_container_carrying_only_type_name_is_kept() -> None:
    """The other side of the emptiness rule — set data is never silently dropped.

    `type_name` is content: "company-type metadata, currently unpopulated" is
    a different claim from "no metadata", and the serializer must not collapse
    the two. Only wholly-null containers go.
    """
    entity = Entity(
        entity_id="e1",
        entity_type="company",
        name="Acme",
        typed_metadata={"type_name": "company"},
    )
    on = serialize_gated(entity, ExtractionFlags.all_on())
    assert on["typed_metadata"]["type_name"] == "company"
    assert on["typed_metadata"]["payload"] is None
    # …and it is still gated: OFF means absent regardless of content.
    assert "typed_metadata" not in serialize_gated(entity)


# ---------------------------------------------------------------------------
# 5. strip_gated parity + defaults
# ---------------------------------------------------------------------------


def test_strip_gated_matches_serialize_gated() -> None:
    detail = _populated_detail()
    flags = ExtractionFlags(wg9_temporal=True)
    assert strip_gated(detail.model_dump(mode="json"), flags) == serialize_gated(
        detail, flags
    )


def test_serialize_gated_defaults_to_all_off() -> None:
    """Forgetting the flags argument yields the conservative contract."""
    detail = _populated_detail()
    assert serialize_gated(detail) == serialize_gated(detail, ExtractionFlags())


def test_ungated_models_pass_through_unchanged() -> None:
    """Safe to call on a DTO that carries no gated field."""
    span = SourceSpan(char_start=1, char_end=2)
    assert serialize_gated(span) == span.model_dump(mode="json")


def test_relationship_light_edge_gating() -> None:
    rel = Relationship(
        rel_id="r1",
        subject_id="e1",
        predicate="acquired",
        object_id="e2",
        assertion_semantics=_SEMANTICS,
    )
    assert "assertion_semantics" not in serialize_gated(rel)
    on = serialize_gated(rel, ExtractionFlags(wg11_assertion=True))
    assert on["assertion_semantics"]["polarity"] == "negative"
    assert on["assertion_semantics"]["modality"] == "hypothetical"
    # Unassessed axis stays null inside the container — the container is
    # gated as a unit, its interior is not re-gated.
    assert on["assertion_semantics"]["quantification"] is None
