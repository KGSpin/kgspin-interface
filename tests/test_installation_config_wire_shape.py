"""InstallationConfig wire-shape contract test.

Asserts that ``InstallationConfig().model_dump(mode="json")`` matches a
frozen wire-shape fixture checked into ``tests/fixtures/``. The fixture
is the contract that admin / core / demo-app marshal against; CI fails
if the fixture is out of date so a wire-shape change is forced through
review.
"""

from __future__ import annotations

import json
from pathlib import Path

from kgspin_interface.installation import InstallationConfig

_FIXTURE_PATH = (
    Path(__file__).parent / "fixtures" / "installation" / "wire_shape.json"
)


def test_default_wire_shape_matches_fixture() -> None:
    """Defaults serialize to the frozen wire-shape fixture (cross-repo
    contract — admin / core / demo-app marshal against this exact shape)."""
    expected = json.loads(_FIXTURE_PATH.read_text())
    actual = InstallationConfig().model_dump(mode="json")
    assert actual == expected, (
        "InstallationConfig wire shape has drifted from the fixture. "
        "If the change is intentional, regenerate the fixture by running:\n"
        "  python -c \"import json; "
        "from kgspin_interface.installation import InstallationConfig; "
        "print(json.dumps(InstallationConfig().model_dump(mode='json'), "
        "indent=2, sort_keys=True))\" > "
        f"{_FIXTURE_PATH}\n"
        "...and tell downstream consumers the wire shape changed."
    )


def test_fixture_keys_match_model_fields() -> None:
    """Cardinality assertion: every field on the model appears as a key
    in the fixture, and vice versa. Catches the case where a new field
    is added to the model without the fixture being regenerated."""
    fixture_keys = set(json.loads(_FIXTURE_PATH.read_text()).keys())
    model_keys = set(InstallationConfig.model_fields.keys())
    missing_from_fixture = model_keys - fixture_keys
    extra_in_fixture = fixture_keys - model_keys
    assert not missing_from_fixture, (
        f"Wire-shape fixture is missing fields: {sorted(missing_from_fixture)}. "
        "Regenerate the fixture."
    )
    assert not extra_in_fixture, (
        f"Wire-shape fixture has stale fields: {sorted(extra_in_fixture)}. "
        "Regenerate the fixture."
    )
