"""The master-contract drift kit (0.55.0).

Consumers read the master layer's field set by assumption: an early consumer read
``.sets`` off :class:`~kgspin_interface.master_snapshot.MasterSnapshot`, a field it did
not have. This kit makes that kind of drift fail **in the consumer's own suite**, at
the pin, naming the field:

- :func:`master_contract_field_sets` returns, for every wire model of the master layer,
  its sorted field names, the ``Literal`` members of each closed-vocabulary field and,
  for id-bearing models, the fields excluded from the id. The five 0.54.0
  ``master_version`` / ``resolved_with`` carriers are listed with their master fields
  only.
- :data:`MASTER_CONTRACT_DIGEST` is the SHA-256 of that structure; it changes exactly
  when a listed field set changes.
- :func:`kgspin_interface.testing.assert_master_contract` is the consumer's one-line
  test. On drift it fails with the added / removed fields per model
  (:func:`describe_master_contract_drift`), never a bare hash mismatch.

The structure is derived from the models themselves; nothing here restates a field.
"""

from __future__ import annotations

import typing
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from pydantic import BaseModel

from kgspin_interface.extraction_record import RunHeader
from kgspin_interface.graph_store import Entity
from kgspin_interface.hashing import sha256_hex
from kgspin_interface.ingest import BindingRecord, ExtractDocument, IngestRequest, IngestResult
from kgspin_interface.master_binding import MasterBinding
from kgspin_interface.master_diff import (
    CHANGE_ID_EXCLUDED_FIELDS,
    DIFF_ID_EXCLUDED_FIELDS,
    AffectedDocument,
    MasterAliasChange,
    MasterDiff,
    MasterDiffImpact,
)
from kgspin_interface.master_growth import (
    DECISION_ID_EXCLUDED_FIELDS,
    AdmissionSettings,
    AdmissionTest,
    CandidateScore,
    GrowthCandidate,
    GrowthCandidateSet,
    GrowthDecision,
    GrowthInput,
    GrowthLogEntryRef,
    GrowthOutput,
    GrowthWrite,
    HeldEvidence,
    HeldRow,
    MakerCount,
    MakerObservation,
    MasterGrowthSettings,
    MasterStateRef,
    MatchSettings,
    ScoreScale,
)
from kgspin_interface.master_promotion import (
    RECEIPT_ID_EXCLUDED_FIELDS,
    MasterCurrentPointer,
    PromotionApproval,
    PromotionFloorRow,
    PromotionReadoutRef,
    PromotionReceipt,
)
from kgspin_interface.master_snapshot import (
    SNAPSHOT_ID_EXCLUDED_FIELDS,
    SOURCE_ID_EXCLUDED_FIELDS,
    MasterSetRef,
    MasterSnapshot,
    MasterSourceProgram,
    MasterSourceRef,
)
from kgspin_interface.provenance import ExtractionProvenance
from kgspin_interface.source_links import LinkDecision

#: model -> the fields excluded from its id (id-bearing models only).
_ID_EXCLUDED: dict[type[BaseModel], tuple[str, ...]] = {
    MasterSnapshot: SNAPSHOT_ID_EXCLUDED_FIELDS,
    MasterSourceRef: SOURCE_ID_EXCLUDED_FIELDS,
    PromotionReceipt: RECEIPT_ID_EXCLUDED_FIELDS,
    MasterDiff: DIFF_ID_EXCLUDED_FIELDS,
    MasterAliasChange: CHANGE_ID_EXCLUDED_FIELDS,
    GrowthDecision: DECISION_ID_EXCLUDED_FIELDS,
}

#: The master layer's own wire models: every field is listed.
MASTER_LAYER_MODELS: tuple[type[BaseModel], ...] = (
    MasterSnapshot,
    MasterSourceRef,
    MasterSourceProgram,
    MasterSetRef,
    PromotionReceipt,
    PromotionFloorRow,
    PromotionApproval,
    PromotionReadoutRef,
    MasterCurrentPointer,
    MasterDiff,
    MasterAliasChange,
    MasterDiffImpact,
    AffectedDocument,
    # 0.58.0: master growth at ingest; 0.60.0: format 2 (settings, held evidence, the
    # input and output blocks of one binder call)
    MasterGrowthSettings,
    MatchSettings,
    AdmissionSettings,
    MasterStateRef,
    GrowthLogEntryRef,
    MakerCount,
    HeldEvidence,
    GrowthCandidate,
    ScoreScale,
    GrowthCandidateSet,
    GrowthInput,
    CandidateScore,
    AdmissionTest,
    GrowthDecision,
    GrowthWrite,
    HeldRow,
    MakerObservation,
    GrowthOutput,
)

