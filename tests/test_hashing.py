"""File-byte hashing helper tests.

`sha256_file` is the peer of `sha256_hex` for raw-byte file artifacts —
distinct from the JSON-canonicalization path exercised in
`test_canonical_edge_cases.py`. These tests live in their own module so
the file-hashing surface stays semantically separated from the
canonicalization tripwires.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from kgspin_interface.hashing import sha256_file


def test_sha256_file_matches_shell_shasum(tmp_path: Path) -> None:
    """Output must equal what `shasum -a 256 <path>` would emit on the
    same file. We compare against `hashlib.sha256(path.read_bytes())`
    one-shot — byte-for-byte equivalent to `shasum -a 256` output —
    instead of subprocess-ing `shasum` to keep the test hermetic."""
    target = tmp_path / "small.bin"
    target.write_bytes(b"hello world")

    assert sha256_file(target) == hashlib.sha256(target.read_bytes()).hexdigest()
    # Pinned literal — independently verified via `printf 'hello world' | shasum -a 256`.
    assert (
        sha256_file(target)
        == "b94d27b9934d3e08a52e52d7da7dabfac484efe37a5380ee9088f7ace2efcde9"
    )


def test_sha256_file_handles_large_file(tmp_path: Path) -> None:
    """A file larger than the 64 KiB chunk size hashes identically to
    a one-shot stdlib hash. Proves the chunked-read loop crosses chunk
    boundaries correctly and never drops bytes."""
    target = tmp_path / "large.bin"
    # ~200 KiB (3+ chunks of 64 KiB) — guarantees we cross at least
    # two chunk boundaries.
    payload = os.urandom(200 * 1024)
    target.write_bytes(payload)

    expected = hashlib.sha256(payload).hexdigest()
    assert sha256_file(target) == expected


def test_sha256_file_handles_empty_file(tmp_path: Path) -> None:
    """An empty file must hash to the well-known SHA-256 of zero bytes.
    Guards against off-by-one errors on the read loop (e.g., calling
    `update(b"")` extra times — harmless — vs. failing to terminate)."""
    target = tmp_path / "empty.bin"
    target.write_bytes(b"")

    assert (
        sha256_file(target)
        == "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
    )


def test_sha256_file_raises_filenotfound_on_missing(tmp_path: Path) -> None:
    """`FileNotFoundError` from stdlib `path.open("rb")` propagates
    unchanged — the helper does not swallow or rewrap it. Callers can
    rely on the standard exception type."""
    missing = tmp_path / "nope.bin"
    with pytest.raises(FileNotFoundError):
        sha256_file(missing)
