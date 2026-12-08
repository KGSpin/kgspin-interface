"""TuningRunMetadata types — owned by the registry, populated by
whatever runs the fitting workflow (an agent, a UI, a person).

`TuningRunGoldData` is a discriminated union — a tuning run may refer
to registered gold data by id, include it inline (small sets only, at
operator discretion), or declare there is no gold data (e.g. a
sensitivity sweep where the gold set is ephemeral).
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from kgspin_interface.provenance import ProvenanceTriple
from kgspin_interface.resources import Pointer


class TuningRunStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


# ------------- Gold data discriminated union -------------


class _GoldDataBase(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class GoldDataRegistered(_GoldDataBase):
    """Reference to a `gold_data_set` resource in the registry.

    `gold_data_set` is not yet a live resource kind. This discriminator
    value reserves the shape.
    """

    kind: Literal["registered"] = "registered"
    id: str


class GoldDataInline(_GoldDataBase):
    """Small gold sets included inline in the tuning-run record.

    Operator judgment on what fits inline — guidance: under ~1KB
    serialized. Larger sets should be registered via `GoldDataRegistered`.
    """

    kind: Literal["inline"] = "inline"
    value: dict[str, Any]


class GoldDataNone(_GoldDataBase):
    """Explicit assertion that the tuning run has no gold data
    (e.g. a sensitivity sweep, a synthetic-data exploration)."""

    kind: Literal["none"] = "none"
    note: str = ""


TuningRunGoldData = Annotated[
    GoldDataRegistered | GoldDataInline | GoldDataNone,
    Field(discriminator="kind"),
]


# ------------- TuningRun inputs + outputs + metadata -------------


class TuningRunInputs(BaseModel):
    """Inputs that determined the tuning run. Immutable after
    registration — represents what the workflow was given."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_bundle_ids: tuple[str, ...] = ()
    corpus_document_ids: tuple[str, ...] = ()
    gold_data: TuningRunGoldData
    rubric: dict[str, Any] = Field(default_factory=dict)
    params: dict[str, Any] = Field(default_factory=dict)


class TuningRunOutputs(BaseModel):
    """Resources produced by the tuning run. Starts empty and grows
    as the run proceeds; terminal state is immutable."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    compiled_bundle_ids: tuple[str, ...] = ()


class TuningRunMetadata(BaseModel):
    """Full tuning-run record — registered as a `tuning_run` resource
    (the sole resource kind that may have `pointer=None`, since the
    run itself has no single artifact; compiled bundles produced by
    the run are separate registered resources).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    tuner_version: str
    started_at: datetime
    finished_at: datetime | None = None
    status: TuningRunStatus = TuningRunStatus.RUNNING
    inputs: TuningRunInputs
    outputs: TuningRunOutputs = Field(default_factory=TuningRunOutputs)
    logs_pointer: Pointer | None = None
    # Optional typed carriage
    # of the fleet identity triple {code_sha, bundle_version,
    # pipeline_version} for workflow run artifacts. Lets a workflow's
    # pre-flight build-validity gates become generic library checks
    # (refuse a comparison whose two runs carry mismatched triples)
    # instead of ad-hoc scripts. Optional while consumers adopt it.
    provenance_triple: ProvenanceTriple | None = None

    @classmethod
    def safe_for_export_fields(cls) -> frozenset[str]:
        """Fields safe to render in admin's doctor / HITL export.

        `inputs.rubric` and `inputs.params` are **intentionally
        excluded** — they may contain secrets (API tokens, connection
        strings) or operator PII.
        """
        return frozenset(
            {
                "tuner_version",
                "started_at",
                "finished_at",
                "status",
                "inputs.source_bundle_ids",
                "inputs.corpus_document_ids",
                "outputs",
                "logs_pointer",
                "provenance_triple",
            }
        )
