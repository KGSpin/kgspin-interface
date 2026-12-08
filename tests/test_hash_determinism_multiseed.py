"""Canonical-hash seed determinism.

Fleet code review 2026-07-11, finding 1 (STANDS since 07-01, empirically
proven: 4 PYTHONHASHSEED values → 4 different digests): pydantic dumps a
``frozenset`` in iteration order, which varies with the process hash
seed. ``hashing.canonical_bytes`` sorts dict KEYS but cannot reorder a
list VALUE, so a membership-bearing ``Entity``
(``source_doc_ids``) hashed differently across processes — unusable as a
fingerprint. The fix is the sorted ``field_serializer`` on
``Entity.source_doc_ids``; these tests pin it, including a real
multi-process, multi-seed run.
"""

from __future__ import annotations

import os
import subprocess
import sys

from kgspin_interface.graph_store import Entity
from kgspin_interface.hashing import sha256_hex

_DOC_IDS = (
    "doc-9f",
    "doc-1a",
    "doc-7c",
    "doc-3e",
    "doc-5b",
    "doc-8d",
    "doc-2f",
    "doc-6a",
)

# Prints the canonical digest of one membership-bearing Entity. Executed
# under several PYTHONHASHSEED values — the seed perturbs frozenset
# iteration order, which is exactly the surface the serializer must
# neutralize.
_DIGEST_SCRIPT = f"""
from kgspin_interface.graph_store import Entity
from kgspin_interface.hashing import sha256_hex

entity = Entity(
    entity_id="e-membership",
    entity_type="company",
    name="Acme Corp",
    source_doc_ids=frozenset({_DOC_IDS!r}),
)
print(sha256_hex(entity))
"""


def _digest_under_seed(seed: str) -> str:
    env = dict(os.environ, PYTHONHASHSEED=seed)
    result = subprocess.run(
        [sys.executable, "-c", _DIGEST_SCRIPT],
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    return result.stdout.strip()


def test_canonical_hash_is_stable_across_hash_seeds() -> None:
    """The review's exact reproduction, inverted into a guarantee: the
    same membership-bearing Entity must produce ONE digest across
    processes with different hash seeds (was: 4 seeds → 4 digests)."""
    digests = {seed: _digest_under_seed(seed) for seed in ("0", "1", "2", "42")}
    assert len(set(digests.values())) == 1, (
        f"canonical hash varies with PYTHONHASHSEED: {digests}"
    )


def test_source_doc_ids_serialize_sorted() -> None:
    entity = Entity(
        entity_id="e1",
        entity_type="company",
        name="Acme",
        source_doc_ids=frozenset(_DOC_IDS),
    )
    dumped = entity.model_dump(mode="json")
    assert dumped["source_doc_ids"] == sorted(_DOC_IDS)
    # python-mode dumps go through the same serializer.
    assert entity.model_dump()["source_doc_ids"] == sorted(_DOC_IDS)


def test_serializer_preserves_membership_senses() -> None:
    """The distinct membership senses survive the serializer:
    None ≡ not requested (trimmed by exclude_none — the light-read
    guarantee), empty frozenset ≡ populated with no known document."""
    unrequested = Entity(entity_id="e1", entity_type="company", name="Acme")
    assert "source_doc_ids" not in unrequested.model_dump(
        mode="json", exclude_none=True
    )
    empty = Entity(
        entity_id="e2",
        entity_type="company",
        name="Acme",
        source_doc_ids=frozenset(),
    )
    assert empty.model_dump(mode="json", exclude_none=True)[
        "source_doc_ids"
    ] == []


def test_round_trip_restores_frozenset() -> None:
    entity = Entity(
        entity_id="e1",
        entity_type="company",
        name="Acme",
        source_doc_ids=frozenset(_DOC_IDS),
    )
    restored = Entity.model_validate(entity.model_dump(mode="json"))
    assert restored.source_doc_ids == frozenset(_DOC_IDS)
    assert sha256_hex(restored) == sha256_hex(entity)
