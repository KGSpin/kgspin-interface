"""0.60.0 demo — master growth (format 2) against the in-memory fake and a scripted source.

Synthetic content only (no corpus text, no world). Prints the evidence verbatim:

1. the fixture settings (decimal in, ppm out) and their hash; the fixture candidate set in
   candidate order;
2. three synthetic documents ingested with ``master_growth="on"`` through a scripted candidate
   source: every growth decision by document, the counts by step, the source's growth log ops
   and the final ``MasterStateRef``;
3. ``decisions_sha256``: the SHA-256 of every decision, result and log line (identical on every
   run);
4. one decision record round-tripped to canonical bytes and its id recomputed with ``hashlib``
   + ``json`` alone;
5. the candidate source conformance kit on a scripted source whose canned answers cover one
   query only: the kit names each obligation it misses;
6. drift against the 0.59.1 field sets.

    uv run python scripts/demo/ingest_growth_060.py
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from kgspin_interface.hashing import sha256_hex
from kgspin_interface.master_contract import MASTER_CONTRACT_DIGEST, describe_master_contract_drift
from kgspin_interface.master_growth import (
    GROWN_AUTHORITY,
    GROWTH_STEPS,
    GrowthDecision,
    grown_master_id,
    master_growth_settings_hash,
)
from kgspin_interface.testing import (
    FIXTURE_BIND_MASTER_VERSION,
    FIXTURE_GROWTH_FAMILY,
    FIXTURE_MASTER_ID,
    FIXTURE_MASTER_ID_B,
    GrowthCase,
    ScriptedCandidateStore,
    candidate_source_conformance,
    fixture_growth_candidate_set,
    fixture_growth_settings,
    fixture_growth_settings_source,
)

DEST = "fake/fake"
REPO = Path(__file__).resolve().parents[2]
ORG, NEW, PENDING = "Example Organisation", "Quillmere Example Trust", "Sample Pending Name"
DOCUMENTS = (("doc-0001", (ORG,)),
             ("doc-0002", (ORG, NEW)),
             ("doc-0003", ("Example Holdings", PENDING)))
SCRIPT = {ORG: "fuzzy_alias", NEW: "admitted", "Example Holdings": "ambiguous",
          PENDING: "held"}
ANSWERS = {ORG: (FIXTURE_MASTER_ID, FIXTURE_MASTER_ID_B),
           NEW: (grown_master_id(GROWN_AUTHORITY, FIXTURE_GROWTH_FAMILY, NEW),),
           "Example Holdings": (FIXTURE_MASTER_ID, FIXTURE_MASTER_ID_B)}


def _drop_nulls(obj: object) -> object:
    """The id rule: every null-valued key removed, at every depth."""
    if isinstance(obj, dict):
        return {k: _drop_nulls(v) for k, v in obj.items() if v is not None}
    if isinstance(obj, list):
        return [_drop_nulls(v) for v in obj]
    return obj


def main() -> None:
    print("== 1. inputs")
    print("settings source:", json.dumps(fixture_growth_settings_source(), sort_keys=True))
    settings = fixture_growth_settings()
    print("settings (ppm):", settings.model_dump_json(exclude_none=True))
    print("settings_hash:", master_growth_settings_hash(settings))
    cset = fixture_growth_candidate_set()
    print("candidate order:", [(c.search_rank, c.master_id, c.search_score_ppm, c.search_hits)
                               for c in cset.candidates])

    print("\n== 2. three documents, master_growth=on")
    case = GrowthCase("demo", documents=DOCUMENTS, script=SCRIPT, answers=ANSWERS, expect={})
    store = case.store(DEST)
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
            print(f"{result.doc_id} {eid} seq={d.seq} {d.name!r}: step={d.step} "
                  f"reason={d.reason} state={d.state} op={d.op} "
                  f"summary={record.binding.binding_state_summary} "
                  f"resulting_id={d.resulting_id[:40]}")
        print(f"  {result.doc_id} growth_by_step={result.growth_by_step} "
              f"position={result.master_after.growth_log_position}")
    print(" ".join(f"{step}={totals[step]}" for step in GROWTH_STEPS))
    log = store.growth_sources[FIXTURE_BIND_MASTER_VERSION].log
    print("growth log ops:", [line["op"] for line in log])
    print("final MasterStateRef:", results[-1].master_after.model_dump_json())

    print("\n== 3. same inputs, same bytes")
    digest = sha256_hex({"decisions": [d.model_dump(mode="json") for d in decisions],
                         "results": [r.model_dump(mode="json") for r in results],
                         "log": log})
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

    print("\n== 5. the conformance kit on a scripted source that answers one query only")
    answers = {"Sample Widget": ["m-a", "zz-exact", "zz-alias",
                                 grown_master_id(GROWN_AUTHORITY, "EXAMPLE_FAMILY",
                                                 "Sample Widget")]}

    def make(seed: object) -> ScriptedCandidateStore:
        return ScriptedCandidateStore(seed.masters, answers=answers,  # type: ignore[attr-defined]
                                      snapshot_id=seed.snapshot_id)  # type: ignore[attr-defined]

    for check in candidate_source_conformance(make):
        try:
            check()
            outcome = "passed"
        except AssertionError as exc:
            outcome = f"FAILED: {exc}"
        print(f"  {check.name}: {outcome}")

    print("\n== 6. compatibility")
    pinned = json.loads((REPO / "tests" / "fixtures" /
                         "master-contract-field-sets-0.59.1.json").read_text("utf-8"))
    lines = describe_master_contract_drift(pinned)
    print(lines[0])
    print("removed lines:", sum("removed" in line for line in lines[1:]),
          "| added lines:", sum("added" in line for line in lines[1:]))
    print("MASTER_CONTRACT_DIGEST", MASTER_CONTRACT_DIGEST)


if __name__ == "__main__":
    main()