#: The carriers: only their master fields are listed. 0.54.0: the five
#: ``master_version`` / ``resolved_with`` carriers. 0.56.0: the
#: ingest-time binding fields of ``IngestRequest`` and ``IngestResult``. (The
#: ``IngestRefusalReason`` value set is an enum, not a field; it is pinned by a known-answer
#: test, ``tests/test_ingest_binding_056.py``.) 0.57.0: ``IngestResult.binding_service_hash`` and
#: ``Entity.binding_master_version`` (the entity read of an ingest-time binding). 0.58.0:
#: ``IngestRequest.master_growth``, ``IngestResult.growth_by_step`` /
#: ``master_after`` and ``BindingRecord.growth_decision``.
MASTER_CARRIER_FIELDS: dict[type[BaseModel], tuple[str, ...]] = {
    ExtractionProvenance: ("master_version",),
    ExtractDocument: ("master_version",),
    RunHeader: ("master_version",),
    # 0.58.0: ``rule`` joins, so a new ladder rung (``fuzzy_alias``, ``grown_entity``) moves
    # the digest and shows as members in the drift lines.
    MasterBinding: ("master_version", "rule"),
    LinkDecision: ("resolved_with",),
    IngestRequest: ("bind_master_version", "master_growth"),
    IngestResult: ("binding_basis", "bound_with", "bindings_by_state", "binding_service_hash",
                   "growth_by_step", "master_after"),
    Entity: ("binding_master_version",),
    BindingRecord: ("growth_decision",),
}


def _literal_members(annotation: Any) -> list[str] | None:
    """The sorted members of every ``Literal`` reachable in ``annotation``, or None."""
    found: set[str] = set()

    def walk(node: Any) -> None:
        origin = typing.get_origin(node)
        if origin is Literal:
            found.update(str(arg) for arg in typing.get_args(node))
        elif origin is not None:  # Union, Optional, tuple[...], ...
            for arg in typing.get_args(node):
                walk(arg)

    walk(annotation)
    return sorted(found) if found else None


def _entry(model: type[BaseModel], only: Sequence[str] | None = None) -> dict[str, Any]:
    names = sorted(only if only is not None else model.model_fields)
    entry: dict[str, Any] = {"fields": names}
    literals = {}
    for name in names:
        members = _literal_members(model.model_fields[name].annotation)
        if members:
            literals[name] = members
    if literals:
        entry["literals"] = literals
    if model in _ID_EXCLUDED:
        entry["id_excluded"] = sorted(_ID_EXCLUDED[model])
    return entry


def master_contract_field_sets(models: Sequence[str] | None = None) -> dict[str, Any]:
    """Model name -> ``{"fields": [...], "literals": {...}?, "id_excluded": [...]?}``
    for the master layer, optionally restricted to the named ``models``."""
    structure: dict[str, Any] = {m.__name__: _entry(m) for m in MASTER_LAYER_MODELS}
    for model, fields in MASTER_CARRIER_FIELDS.items():
        structure[model.__name__] = _entry(model, fields)
    if models is not None:
        unknown = sorted(set(models) - set(structure))
        if unknown:
            raise ValueError(f"not master-contract models: {unknown}; known: {sorted(structure)}")
        structure = {name: structure[name] for name in models}
    return dict(sorted(structure.items()))


def master_contract_digest(field_sets: Mapping[str, Any] | None = None) -> str:
    """SHA-256 of a field-set structure (the current one by default)."""
    return sha256_hex(master_contract_field_sets() if field_sets is None else dict(field_sets))


MASTER_CONTRACT_DIGEST: str = master_contract_digest()
"""The digest of the full master-contract field-set structure at this release."""


