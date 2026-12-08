"""Lander contracts for the V8 Control Plane.

Landers fetch raw documents from upstream sources and return a
`LanderResult`. As of kgspin-interface 0.5.0 the file-store
layout helpers (`FileStoreLayout`, `iter_artifacts`) have been retired
in favor of the pointer-based Resource Registry — see
[resources.py](resources.py) for the `Pointer` discriminated union,
[registry_client.py](registry_client.py) for the `ResourceRegistryClient`
Protocol.

The ISO-8601 date regex below is retained as a module-level constant
because downstream (admin's `migrate filestore-import` tool, any future
corpus migration utility) may want to validate legacy date-partitioned
paths during a one-shot migration.

`LanderResult` is retained as the runtime-checkable Protocol describing
lander return shapes.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Protocol, runtime_checkable

# Retained for migration utilities; no in-repo consumer after the
# FileStoreLayout retirement. Legacy corpus layouts use ISO-8601 dates
# as path partitions; admin's `migrate filestore-import` validates them
# before registering each artifact as a corpus_document resource.
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@runtime_checkable
class LanderResult(Protocol):
    """What every lander returns from its ``fetch()`` call."""

    artifact_path: Path
    metadata_path: Path
    bytes_written: int
    etag: str | None
