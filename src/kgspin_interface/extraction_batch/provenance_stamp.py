"""WG-10 — per-field provenance stamps.

A :class:`ProvenanceStamp` answers "where did *this one field's* value come
from, and which extraction run put it there". DTOs carry them as a mapping
``field name → stamp``, so a single node can attribute `name` to one source
record and `master_type` to another.

**Relationship to the existing provenance contracts (read this first).**
`kgspin_interface.provenance` already carries two provenance surfaces and
this module deliberately does not overlap either:

- :class:`~kgspin_interface.provenance.ExtractionProvenance` is *run-grain*:
  the six code/config hashes plus resolved model refs that make an
  extraction reproducible. It is frozen and ``extra="forbid"`` precisely
  because two runs with the same six-tuple must produce identical output —
  per-field data must never land there.
- :class:`~kgspin_interface.provenance.ProvenanceTriple` is *claim-grain*:
  which KG a triple came from.

`ProvenanceStamp` is *field-grain*, a third and finer level. Where a stamp
needs to identify the run that produced it, it references that run by id
(:attr:`ProvenanceStamp.extraction_job_id`) rather than re-carrying the
hashes.

**Instance data, no defaults.** Every field is optional with a ``None``
default and no sentinel. These are per-record, per-instance values; a
template value or placeholder id baked into the schema would leak instance
data into the shared contract.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from kgspin_interface.temporal import Timestamp

__all__ = ["ProvenanceStamp"]


class ProvenanceStamp(BaseModel):
    """Field-grain provenance for a single schematized field's value.

    Frozen + ``extra="forbid"``: a stamp describes a value that has already
    been written, so it is immutable by construction, and an unrecognized
    key means the producer is stamping against a different contract
    version — better to fail loudly than to carry a shadow schema.

    All four fields are independently optional. A producer that knows only
    the source record can stamp ``source_record_id`` alone. A stamp whose
    every field is ``None`` is legal but carries nothing, and the serializer
    drops it structurally rather than leaking an all-null object (see
    `kgspin_interface.serializers.defaults`).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    source_record_id: str | None = Field(
        default=None,
        description=(
            "Opaque id of the upstream source record this field's value was "
            "read from. Producer-defined namespace — the contract does not "
            "constrain the format beyond 'non-empty string'."
        ),
    )
    extracted_at: Timestamp | None = Field(
        default=None,
        description=(
            "ISO-8601 instant at which this field's value was extracted. "
            "Shares the one `Timestamp` type used by every temporal field "
            "on the port "
            "— no second timestamp representation."
        ),
    )
    extractor_version: str | None = Field(
        default=None,
        description=(
            "Version of the extractor that produced the value. A free "
            "string, not semver-validated: extractors on independent "
            "release cadences spell versions differently, and the "
            "contract layer is the wrong place to adjudicate that."
        ),
    )
    extraction_job_id: str | None = Field(
        default=None,
        description=(
            "Id of the extraction run. The join key back to the run-grain "
            "`ExtractionProvenance` record — carried by reference so the "
            "six code/config hashes are not duplicated per field."
        ),
    )