def _diff_structures(pinned: Mapping[str, Any], current: Mapping[str, Any]) -> list[str]:
    lines: list[str] = []
    for name in sorted(set(pinned) | set(current)):
        if name not in pinned:
            lines.append(f"{name}: added model (fields {current[name]['fields']})")
            continue
        if name not in current:
            lines.append(f"{name}: removed model")
            continue
        old, new = pinned[name], current[name]
        added = sorted(set(new.get("fields", ())) - set(old.get("fields", ())))
        removed = sorted(set(old.get("fields", ())) - set(new.get("fields", ())))
        for field in added:
            lines.append(f"{name}: added {field}")
        for field in removed:
            lines.append(f"{name}: removed {field}")
        old_lit, new_lit = old.get("literals", {}), new.get("literals", {})
        for field in sorted(set(old_lit) | set(new_lit)):
            for member in sorted(set(new_lit.get(field, ())) - set(old_lit.get(field, ()))):
                lines.append(f"{name}.{field}: added member {member}")
            for member in sorted(set(old_lit.get(field, ())) - set(new_lit.get(field, ()))):
                lines.append(f"{name}.{field}: removed member {member}")
        old_ex, new_ex = set(old.get("id_excluded", ())), set(new.get("id_excluded", ()))
        for field in sorted(new_ex - old_ex):
            lines.append(f"{name}: {field} now excluded from the id")
        for field in sorted(old_ex - new_ex):
            lines.append(f"{name}: {field} no longer excluded from the id")
    return lines


def _without_field(structure: Mapping[str, Any], model: str, field: str) -> dict[str, Any]:
    copy = {k: dict(v) for k, v in structure.items()}
    entry = copy[model]
    entry["fields"] = [f for f in entry["fields"] if f != field]
    if "literals" in entry:
        literals = {k: v for k, v in entry["literals"].items() if k != field}
        if literals:
            entry["literals"] = literals
        else:
            del entry["literals"]
    if "id_excluded" in entry:
        entry["id_excluded"] = [f for f in entry["id_excluded"] if f != field]
    return copy


def _without_member(structure: Mapping[str, Any], model: str, field: str,
                    member: str) -> dict[str, Any]:
    copy = {k: dict(v) for k, v in structure.items()}
    literals = dict(copy[model]["literals"])
    literals[field] = [m for m in literals[field] if m != member]
    copy[model]["literals"] = literals
    return copy


def _explain_digest(pinned_digest: str, current: Mapping[str, Any]) -> list[str] | None:
    """Find the one addition that turns the pinned digest into the current structure:
    a field, a ``Literal`` member, or a whole model the pin predates."""
    for model, entry in current.items():
        rest = {k: v for k, v in current.items() if k != model}
        if master_contract_digest(rest) == pinned_digest:
            return [f"{model}: added model (fields {entry['fields']})"]
        for field in entry["fields"]:
            if master_contract_digest(_without_field(current, model, field)) == pinned_digest:
                return [f"{model}: added {field}"]
        for field, members in entry.get("literals", {}).items():
            for member in members:
                candidate = _without_member(current, model, field, member)
                if master_contract_digest(candidate) == pinned_digest:
                    return [f"{model}.{field}: added member {member}"]
    return None


def describe_master_contract_drift(
    expected: str | Mapping[str, Any], *, models: Sequence[str] | None = None
) -> list[str]:
    """``[]`` when ``expected`` matches the interface, else the lines describing the drift.

    ``expected`` is either the pinned digest (64 hex) or the pinned field-set structure
    (what :func:`master_contract_field_sets` returned at the consumer's pin). A pinned
    structure gives the exact per-model diff. A pinned digest is explained when one
    added field, ``Literal`` member or model accounts for it (the common case: the
    interface grew); otherwise the lines list the current field sets per model.
    """
    current = master_contract_field_sets(models)
    current_digest = master_contract_digest(current)
    if isinstance(expected, str):
        if expected == current_digest:
            return []
        header = (f"master contract drift: pinned digest {expected} != interface digest "
                  f"{current_digest}")
        explained = _explain_digest(expected, current)
        if explained is not None:
            return [header, *explained]
        return [
            header,
            "the pin is not one field, member or model away from this release; pin the "
            "field sets (master_contract_field_sets()) for an exact diff. Current fields:",
            *(f"{name}: {entry['fields']}" for name, entry in current.items()),
        ]
    pinned = dict(sorted(dict(expected).items()))
    if master_contract_digest(pinned) == current_digest:
        return []
    header = (f"master contract drift: pinned digest {master_contract_digest(pinned)} != "
              f"interface digest {current_digest}")
    return [header, *_diff_structures(pinned, current)]


