"""The one shared stored-timestamp type for the whole contract layer.

`Timestamp` and its light format validator (one shared timestamp type, one
validator, no per-site copy-paste) originally lived in
`kgspin_interface.graph_store`.

They moved here in 0.33.0 for one reason:
`ProvenanceStamp.extracted_at` needs the same type, and
`kgspin_interface.extraction_batch` is imported *by* `graph_store` — so a
`Timestamp` defined in `graph_store` would be an import cycle. Hoisting the
type to a leaf module keeps that invariant intact (still exactly one
`Timestamp` object, now reachable from both sides) instead of minting a
second timestamp representation for the new containers.

`graph_store` re-exports `Timestamp`, so
``from kgspin_interface.graph_store import Timestamp`` and
``from kgspin_interface import Timestamp`` both keep working unchanged. This
module is a pure move: the validator's behaviour and error message are
byte-identical to the pre-move version.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator

__all__ = ["Timestamp"]


def _validate_iso8601(value: str) -> str:
    """Light format gate for a stored timestamp string.

    We carry temporal grains as **ISO-8601 strings**, not ``datetime``:
    a string is tz-safe (the offset travels with the value), JSON-native
    (no serializer round-trip), and **engine-agnostic** (the port names no
    engine's native temporal type).

    The string is not free-form, though: this validator rejects an
    obviously malformed value by requiring it to parse as an ISO-8601 date
    or datetime (``datetime.fromisoformat`` on py3.11 accepts date-only,
    full datetimes, a ``Z``/offset suffix, etc.). It is deliberately
    *light* — a format gate, not a calendar/business-rule check.
    """
    try:
        datetime.fromisoformat(value)
    except ValueError as e:
        raise ValueError(
            f"temporal field must be an ISO-8601 timestamp string "
            f"(e.g. '2026-06-19' or '2026-06-19T12:00:00+00:00'); "
            f"got {value!r}"
        ) from e
    return value


Timestamp = Annotated[str, AfterValidator(_validate_iso8601)]
"""A single, shared stored-timestamp type: an ISO-8601 string with one
light format validator. Reused across every temporal field on every DTO so
there is no 24-site copy-paste. Every temporal field is
``Timestamp | None`` (nullable at every grain); ``None``
bypasses the validator, a present value must parse as ISO-8601."""
