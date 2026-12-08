"""Serialization helpers for the contract layer.

Currently one module: `kgspin_interface.serializers.defaults`, the
flag-gated serializer that enforces the extraction-batch empty/absent
default contract.
"""

from kgspin_interface.serializers.defaults import (
    GATED_FIELDS,
    gated_field_names,
    serialize_gated,
    strip_gated,
)

__all__ = [
    "GATED_FIELDS",
    "gated_field_names",
    "serialize_gated",
    "strip_gated",
]
