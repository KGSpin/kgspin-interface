"""0.57.0 demo — ingest-then-read.

Runs against the in-memory fake and prints the evidence verbatim:

1. every shared ``INGEST_READ_BACK_CASES`` case conforms (all four binding states, every basis);
2. the contract catches the T2 defect and the state-without-status row shape;
3. a row the read would reject is refused before anything is written;
4. ``Entity.binding_master_version`` and ``IngestResult.binding_service_hash`` on the wire;
5. frozen 0.56.0 payloads re-dump byte-equal; drift against the 0.56.0 field sets.

    uv run python scripts/demo/ingest_read_back_057.py
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from kgspin_interface.ingest import IngestRefused
from kgspin_interface.master_binding import ProvisionalKey, provisional_id, provisional_local_id
from kgspin_interface.master_contract import MASTER_CONTRACT_DIGEST, describe_master_contract_drift
from kgspin_interface.testing import (
    FIXTURE_BIND_MASTER_VERSION,
    FIXTURE_BINDING_SERVICE_HASH,
    FIXTURE_MASTER_ID,
    INGEST_READ_BACK_CASES,
    FixtureBinder,
    FixtureChunker,
    InMemoryIngest,
    fixture_extract_document,
    fixture_ingest_request,
    fixture_master_set,
    round_trip_pre_057_payloads,
)

DEST = "fake/fake"
REPO = Path(__file__).resolve().parents[2]


def store(binder: Any = None, store_type: type[InMemoryIngest] = InMemoryIngest) -> InMemoryIngest:
    s = store_type(DEST, chunker=FixtureChunker(), binder=binder)
    s.ingest_master(fixture_master_set(), DEST)
    return s


class Unstamped(InMemoryIngest):
    """The T2 defect: bindings linked, never written onto the entity rows."""

    @staticmethod
    def _bound_rows(entities: Any, of_record: Any, master_version: str, doc_id: str) -> Any:
        return tuple(entities)


def main() -> None:
    print("== 1. INGEST_READ_BACK_CASES on the fake (get_entity / neighbors / "
          "neighborhood_subgraph / iter_entities)")
    for case in INGEST_READ_BACK_CASES:
        s = store(case.binder())
        result = case.run(s, DEST)
        rows = {e.entity_id: (e.binding_state, e.identity_status,
                              (e.binding_master_version or "-")[:8])
                for page in s.iter_entities() for e in page if e.master_type is None}
        print(f"  [{case.name}] basis={result.binding_basis} problems={case.check(s, result)}")
        for eid, row in sorted(rows.items()):
            print(f"      {eid}: binding_state={row[0]} identity_status={row[1]} "
                  f"binding_master_version={row[2]}")

    print("\n== 2. the contract catches the T2 defect and the state-without-status row shape")
    case = INGEST_READ_BACK_CASES[0]
    s = store(case.binder(), Unstamped)
    for p in case.check(s, case.run(s, DEST)):
        print(f"  T2 (rows never stamped): {p}")
    s = store(case.binder())
    result = case.run(s, DEST)
    s.targets[("entity", "obj-0002")]["identity_status"] = None  # state, no status
    for p in case.check(s, result):
        print(f"  state-without-status shape: {p}")

    print("\n== 3. a prov: node bound to a master is refused before any write")
    key = ProvisionalKey(raw_name="example org", discriminator="doc-0001",
                         discriminator_rule="source_document")
    pid = provisional_id("ORGANIZATION", key)
    doc = fixture_extract_document()
    doc = doc.model_copy(update={
        "entities": tuple(e.model_copy(update={"entity_id": pid, "authority": "prov",
                                               "local_id": provisional_local_id(pid)})
                          if e.entity_id == "obj-0002" else e for e in doc.entities),
        "relationships": tuple(r.model_copy(update={k: pid for k in ("subject_id", "object_id")
                                                    if getattr(r, k) == "obj-0002"})
                               for r in doc.relationships)})
    s = store(FixtureBinder({pid: FIXTURE_MASTER_ID}))
    before = len(s.targets) + len(s.links) + len(s.chunks)
    try:
        s.ingest_extract(fixture_ingest_request(DEST, doc,
                                                bind_master_version=FIXTURE_BIND_MASTER_VERSION))
    except IngestRefused as exc:
        print(f"  {exc!r}")
        print(f"  reason={exc.reason.value} rows {before} -> "
              f"{len(s.targets) + len(s.links) + len(s.chunks)}")

    print("\n== 4. the two new fields on the wire")
    s = store(FixtureBinder(binding_service_hash=FIXTURE_BINDING_SERVICE_HASH))
    result = s.ingest_extract(fixture_ingest_request(
        DEST, bind_master_version=FIXTURE_BIND_MASTER_VERSION))
    body = json.loads(result.model_dump_json())
    print(f"  IngestResult.bound_with={body['bound_with']}")
    print(f"  IngestResult.binding_service_hash={body['binding_service_hash']}")
    print(f"  get_entity('obj-0002')={s.get_entity('obj-0002').model_dump_json(exclude_none=True)}")
    s = store(FixtureBinder())
    result = s.ingest_extract(fixture_ingest_request(DEST))
    print(f"  extract-basis result has binding_service_hash key: "
          f"{'binding_service_hash' in result.model_dump_json()}; plain entity dump has "
          f"binding_master_version key: "
          f"{'binding_master_version' in s.get_entity('obj-0001').model_dump()}")

    print("\n== 5. 0.56.0 payloads byte-equal; drift against the 0.56.0 field sets")
    results = round_trip_pre_057_payloads()
    for name, ok in results:
        print(f"  {name}: {ok}")
    print(f"  byte-equal: {sum(ok for _, ok in results)}/{len(results)}")
    pinned = json.loads((REPO / "tests" / "fixtures"
                         / "master-contract-field-sets-0.56.0.json").read_text())
    for line in describe_master_contract_drift(pinned["field_sets"]):
        print(f"  {line}")
    print(f"  0.56.0 MASTER_CONTRACT_DIGEST={pinned['digest']}")
    print(f"  0.57.0 MASTER_CONTRACT_DIGEST={MASTER_CONTRACT_DIGEST}")


if __name__ == "__main__":
    main()