# ---------------------------------------------------------------------------
# Known-answer vectors (0.55.1) — written to schemas/master-contract-v1.json by
# scripts/gen_master_contract.py. Never hand-edited.
# ---------------------------------------------------------------------------

MASTER_CONTRACT_VECTORS_FORMAT_VERSION = 1
"""The ``format_version`` of ``schemas/master-contract-v1.json``."""

CANONICAL_FORM: dict[str, Any] = {
    "algorithm": "sha256",
    "encoding": "utf-8",
    "json": {"sort_keys": True, "separators": [",", ":"], "ensure_ascii": False},
    "python": 'hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), '
              'ensure_ascii=False).encode("utf-8")).hexdigest()',
    "id_rule": (
        "An id is the sha256 of the canonical form of its id_payload. The id_payload is "
        "the wire object with its own id field removed, every null-valued key removed at "
        "every depth, and the model's id_excluded fields removed (for MasterSnapshot also "
        "each source's 'program'); MasterSnapshot sources are sorted by name."
    ),
    "growth_rule": (
        "0.60.0: growth shapes hold no float: every score and threshold is an integer in parts "
        "per million (0..1000000); a decimal setting becomes ppm on load. Tuples are stored in "
        "a declared order (aliases, makers and genres sorted; GrowthCandidateSet.candidates by "
        "(-search_score_ppm, -search_hits, master_id), an unsupplied value last; "
        "GrowthDecision.candidates by (-used_ppm, master_id); output lists by seq), and names "
        "are NFC as written. A GrowthCandidateSet has no id field; its vector's sha256 is of "
        "its canonical wire form without null keys. The settings vector's sha256 is "
        "master_growth_settings_hash. A decision's id leaves out each candidate's "
        "source_metrics (outside readings may drift). A ScoreScale bound is dumped as decimal "
        "text, and a source score travels raw as decimal text beside its ppm."
    ),
}


