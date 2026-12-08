"""The promotion receipt and the prod pointer (0.55.0).

``promote`` moves a domain's prod pointer to a new
:class:`~kgspin_interface.master_snapshot.MasterSnapshot` and writes a
:class:`PromotionReceipt`. A candidate the floor refuses gets a receipt too, with
``outcome == "refused"``, so the refusal is on record.

## What this module is, and what it is not

- **The receipt is a record, not a gate.** It holds the approver's recorded words and
  session id (:class:`PromotionApproval`, the approval record) as data. Nothing here
  checks an authorization or creates a human gate. A ``promoted`` receipt must carry
  the approval, so that every promotion has its approval on record.
- **The snapshot id stays the ONLY master key**. The receipt carries
  ``rule_version``, ``parent_snapshot`` and ``domain`` as evidence about the snapshot;
  :func:`check_receipt_against_manifest` checks them against the manifest. Retention by
  reference and every lookup key on ``snapshot_id`` / ``receipt_id`` only.
- **The floor is computed by the promoting workflow.** :class:`PromotionFloorRow` checks internal
  consistency only: ``per_candidate_confidence == 1 - familywise_alpha / m`` (an
  unadjusted bound for m > 1 is unrepresentable) and ``verdict == "pass"``
  exactly when ``upper_bound <= threshold``. The interface never computes the
  Clopper–Pearson bound: one rule lives in one place.
- **The chain rule is enforced by the adapter's ``promote``**. The receipt records
  ``parent_snapshot`` and ``current_before``; :func:`check_promotion_chain` is the one
  pure check every consumer applies. The model cannot see the live pointer, so it does
  not refuse a chain break by itself.
- **One id rule.** :func:`promotion_receipt_id` is the full SHA-256 of the canonical
  receipt without its own id and without ``None`` fields, through
  :func:`~kgspin_interface.hashing.sha256_hex`. A stated id that differs is refused.
- **One pointer shape.** :class:`MasterCurrentPointer` is the prod pointer the adapter
  writes, blueprint's ``@current`` resolution reads and the promoting workflow's handshake checks.
  Blueprint's file schema mirrors it.
- **Domain-agnostic.** Domains, candidates, document ids, roles and escalations are
  open strings.
- Frozen + ``extra="forbid"`` throughout.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from kgspin_interface.exceptions import UnknownFormatVersion
from kgspin_interface.hashing import sha256_hex
from kgspin_interface.master_snapshot import MasterSnapshot, _hash_field, _identity_field
from kgspin_interface.provenance import ProvenanceTriple, check_master_version

PROMOTION_RECEIPT_FORMAT_VERSION = 1
"""The highest :attr:`PromotionReceipt.format_version` this reader knows."""

FLOOR_METHOD_CLOPPER_PEARSON_ONE_SIDED = "clopper_pearson_one_sided"

PromotionOutcome = Literal["promoted", "refused"]
FloorVerdict = Literal["pass", "inconclusive"]
SampleLabel = Literal["in_sample", "out_of_sample"]
PowerLabel = Literal["descriptive", "powered"]
OverlapCheck = Literal["PASS", "FAIL"]

#: Fields that never enter :func:`promotion_receipt_id`. Read by the drift kit.
RECEIPT_ID_EXCLUDED_FIELDS: tuple[str, ...] = ("receipt_id",)

_FLOAT_TOLERANCE = 1e-12


def _sorted_unique_ids(value: tuple[str, ...], name: str) -> tuple[str, ...]:
    for item in value:
        if not item.strip():
            raise ValueError(f"{name} holds a blank id")
    duplicates = sorted({v for v in value if value.count(v) > 1})
    if duplicates:
        raise ValueError(f"{name} repeats id(s) {duplicates}")
    return tuple(sorted(value))


class PromotionApproval(BaseModel):
    """The approver's recorded words and session id.

    The recorder records them verbatim, dated, with the exact scope confirmed back to
    the approver, the recorder's role, and the session id. A data shape, never a gate.
    Every string follows the :class:`~kgspin_interface.provenance.ProvenanceTriple`
    sentinel discipline (non-blank, never a silent constant like ``"unknown"``);
    ``recorded_at`` is timezone-aware and stored in UTC.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    approver_role: str = Field(description="Who approved (a role); open string.")
    words: str = Field(description="The approver's words, verbatim.")
    scope: str = Field(description="The exact scope confirmed back to the approver.")
    recorded_by: str = Field(description="Who recorded the words; open string.")
    session_id: str = Field(description="The session the words were given in.")
    recorded_at: datetime = Field(description="When the words were recorded (tz-aware, UTC).")
    ruling_ref: str | None = Field(
        default=None, description="A reference to the decision record, if any."
    )

    @field_validator("approver_role", "words", "scope", "recorded_by", "session_id")
    @classmethod
    def _sentinels(cls, value: str, info: Any) -> str:
        return _identity_field(value, f"PromotionApproval.{info.field_name}")

    @field_validator("ruling_ref")
    @classmethod
    def _optional_sentinel(cls, value: str | None) -> str | None:
        return None if value is None else _identity_field(value, "PromotionApproval.ruling_ref")

    @field_validator("recorded_at")
    @classmethod
    def _aware_utc(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("PromotionApproval.recorded_at must be timezone-aware")
        return value.astimezone(UTC)


class PromotionFloorRow(BaseModel):
    """The promotion floor's evidence for one candidate entry.

    ``fired_documents`` is n (distinct documents in which the candidate fired) and
    ``confirmed_contexts`` k (0 ≤ k ≤ n). ``m`` is the queue depth the family-wise
    ``familywise_alpha`` is split over. The validators check consistency only; the
    promoting workflow computes ``upper_bound`` (module docstring).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    candidate: str = Field(description="The candidate entry's key; open string.")
    fired_documents: int = Field(ge=0, description="n: distinct documents it fired in.")
    confirmed_contexts: int = Field(ge=0, description="k: confirmed contexts, 0 <= k <= n.")
    m: int = Field(ge=1, description="Queue depth the family-wise alpha is split over.")
    familywise_alpha: float = Field(gt=0, lt=1, description="Family-wise alpha (0.05).")
    per_candidate_confidence: float = Field(
        gt=0, lt=1, description="Must equal 1 - familywise_alpha / m."
    )
    method: Literal["clopper_pearson_one_sided"] = Field(
        description="The exact-interval method the promoting workflow used."
    )
    upper_bound: float = Field(ge=0, le=1, description="The one-sided upper bound (promoting workflow).")
    threshold: float = Field(gt=0, le=1, description="The floor threshold (0.10).")
    verdict: FloorVerdict = Field(description="'pass' exactly when upper_bound <= threshold.")

    @field_validator("candidate")
    @classmethod
    def _candidate(cls, value: str) -> str:
        return _identity_field(value, "PromotionFloorRow.candidate")

    @model_validator(mode="after")
    def _consistent(self) -> PromotionFloorRow:
        if self.confirmed_contexts > self.fired_documents:
            raise ValueError(
                f"PromotionFloorRow {self.candidate!r}: confirmed_contexts (k="
                f"{self.confirmed_contexts}) exceeds fired_documents (n={self.fired_documents})"
            )
        expected = 1 - self.familywise_alpha / self.m
        if not math.isclose(self.per_candidate_confidence, expected,
                            rel_tol=0, abs_tol=_FLOAT_TOLERANCE):
            raise ValueError(
                f"PromotionFloorRow {self.candidate!r}: per_candidate_confidence "
                f"{self.per_candidate_confidence!r} is not 1 - {self.familywise_alpha:g}/"
                f"{self.m} = {expected:.6f}; an unadjusted bound cannot be recorded"
            )
        passes = self.upper_bound <= self.threshold
        if passes != (self.verdict == "pass"):
            raise ValueError(
                f"PromotionFloorRow {self.candidate!r}: verdict {self.verdict!r} contradicts "
                f"upper_bound {self.upper_bound!r} vs threshold {self.threshold!r} "
                f"('pass' exactly when upper_bound <= threshold)"
            )
        return self


class PromotionReadoutRef(BaseModel):
    """The readout a receipt cites: its path and the SHA-256 of its bytes. The
    readout carries the full bootstrap interval and the recall-cost audit."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    path: str = Field(description="Where the readout lives; open string.")
    sha256: str = Field(description="sha256_file of the readout (64 hex).")

    @field_validator("path")
    @classmethod
    def _path(cls, value: str) -> str:
        return _identity_field(value, "PromotionReadoutRef.path")

    @field_validator("sha256")
    @classmethod
    def _sha(cls, value: str) -> str:
        return _hash_field(value, "PromotionReadoutRef.sha256")


class _PromotionReceiptBody(BaseModel):
    """Every receipt field but the id. :meth:`PromotionReceipt.seal` validates one and
    derives the id from it; it is never a wire shape on its own."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    format_version: int = Field(default=PROMOTION_RECEIPT_FORMAT_VERSION, ge=1)
    outcome: PromotionOutcome = Field(description="'promoted' (pointer moved) or 'refused'.")
    domain: str = Field(description="The master domain whose pointer this concerns.")
    snapshot_id: str = Field(description="The snapshot promoted (or refused), 64 hex.")
    parent_snapshot: str | None = Field(
        description="The snapshot's parent (64 hex); None on a domain's first promotion."
    )
    rule_version: str = Field(description="The snapshot's resolution-rule version.")
    current_before: str | None = Field(
        description="The pointer value this replaces (64 hex); None while CURRENT is unset."
    )
    floor: tuple[PromotionFloorRow, ...] = Field(
        min_length=1, description="One row per candidate entry; stored sorted by candidate."
    )
    discovery_doc_ids: tuple[str, ...] = Field(
        description="Documents the candidates were discovered on; stored sorted, unique."
    )
    measurement_doc_ids: tuple[str, ...] = Field(
        min_length=1, description="Documents the round measured on; stored sorted, unique."
    )
    sample: SampleLabel = Field(description="IN-SAMPLE or OUT-OF-SAMPLE (goal constraint 6).")
    power: PowerLabel = Field(description="DESCRIPTIVE or POWERED (goal constraint 6).")
    overlap_check: OverlapCheck = Field(description="The holdout_overlap_check result.")
    round_triple: ProvenanceTriple = Field(description="The measuring round's triple.")
    round_master_version: str = Field(description="The round's master version; == snapshot_id.")
    baseline_master_version: str = Field(description="The paired baseline's master version.")
    readout_ref: PromotionReadoutRef = Field(description="The readout (path + sha256).")
    recall_cost_edges_removed: int = Field(ge=0, description="Edges the promotion removes.")
    escalations: tuple[str, ...] = Field(
        default=(), description="Escalations raised; recorded, not enforced. Stored sorted."
    )
    approval: PromotionApproval | None = Field(
        default=None, description="Required when promoted; may be absent when refused."
    )
    refusal_reason: str | None = Field(
        default=None, description="Required (non-blank) when refused; absent when promoted."
    )

    @model_validator(mode="before")
    @classmethod
    def _gate_format(cls, data: object) -> object:
        if isinstance(data, dict):
            version = data.get("format_version", PROMOTION_RECEIPT_FORMAT_VERSION)
            if (isinstance(version, int) and not isinstance(version, bool)
                    and version > PROMOTION_RECEIPT_FORMAT_VERSION):
                raise UnknownFormatVersion(version, PROMOTION_RECEIPT_FORMAT_VERSION)
        return data

    @field_validator("domain", "rule_version")
    @classmethod
    def _non_blank(cls, value: str, info: Any) -> str:
        return _identity_field(value, f"PromotionReceipt.{info.field_name}")

    @field_validator("snapshot_id")
    @classmethod
    def _snapshot(cls, value: str) -> str:
        return _hash_field(value, "PromotionReceipt.snapshot_id")

    @field_validator("parent_snapshot", "current_before")
    @classmethod
    def _optional_hash(cls, value: str | None, info: Any) -> str | None:
        return None if value is None else _hash_field(value, f"PromotionReceipt.{info.field_name}")

    @field_validator("round_master_version", "baseline_master_version")
    @classmethod
    def _master_version(cls, value: str) -> str:
        check_master_version(value)
        return value

    @field_validator("floor")
    @classmethod
    def _floor_sorted_unique(
        cls, value: tuple[PromotionFloorRow, ...]
    ) -> tuple[PromotionFloorRow, ...]:
        names = [row.candidate for row in value]
        duplicates = sorted({n for n in names if names.count(n) > 1})
        if duplicates:
            raise ValueError(f"PromotionReceipt.floor repeats candidate(s) {duplicates}")
        return tuple(sorted(value, key=lambda row: row.candidate))

    @field_validator("discovery_doc_ids", "measurement_doc_ids")
    @classmethod
    def _doc_ids(cls, value: tuple[str, ...], info: Any) -> tuple[str, ...]:
        return _sorted_unique_ids(value, f"PromotionReceipt.{info.field_name}")

    @field_validator("escalations")
    @classmethod
    def _escalations(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        for item in value:
            _identity_field(item, "PromotionReceipt.escalations[]")
        return tuple(sorted(value))

    @field_validator("refusal_reason")
    @classmethod
    def _reason(cls, value: str | None) -> str | None:
        return None if value is None else _identity_field(value, "PromotionReceipt.refusal_reason")

    @model_validator(mode="after")
    def _outcome_rules(self) -> _PromotionReceiptBody:
        if self.round_master_version != self.snapshot_id:
            raise ValueError(
                f"PromotionReceipt.round_master_version {self.round_master_version!r} is not "
                f"the snapshot_id {self.snapshot_id!r}: the round must measure the snapshot "
                f"it promotes"
            )
        if self.parent_snapshot == self.snapshot_id:
            raise ValueError("PromotionReceipt.parent_snapshot names the snapshot itself")
        if self.outcome == "refused":
            if self.refusal_reason is None:
                raise ValueError(
                    "PromotionReceipt: a 'refused' receipt needs a non-blank refusal_reason "
                    "(the pointer did not move)"
                )
            return self
        problems = []
        if self.refusal_reason is not None:
            problems.append("a promoted receipt carries no refusal_reason")
        not_passed = [row.candidate for row in self.floor if row.verdict != "pass"]
        if not_passed:
            problems.append(f"floor row(s) {not_passed} are 'inconclusive'; only 'pass' promotes")
        if self.sample != "out_of_sample":
            problems.append(f"sample is {self.sample!r}; only 'out_of_sample' promotes")
        if self.power != "powered":
            problems.append(f"power is {self.power!r}; only 'powered' promotes")
        if self.overlap_check != "PASS":
            problems.append(f"overlap_check is {self.overlap_check!r}; only 'PASS' promotes")
        overlap = sorted(set(self.discovery_doc_ids) & set(self.measurement_doc_ids))
        if overlap:
            problems.append(
                f"measurement_doc_ids overlap discovery_doc_ids on {overlap} (the HARKing "
                f"firewall: discovery and measurement documents are disjoint)"
            )
        if self.approval is None:
            problems.append("approval is missing; a promoted receipt carries the recorded "
                            "approver words and session id")
        if self.current_before is not None and self.snapshot_id == self.current_before:
            problems.append("snapshot_id equals current_before; the pointer would not move")
        if problems:
            raise ValueError("PromotionReceipt (outcome 'promoted'): " + "; ".join(problems))
        return self


class PromotionReceipt(_PromotionReceiptBody):
    """The record ``masterdata promote`` writes (see the module docstring).

    ``receipt_id`` is :func:`promotion_receipt_id` of the rest of the receipt; a stated
    id that differs is refused. Build one with :meth:`seal`, which derives the id.
    Retention by reference keys on :attr:`snapshot_id`, so a receipt retains its snapshot.
    """

    receipt_id: str = Field(description="promotion_receipt_id of this receipt (64 hex).")

    @field_validator("receipt_id")
    @classmethod
    def _id_shape(cls, value: str) -> str:
        return _hash_field(value, "PromotionReceipt.receipt_id")

    @model_validator(mode="after")
    def _id_is_recomputed(self) -> PromotionReceipt:
        expected = promotion_receipt_id(self)
        if self.receipt_id != expected:
            raise ValueError(
                f"PromotionReceipt.receipt_id {self.receipt_id!r} is not the id of its "
                f"receipt ({expected!r}); the id is derived, never stated"
            )
        return self

    @classmethod
    def seal(cls, **fields: Any) -> PromotionReceipt:
        """Validate the receipt ``fields`` (everything but the id) and return the
        receipt with its derived :attr:`receipt_id`."""
        if "receipt_id" in fields:
            raise TypeError("PromotionReceipt.seal derives receipt_id; do not pass one")
        body = _PromotionReceiptBody.model_validate(fields)
        return cls.model_validate(
            {**body.model_dump(mode="json"), "receipt_id": promotion_receipt_id(body)}
        )


def promotion_receipt_id(receipt: _PromotionReceiptBody) -> str:
    """The receipt id: full SHA-256 of the canonical receipt without its own id and
    without ``None`` fields. The ONE rule."""
    return sha256_hex(_receipt_id_payload(receipt))


def _receipt_id_payload(receipt: _PromotionReceiptBody) -> dict[str, Any]:
    """The object :func:`promotion_receipt_id` hashes (the known-answer vectors print it)."""
    data = receipt.model_dump(mode="json", exclude_none=True)
    for key in RECEIPT_ID_EXCLUDED_FIELDS:
        data.pop(key, None)
    return data


def check_receipt_against_manifest(
    receipt: _PromotionReceiptBody, manifest: MasterSnapshot
) -> str | None:
    """Why ``receipt`` does not describe ``manifest``, or ``None`` when it does.

    The receipt's ``snapshot_id``, ``parent_snapshot``, ``rule_version`` and ``domain``
    must equal the manifest's. These parts are evidence about the snapshot, never a key.
    """
    mismatches = [
        f"{name}: receipt {getattr(receipt, name)!r} != manifest {getattr(manifest, name)!r}"
        for name in ("snapshot_id", "parent_snapshot", "rule_version", "domain")
        if getattr(receipt, name) != getattr(manifest, name)
    ]
    if mismatches:
        return "receipt does not describe the manifest it names: " + "; ".join(mismatches)
    return None


class MasterCurrentPointer(BaseModel):
    """The per-domain prod pointer: defined once, here.

    The adapter's ``promote`` writes it, blueprint's ``@current`` resolution reads it
    (its file schema mirrors this shape), and the promoting workflow's handshake checks it.
    ``receipt_id`` names the :class:`PromotionReceipt` that moved it.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    domain: str = Field(description="The master domain; open string.")
    snapshot_id: str = Field(description="The snapshot the pointer names (64 hex).")
    receipt_id: str = Field(description="The receipt that moved the pointer here (64 hex).")

    @field_validator("domain")
    @classmethod
    def _domain(cls, value: str) -> str:
        return _identity_field(value, "MasterCurrentPointer.domain")

    @field_validator("snapshot_id", "receipt_id")
    @classmethod
    def _hashes(cls, value: str, info: Any) -> str:
        return _hash_field(value, f"MasterCurrentPointer.{info.field_name}")


def check_promotion_chain(
    receipt: _PromotionReceiptBody, current: MasterCurrentPointer | None
) -> str | None:
    """The chain rule: why ``receipt`` breaks the chain from ``current``, or
    ``None`` when it does not. Pure; the adapter's ``promote`` enforces it, blueprint
    and the promoting workflow verify with it.

    With a pointer, the receipt is for the pointer's domain and both
    ``parent_snapshot`` and ``current_before`` equal the pointer's ``snapshot_id``. On
    a domain's first promotion (no pointer) both are ``None``.
    """
    if current is None:
        problems = [
            f"{name} is {getattr(receipt, name)!r} but the domain has no current pointer "
            f"(a first promotion has a null {name})"
            for name in ("parent_snapshot", "current_before")
            if getattr(receipt, name) is not None
        ]
    else:
        problems = []
        if receipt.domain != current.domain:
            problems.append(
                f"receipt domain {receipt.domain!r} is not the pointer's {current.domain!r}"
            )
        problems += [
            f"{name} {getattr(receipt, name)!r} is not the current pointer's snapshot_id "
            f"{current.snapshot_id!r}"
            for name in ("parent_snapshot", "current_before")
            if getattr(receipt, name) != current.snapshot_id
        ]
    if problems:
        return "promotion chain broken: " + "; ".join(problems)
    return None


__all__ = [
    "FLOOR_METHOD_CLOPPER_PEARSON_ONE_SIDED",
    "PROMOTION_RECEIPT_FORMAT_VERSION",
    "RECEIPT_ID_EXCLUDED_FIELDS",
    "MasterCurrentPointer",
    "PromotionApproval",
    "PromotionFloorRow",
    "PromotionReadoutRef",
    "PromotionReceipt",
    "check_promotion_chain",
    "check_receipt_against_manifest",
    "promotion_receipt_id",
]
