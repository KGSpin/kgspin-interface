"""The canonical serializers refuse NaN and the infinities: `json.dumps` would write `NaN` / `Infinity`, which are not
JSON, so no other language's canonical form could produce the same bytes or hash."""
from __future__ import annotations

import math

import pytest

from kgspin_interface.hashing import canonical_bytes, sha256_hex
from kgspin_interface.ids import canonical_json_bytes


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
@pytest.mark.parametrize("serialize", [canonical_bytes, sha256_hex, canonical_json_bytes])
def test_a_non_finite_float_is_refused(serialize, bad):
    with pytest.raises(ValueError):
        serialize({"score": [1.0, bad]})


def test_finite_floats_still_serialize():
    assert canonical_bytes({"b": 0.5, "a": 1}) == b'{"a":1,"b":0.5}'
    assert canonical_json_bytes({"b": 0.5, "a": 1}) == b'{"a":1,"b":0.5}'
