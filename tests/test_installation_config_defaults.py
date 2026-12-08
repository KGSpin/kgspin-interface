"""InstallationConfig defaults test.

For every field, assert the default matches the documented value.
Cross-references the
kgspin-core dataclass default (where one exists today) so that "no
installation YAML override → same runtime behavior" holds across the
migration.
"""

from __future__ import annotations

from kgspin_interface.installation import InstallationConfig

# Documented defaults. Each comment names the source
# of the default (kgspin-core dataclass field, audit verdict, or
# placeholder). Mismatches here mean either the documented
# default has drifted from reality OR the typed schema doesn't match
# what kgspin-core's read-site migration will land on.
_DOCUMENTED_DEFAULTS: dict[str, object] = {
    # kgspin-core ExtractionBundle dataclass default (verified)
    "nli_max_candidates_per_sentence": 64,
    # Documented default — flattens previously-proposed
    # OrchestrationChunkingConfig.method
    "chunking_method": "macro_chunk",
    "chunking_max_chars": 40000,
    "chunking_overlap": 0.15,
    # kgspin-core ExtractionBundle dataclass default (sequential floor)
    "extraction_max_workers": 1,
    # Strategy-default semantic — None preserves "missing knob → strategy default"
    "fan_out_window_tokens": None,
    "fan_out_sentence_size_estimate": None,
    # Audit-confirmed default
    "heuristic_distance_max_chars": 1500,
    # Domain-model resolution layer (0.9.0).
    # Default empty tuple — installation YAMLs without a model_pins block
    # validate unchanged.
    "model_pins": (),
}


def test_no_arg_construction_uses_documented_defaults() -> None:
    cfg = InstallationConfig()
    for field, expected in _DOCUMENTED_DEFAULTS.items():
        actual = getattr(cfg, field)
        assert actual == expected, (
            f"{field}: expected default {expected!r}, got {actual!r}. "
            "Either update the documented default here or "
            "fix the schema."
        )


def test_documented_defaults_cover_every_field() -> None:
    """Cardinality assertion: every field on InstallationConfig must
    appear in the documented-defaults table (drift guard)."""
    in_model = set(InstallationConfig.model_fields.keys())
    documented = set(_DOCUMENTED_DEFAULTS.keys())
    missing = in_model - documented
    extra = documented - in_model
    assert not missing, (
        "InstallationConfig has fields not in the documented-defaults "
        f"table; add an entry: {sorted(missing)}"
    )
    assert not extra, (
        "Documented defaults table mentions fields no longer on "
        f"InstallationConfig: {sorted(extra)}"
    )
