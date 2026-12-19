"""Canonical hashing for bundles, registered resources, and anything
else that must produce an identical fingerprint across repos and
languages.

Canonical-form rules (the tripwires in ``tests/test_canonical_edge_cases.py``
pin these — never change one without updating the other):

- JSON serialization with keys sorted alphabetically.
- No whitespace between tokens (compact representation).
- UTF-8 encoding.
- NaN and infinities are refused (ValueError): they are not JSON, and no other language would write them alike.
- Timestamps: ISO-8601 UTC (e.g. "2026-04-12T14:30:00Z").
- Algorithm: SHA-256.

Consumers (core, the registry service, applications) MUST use this reference
implementation so the same content produces the same hash everywhere.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel


def canonical_bytes(value: Any) -> bytes:
    """Serialize `value` to canonical JSON form (see module docstring).

    Accepts pydantic models (dumped via `model_dump(mode="json")`) and plain
    JSON-serializable Python values. Timestamps are expected to already be
    ISO-8601 UTC strings by the time they reach this function — emitting them
    correctly is the caller's responsibility (pydantic's default encoder
    produces the right format for `datetime` fields with UTC tzinfo).
    """
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def sha256_hex(value: Any) -> str:
    """SHA-256 hex digest of the canonical bytes of `value`."""
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def sha256_file(path: Path) -> str:
    """SHA-256 hex digest of the raw bytes at `path`.

    Semantically distinct from `sha256_hex(value)`: that function
    canonicalizes through JSON (correct for pydantic models / dicts /
    typed values), this one hashes the file's on-disk bytes as-is
    (correct for compiled bundles on disk, downloaded documents, and
    any resource pointer content). Neither routes through
    ``canonical_bytes``; the two hashing paths are kept intentionally
    separate so callers choose the right one explicitly.

    Output equals `shasum -a 256 <path>` on the same file, giving
    operators a shell-reachable way to verify digests without a Python
    interpreter.

    Chunks via 64 KiB reads (`1 << 16`) so arbitrarily large files hash
    in constant memory.
    """
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()
