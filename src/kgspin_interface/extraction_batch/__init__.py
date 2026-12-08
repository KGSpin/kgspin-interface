"""Extraction-batch schema containers (0.33.0).

Three flag-gated containers referenced by the `GraphStore` port DTOs:

- :class:`~kgspin_interface.extraction_batch.provenance_stamp.ProvenanceStamp`
  — per-field provenance.
- :class:`~kgspin_interface.extraction_batch.assertion.AssertionSemantics`
  — polarity / quantification / modality.
- :class:`~kgspin_interface.extraction_batch.metadata.TypeMetadataContainer`
  — typed per-type metadata bag.

The `wg9_temporal` fields have **no module here**: they extend the existing temporal set, so
`transaction_time` / `assertion_time` are declared inline in
`kgspin_interface.graph_store` alongside `valid_from` / `valid_to` rather
than minting a parallel temporal representation.

**Package name.** The package is not named `kgspin_interface.schema`:
`kgspin_interface.schema` is an existing flat
module (the schema-version gate), and a package of the same name would
shadow it. `extraction_batch` keeps the new surface grouped without
colliding.

Every container is domain-blind: generic classes only, no instance names,
no gazetteers, no domain-literal branching. Payload shapes that need
domain vocabulary carry a `schema_ref` pointer into the resource registry
instead of embedding it.
"""

from kgspin_interface.extraction_batch.assertion import (
    AssertionModality,
    AssertionPolarity,
    AssertionQuantification,
    AssertionSemantics,
)
from kgspin_interface.extraction_batch.metadata import (
    JsonMetadataContainer,
    TypeMetadataContainer,
)
from kgspin_interface.extraction_batch.provenance_stamp import ProvenanceStamp

__all__ = [
    "AssertionModality",
    "AssertionPolarity",
    "AssertionQuantification",
    "AssertionSemantics",
    "JsonMetadataContainer",
    "ProvenanceStamp",
    "TypeMetadataContainer",
]
