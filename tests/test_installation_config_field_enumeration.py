"""InstallationConfig field-enumeration test.

Asserts every expected field is present on the model and that ``model_dump()`` round-trips.
"""

from __future__ import annotations

from kgspin_interface.installation import InstallationConfig

# The 7 initial fields (the chunking submodel is flattened
# — chunking_method / chunking_max_chars / chunking_overlap are
# top-level flat fields). 8 fields total when the additional
# heuristic_distance_max_chars audit-confirmed field is counted.
_EXPECTED_FIELDS: set[str] = {
    "nli_max_candidates_per_sentence",
    "chunking_method",
    "chunking_max_chars",
    "chunking_overlap",
    "extraction_max_workers",
    "fan_out_window_tokens",
    "fan_out_sentence_size_estimate",
    "heuristic_distance_max_chars",
    # Domain-model resolution layer (0.9.0).
    "model_pins",
}


def test_every_planned_field_present_on_model() -> None:
    actual = set(InstallationConfig.model_fields.keys())
    missing = _EXPECTED_FIELDS - actual
    extra = actual - _EXPECTED_FIELDS
    assert not missing, f"missing fields on InstallationConfig: {sorted(missing)}"
    assert not extra, (
        "InstallationConfig has fields not enumerated in _EXPECTED_FIELDS; "
        f"either update the list or remove the field: {sorted(extra)}"
    )


def test_default_construction_round_trips() -> None:
    cfg = InstallationConfig()
    dumped = cfg.model_dump()
    rehydrated = InstallationConfig(**dumped)
    assert rehydrated == cfg


def test_one_value_per_field_round_trips() -> None:
    """Construct InstallationConfig with one explicit (non-default) value
    per field, then assert model_dump round-trips."""
    overrides = {
        "nli_max_candidates_per_sentence": 32,
        "chunking_method": "sentence_chunk",
        "chunking_max_chars": 20000,
        "chunking_overlap": 0.1,
        "extraction_max_workers": 4,
        "fan_out_window_tokens": 8192,
        "fan_out_sentence_size_estimate": 100,
        "heuristic_distance_max_chars": 800,
    }
    cfg = InstallationConfig(**overrides)
    for field, value in overrides.items():
        assert getattr(cfg, field) == value
    rehydrated = InstallationConfig(**cfg.model_dump())
    assert rehydrated == cfg


def test_every_field_is_reachable_via_model_fields() -> None:
    for field in _EXPECTED_FIELDS:
        assert field in InstallationConfig.model_fields
