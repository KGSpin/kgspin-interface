"""tuning.py: TuningRunMetadata + GoldData union."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import TypeAdapter, ValidationError

from kgspin_interface.resources import FilePointer
from kgspin_interface.tuning import (
    GoldDataInline,
    GoldDataNone,
    GoldDataRegistered,
    TuningRunGoldData,
    TuningRunInputs,
    TuningRunMetadata,
    TuningRunOutputs,
    TuningRunStatus,
)

GOLD_ADAPTER: TypeAdapter[TuningRunGoldData] = TypeAdapter(TuningRunGoldData)


def _now() -> datetime:
    return datetime(2026, 4, 16, 14, 30, 0, tzinfo=UTC)


def test_gold_data_registered_validates() -> None:
    g = GOLD_ADAPTER.validate_python(
        {"kind": "registered", "id": "gold_data_set:abc"}
    )
    assert isinstance(g, GoldDataRegistered)
    assert g.id == "gold_data_set:abc"


def test_gold_data_inline_validates() -> None:
    g = GOLD_ADAPTER.validate_python(
        {"kind": "inline", "value": {"triples": []}}
    )
    assert isinstance(g, GoldDataInline)


def test_gold_data_none_validates() -> None:
    g = GOLD_ADAPTER.validate_python(
        {"kind": "none", "note": "sensitivity sweep"}
    )
    assert isinstance(g, GoldDataNone)
    assert g.note == "sensitivity sweep"


def test_gold_data_discriminator_rejects_unknown_kind() -> None:
    with pytest.raises(ValidationError):
        GOLD_ADAPTER.validate_python({"kind": "made_up", "value": {}})


def test_tuning_run_metadata_round_trips() -> None:
    run = TuningRunMetadata(
        tuner_version="example-tuner@0.5.0",
        started_at=_now(),
        inputs=TuningRunInputs(
            source_bundle_ids=("bundle_source:abc",),
            corpus_document_ids=("corpus:financial:sec:xyz",),
            gold_data=GoldDataNone(note="no gold"),
            rubric={"metric": "f1"},
            params={"lr": 1e-4},
        ),
    )
    assert run.status == TuningRunStatus.RUNNING
    assert run.finished_at is None
    # Immutable
    with pytest.raises(ValidationError):
        run.status = TuningRunStatus.SUCCEEDED  # type: ignore[misc]


def test_tuning_run_outputs_default_empty() -> None:
    outs = TuningRunOutputs()
    assert outs.compiled_bundle_ids == ()


def test_tuning_run_metadata_accepts_logs_pointer() -> None:
    run = TuningRunMetadata(
        tuner_version="t",
        started_at=_now(),
        inputs=TuningRunInputs(gold_data=GoldDataNone()),
        logs_pointer=FilePointer(value="/logs/run.log"),
    )
    assert run.logs_pointer is not None
    assert run.logs_pointer.value == "/logs/run.log"


def test_safe_for_export_excludes_rubric_and_params() -> None:
    """Rubric and params may contain secrets — confirm they're
    excluded from admin's export-safe field set."""
    safe = TuningRunMetadata.safe_for_export_fields()
    assert "inputs.rubric" not in safe
    assert "inputs.params" not in safe
    # But source_bundle_ids + corpus_document_ids are included
    assert "inputs.source_bundle_ids" in safe
    assert "inputs.corpus_document_ids" in safe


def test_tuning_run_metadata_rejects_extra_fields() -> None:
    with pytest.raises(ValidationError):
        TuningRunMetadata(  # type: ignore[call-arg]
            tuner_version="t",
            started_at=_now(),
            inputs=TuningRunInputs(gold_data=GoldDataNone()),
            smuggled="nope",
        )
