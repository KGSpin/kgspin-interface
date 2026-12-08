"""0.58.0 demo — master growth at ingest, against the in-memory fake.

Synthetic content only (no corpus text, no world). Prints the evidence verbatim:

1. the fixture candidate set (canonical order) and the criteria hash;
2. three synthetic documents ingested with ``master_growth="on"``: every growth decision by
   document, the counts by step, and the final ``MasterStateRef``;
3. ``decisions_sha256``: the SHA-256 of every decision and result (identical on every run);
4. one decision record round-tripped to canonical bytes and its id recomputed
   with ``hashlib`` + ``json`` alone;
5. frozen 0.57.1 payloads re-dump byte-equal; drift against the 0.57.1 field sets.

    uv run python scripts/demo/ingest_growth_058.py
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from kgspin_interface.hashing import sha256_hex
from kgspin_interface.master_contract import MASTER_CONTRACT_DIGEST, describe_master_contract_drift
from kgspin_interface.master_growth import GROWTH_STEPS, GrowthDecision
from kgspin_interface.testing import (
    FixtureChunker,
    GrowthCase,
    InMemoryIngest,
    fixture_growth_candidate_set,
    fixture_growth_criteria,
    round_trip_pre_058_payloads,
)

DEST = "fake/fake"
REPO = Path(__file__).resolve().parents[2]
DOCUMENTS = (("doc-0001", ("Example Organisation",)),
             ("doc-0002", ("Example Organisation", "Northwind Example Trust")),
             ("doc-0003", ("Example Holdings",)))
SCRIPT = {"Example Organisation": "fuzzy_alias", "Northwind Example Trust": "admitted",
          "Example Holdings": "ambiguous"}


def _drop_nulls(obj: object) -> object:
    """The id rule: every null-valued key removed, at every depth."""
    if isinstance(obj, dict):
        return {k: _drop_nulls(v) for k, v in obj.items() if v is not None}
    if isinstance(obj, list):
        return [_drop_nulls(v) for v in obj]
    return obj


def main() -> None:
    print("== 1. inputs")
    cset = fixture_growth_candidate_set()
    print("candidate order:", [(c.search_rank, c.master_id) for c in cset.candidates])
    print("criteria:", fixture_growth_criteria().name, fixture_growth_criteria().version,
          "of_record=", fixture_growth_criteria().of_record,
          "hash=", fixture_growth_criteria().criteria_hash)

    print("\n== 2. three documents, master_growth=on")
    case = GrowthCase("demo", documents=DOCUMENTS, script=SCRIPT, expect={})
    store = InMemoryIngest(DEST, chunker=FixtureChunker(), binder=case.binder())
    store.ingest_master(case.master_set(), DEST)
    results = case.run(store, DEST)
    totals = {step: 0 for step in GROWTH_STEPS}
    decisions: list[GrowthDecision] = []
    for result in results:
        for eid, record in sorted(store.bindings_of_record[result.doc_id].items()):
            d = record.growth_decision
            if d is None:
                continue
            decisions.append(d)
            totals[d.step] += 1
            entry = f"{d.growth_log_entry.op}@{d.growth_log_entry.position}" \
                if d.growth_log_entry else "-"
            print(f"{result.doc_id} {eid} {d.name!r}: step={d.step} state={d.state} "
                  f"summary={record.binding.binding_state_summary} log={entry} "
                  f"resulting_id={d.resulting_id[:40]}")
        print(f"  {result.doc_id} growth_by_step={result.growth_by_step} "
              f"position={result.master_after.growth_log_position}")
    print(" ".join(f"{step}={totals[step]}" for step in ("fuzzy_alias", "admitted",
                                                          "exact_alias", "none")))
    final = results[-1].master_after
    print("final MasterStateRef:", final.model_dump_json())

    print("\n== 3. same inputs, same bytes")
    digest = sha256_hex({"decisions": [d.model_dump(mode="json") for d in decisions],
                         "results": [r.model_dump(mode="json") for r in results]})
    print("decisions_sha256", digest)

    print("\n== 4. a decision record round-tripped to canonical bytes")
    record = decisions[0]
    wire = record.model_dump_json()
    again = GrowthDecision.model_validate_json(wire)
    print("round-trip equal:", again == record, "| bytes equal:", again.model_dump_json() == wire)
    payload = {k: v for k, v in _drop_nulls(json.loads(wire)).items() if k != "decision_id"}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                           ensure_ascii=False).encode("utf-8")
    recomputed = hashlib.sha256(canonical).hexdigest()
    print("canonical bytes:", len(canonical), "| stdlib id:", recomputed,
          "| matches decision_id:", recomputed == record.decision_id)

    print("\n== 5. compatibility")
    pairs = round_trip_pre_058_payloads()
    print("round_trip_pre_058_payloads:", sum(ok for _, ok in pairs), "/", len(pairs), "True")
    pinned = json.loads((REPO / "tests" / "fixtures" /
                         "master-contract-field-sets-0.57.1.json").read_text("utf-8"))
    lines = describe_master_contract_drift(pinned)
    print(lines[0])
    print("removed lines:", sum("removed" in line for line in lines[1:]),
          "| added lines:", len(lines) - 1)
    print("MASTER_CONTRACT_DIGEST", MASTER_CONTRACT_DIGEST)


if __name__ == "__main__":
    main()
