"""Parity promotion contract tests.

The wire Bundle could not represent the GLiNER typer configuration
— ``extra="forbid"`` rejected any bundle carrying
``typing_sources`` / ``gliner_label_aliases`` / ``spacy_label_map``.
These tests pin the promotion of 11 ``ExtractionBundle`` fields onto the
wire contract, plus the ``rel_dep_anchor_arm_enabled`` mirror.

Defaults mirror kgspin-core ``ExtractionBundle`` verbatim — "no YAML
override → same runtime behavior".
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from kgspin_interface.bundle import (
    REL_DEP_ANCHOR_ARM_ENABLED_DEFAULT,
    SPAN_SHAPE_FILTER_MIN_TOKENS_DEFAULT,
    Bundle,
    TypingSource,
)
from kgspin_interface.hashing import canonical_bytes
from kgspin_interface.version import SCHEMA_V2

# ---------------------------------------------------------------------------
# Fixture — the shape of kgspin-core's typing-sources
# fixtures (tests/execution/test_typing_sources.py): a GLiNER/frozen-typer
# override for COMPANY, aliases folding to a canonical TYPE_ID, and an
# explicit spaCy label override.
# ---------------------------------------------------------------------------

GLINER_TYPED_BUNDLE: dict = {
    "domain": "financial",
    "version": "test-gliner-v1",
    "typing_sources": {
        "COMPANY": [
            {
                "source": "morph-frozen-typer@0.1.0",
                "mode": "override",
                "min_score": 0.5,
            },
            {
                "source": "stub-frozen-typer@9.9.9",
                "mode": "vote",
                "min_score": 0.22,
            },
        ],
    },
    "gliner_label_aliases": {
        "COMPANY": ["company", "corporation", "chipmaker"],
        "COMMERCIAL_OFFERING": ["drug", "medication"],
    },
    "spacy_label_map": {"ORG": "COMPANY", "GPE": "GPE"},
    "bundle_schema_version": SCHEMA_V2,
}


def test_gliner_typed_bundle_round_trips_byte_stably() -> None:
    """THE acceptance test: a GLiNER-typed bundle (core killer-surface
    fixture shape) survives parse → serialize → parse with byte-identical
    canonical form. Before the promotion the FIRST parse raised
    ValidationError (extra="forbid" on unmirrored fields)."""
    first = Bundle.model_validate(GLINER_TYPED_BUNDLE)
    dumped = first.model_dump(mode="json")
    second = Bundle.model_validate(dumped)
    assert canonical_bytes(first) == canonical_bytes(second)
    assert first.model_dump_json() == second.model_dump_json()
    # Entry-list order is STRUCTURAL — preserved verbatim.
    assert [e.source for e in second.typing_sources["COMPANY"]] == [
        "morph-frozen-typer@0.1.0",
        "stub-frozen-typer@9.9.9",
    ]
    assert second.gliner_label_aliases["COMPANY"] == (
        "company",
        "corporation",
        "chipmaker",
    )
    assert second.spacy_label_map == {"ORG": "COMPANY", "GPE": "GPE"}


def test_promoted_field_defaults_mirror_extraction_bundle() -> None:
    """Absent ⇒ kgspin-core ExtractionBundle defaults, verbatim."""
    bundle = Bundle(bundle_schema_version=SCHEMA_V2, domain="d", version="v")
    assert bundle.typing_sources == {}
    assert bundle.gliner_label_aliases == {}
    assert bundle.spacy_label_map == {}
    assert bundle.span_shape_filter_enabled is False
    assert bundle.span_shape_filter_min_tokens == 12
    assert SPAN_SHAPE_FILTER_MIN_TOKENS_DEFAULT == 12
    assert bundle.span_shape_filter_boundary_trim_enabled is False
    assert bundle.rel_predicate_calibrated_floor_enabled is False
    assert bundle.provenance_id is None
    assert bundle.compile_provenance == {}
    assert bundle.key_value_metadata_templates == {}
    assert bundle.protagonist_binding is None


def test_root_still_rejects_unknown_keys() -> None:
    """The promotion widens the contract deliberately, field by field —
    extra="forbid" (shadow-schema guard) must still hold."""
    with pytest.raises(ValidationError):
        Bundle(bundle_schema_version=SCHEMA_V2, domain="d", version="v", not_a_bundle_field=True)


# ---------------------------------------------------------------------------
# typing_sources structural validation — mirrors
# kgspin-core execution.typing_components.normalize_typing_sources
# ---------------------------------------------------------------------------


class TestTypingSourcesValidation:
    def test_component_ref_grammar_enforced(self) -> None:
        with pytest.raises(ValidationError):
            TypingSource(source="no-version-marker", mode="vote")
        with pytest.raises(ValidationError):
            TypingSource(source="Upper@1.0", mode="vote")

    def test_mode_literal_enforced(self) -> None:
        with pytest.raises(ValidationError):
            TypingSource(source="typer@1.0", mode="veto")

    def test_min_score_unit_interval(self) -> None:
        with pytest.raises(ValidationError):
            TypingSource(source="typer@1.0", mode="vote", min_score=1.5)
        assert TypingSource(source="typer@1.0", mode="vote").min_score == 0.0

    def test_additive_and_override_on_one_type_rejected(self) -> None:
        """Contradictory config —
        the override source's veto binds across modes, so an additive
        sibling can never fire. One semantic per type, fail loud."""
        with pytest.raises(ValidationError, match="one semantic per type"):
            Bundle(
                bundle_schema_version=SCHEMA_V2,
                domain="d",
                version="v",
                typing_sources={
                    "COMPANY": [
                        {"source": "a@1.0", "mode": "additive"},
                        {"source": "b@1.0", "mode": "override"},
                    ]
                },
            )

    def test_empty_type_key_rejected(self) -> None:
        with pytest.raises(ValidationError):
            Bundle(
                bundle_schema_version=SCHEMA_V2,
                domain="d",
                version="v",
                typing_sources={"  ": [{"source": "a@1.0", "mode": "vote"}]},
            )

    def test_typing_source_entry_rejects_unknown_keys(self) -> None:
        with pytest.raises(ValidationError):
            Bundle(
                bundle_schema_version=SCHEMA_V2,
                domain="d",
                version="v",
                typing_sources={
                    "COMPANY": [
                        {"source": "a@1.0", "mode": "vote", "weight": 2}
                    ]
                },
            )


# ---------------------------------------------------------------------------
# dep_anchor arm flag
# ---------------------------------------------------------------------------


class TestRelDepAnchorArmEnabled:
    def test_default_off_byte_identical_legacy(self) -> None:
        assert REL_DEP_ANCHOR_ARM_ENABLED_DEFAULT is False
        assert Bundle(bundle_schema_version=SCHEMA_V2, domain="d", version="v").rel_dep_anchor_arm_enabled is False

    def test_opt_in_round_trips(self) -> None:
        first = Bundle.model_validate(
            {"bundle_schema_version": SCHEMA_V2, "domain": "d", "version": "v", "rel_dep_anchor_arm_enabled": True}
        )
        assert first.rel_dep_anchor_arm_enabled is True
        second = Bundle.model_validate(first.model_dump(mode="json"))
        assert second.rel_dep_anchor_arm_enabled is True
        assert canonical_bytes(first) == canonical_bytes(second)