def known_answer_vectors() -> dict[str, Any]:
    """The known-answer vectors: the field sets and digest, plus one manifest, one
    receipt and one diff, each with its wire form, its id payload and its id. A reader
    without pydantic (blueprint's stdlib check) recomputes every id from these with
    ``hashlib`` + ``json`` alone, using :data:`CANONICAL_FORM`.

    The manifest exercises every id exclusion: a source ``program`` and ``sets`` (both
    outside the id), ``edit_log_head`` (inside), and ``null`` 0.54.0 fields (dropped).
    All content is synthetic (the :mod:`kgspin_interface.testing` fixtures)."""
    from kgspin_interface.master_diff import _id_payload as diff_payload
    from kgspin_interface.master_promotion import _receipt_id_payload
    from kgspin_interface.master_snapshot import (
        MasterSourceProgram,
    )
    from kgspin_interface.master_snapshot import (
        _id_payload as snapshot_payload,
    )
    from kgspin_interface.testing import (
        fixture_master_diff,
        fixture_master_snapshot,
        fixture_promotion_receipt,
    )

    base = fixture_master_snapshot()
    sources = tuple(
        s.model_copy(update={"program": MasterSourceProgram(
            name="example-exporter", code_sha="dist-0.0.0")}) if s.name == "source-a" else s
        for s in base.sources)
    manifest = fixture_master_snapshot(
        sources=sources, edit_log_position=2, edit_log_head="7" * 64,
        sets=({"name": "all", "sources": [s.name for s in sources]},))
    receipt = fixture_promotion_receipt(
        parent_snapshot=None, escalations=("example-escalation",))
    diff = fixture_master_diff()
    from kgspin_interface.master_growth import _decision_id_payload as decision_payload
    from kgspin_interface.master_growth import _id_payload as growth_payload
    from kgspin_interface.master_growth import master_growth_settings_hash
    from kgspin_interface.testing import (
        fixture_growth_candidate_set,
        fixture_growth_decision,
        fixture_growth_output,
        fixture_growth_settings,
    )

    settings = fixture_growth_settings()
    candidate_set = fixture_growth_candidate_set()
    candidate_payload = growth_payload(candidate_set, ())
    output = fixture_growth_output()
    output_payload = growth_payload(output, ())
    decision_alias = fixture_growth_decision("fuzzy_alias")
    decision_created = fixture_growth_decision("admitted")
    growth_vectors = {
        "settings": {
            "model": "MasterGrowthSettings",
            "wire": settings.model_dump(mode="json"),
            "id_payload": growth_payload(settings, ()),
            "sha256": master_growth_settings_hash(settings),
        },
        "candidate_set": {
            "model": "GrowthCandidateSet",
            "wire": candidate_set.model_dump(mode="json"),
            "id_payload": candidate_payload,
            "sha256": sha256_hex(candidate_payload),
        },
        "output": {
            "model": "GrowthOutput",
            "wire": output.model_dump(mode="json"),
            "id_payload": output_payload,
            "sha256": sha256_hex(output_payload),
        },
        **{name: {
            "model": "GrowthDecision",
            "wire": decision.model_dump(mode="json"),
            "id_payload": decision_payload(decision),
            "decision_id": decision.decision_id,
        } for name, decision in (("decision_alias", decision_alias),
                                 ("decision_created", decision_created))},
    }
    from kgspin_interface.master_growth import grown_master_id, grown_master_id_payload
    from kgspin_interface.testing import FIXTURE_GROWN_AUTHORITY, FIXTURE_GROWTH_FAMILY

    grown_inputs = {"authority": FIXTURE_GROWN_AUTHORITY, "type_family": FIXTURE_GROWTH_FAMILY,
                    "name": "  Quillmere  Example TRUST "}
    growth_vectors["grown_master_id"] = {
        "rule": "authority + ':' + sha256(canonical JSON of id_payload); id_payload.name is the "
                "name NFC-normalised, whitespace-collapsed and casefolded; no base snapshot",
        "inputs": grown_inputs,
        "id_payload": grown_master_id_payload(**grown_inputs),
        "master_id": grown_master_id(**grown_inputs),
    }
    return {
        "format_version": MASTER_CONTRACT_VECTORS_FORMAT_VERSION,
        "canonical_form": CANONICAL_FORM,
        "digest": MASTER_CONTRACT_DIGEST,
        "field_sets": master_contract_field_sets(),
        "vectors": {
            "manifest": {
                "model": "MasterSnapshot",
                "wire": manifest.model_dump(mode="json"),
                "id_payload": snapshot_payload(manifest),
                "snapshot_id": manifest.snapshot_id,
            },
            "receipt": {
                "model": "PromotionReceipt",
                "wire": receipt.model_dump(mode="json"),
                "id_payload": _receipt_id_payload(receipt),
                "receipt_id": receipt.receipt_id,
            },
            "diff": {
                "model": "MasterDiff",
                "wire": diff.model_dump(mode="json"),
                "id_payload": diff_payload(diff, DIFF_ID_EXCLUDED_FIELDS),
                "diff_id": diff.diff_id,
                "changes": [
                    {"model": "MasterAliasChange",
                     "id_payload": diff_payload(change, CHANGE_ID_EXCLUDED_FIELDS),
                     "change_id": change.change_id}
                    for change in diff.changes
                ],
            },
            **growth_vectors,
        },
    }


def render_master_contract_json() -> str:
    """The exact text of ``schemas/master-contract-v1.json``."""
    import json

    return json.dumps(known_answer_vectors(), indent=2, sort_keys=True,
                      ensure_ascii=False) + "\n"


__all__ = [
    "CANONICAL_FORM",
    "MASTER_CARRIER_FIELDS",
    "MASTER_CONTRACT_DIGEST",
    "MASTER_CONTRACT_VECTORS_FORMAT_VERSION",
    "MASTER_LAYER_MODELS",
    "describe_master_contract_drift",
    "known_answer_vectors",
    "render_master_contract_json",
    "master_contract_digest",
    "master_contract_field_sets",
]
