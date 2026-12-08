"""Inert-knob liveness — no dead config, no throw on absent keys.

`test_liveness.py` must assert that a registered flag is
actually *consumed*, not merely that construction does not throw. A flag
declared in `config/flags.py` that no code path reads is vestigial config
(§6b anti-pattern), and the point of shipping the flags with their readers
in one change is that this test can prove the read-site exists.
"""

from __future__ import annotations

import pytest

from kgspin_interface.config.flags import (
    EXTRACTION_FLAG_NAMES,
    EXTRACTION_FLAG_PREFIX,
    ExtractionFlags,
)
from kgspin_interface.graph_store import (
    Entity,
    EvidenceProvenance,
    Relationship,
    RelationshipDetail,
)
from kgspin_interface.serializers.defaults import (
    GATED_FIELDS,
    gated_field_names,
    serialize_gated,
)

_GATED_DTOS = (Entity, Relationship, RelationshipDetail, EvidenceProvenance)


# ---------------------------------------------------------------------------
# Consumption — every declared flag is read by the serializer wiring
# ---------------------------------------------------------------------------


def test_consumed_flag_count_is_four_and_vestigial_is_zero() -> None:
    """The headline empirical signal: consumed == 4, vestigial == 0."""
    declared = set(EXTRACTION_FLAG_NAMES)
    consumed = declared & set(GATED_FIELDS)
    vestigial = declared - set(GATED_FIELDS)

    consumed_flag_count = len(consumed)
    vestigial_flag_count = len(vestigial)

    assert consumed_flag_count == 4, (
        f"consumed_flag_count = {consumed_flag_count}, expected 4; "
        f"unconsumed: {sorted(vestigial)}"
    )
    assert vestigial_flag_count == 0, (
        f"vestigial_flag_count = {vestigial_flag_count}: "
        f"{sorted(vestigial)} declared in flags.py but read by nothing"
    )


def test_gated_fields_declares_no_flag_outside_the_registry() -> None:
    """The converse: no consumer keys off a flag that was never declared."""
    unknown = set(GATED_FIELDS) - set(EXTRACTION_FLAG_NAMES)
    assert not unknown, f"GATED_FIELDS gates unregistered flag(s): {sorted(unknown)}"


def test_every_gated_field_exists_on_at_least_one_dto() -> None:
    """A gated field name that matches nothing is dead wiring.

    Without this, `GATED_FIELDS` could satisfy the consumption count above
    while pointing at typo'd field names that never appear in a payload.
    """
    real_fields = {name for dto in _GATED_DTOS for name in dto.model_fields}
    for flag, fields in GATED_FIELDS.items():
        assert fields, f"{flag} gates no fields at all"
        orphans = fields - real_fields
        assert not orphans, f"{flag} gates non-existent field(s): {sorted(orphans)}"


def test_flag_actually_changes_serializer_output() -> None:
    """End-to-end consumption proof, one flag at a time.

    Counts flags whose OFF→ON transition changes the payload. This is the
    strongest form of "consumed": not "the name appears in a dict" but "the
    knob does something".
    """
    populated = Relationship(
        rel_id="r1",
        subject_id="e1",
        predicate="acquired",
        object_id="e2",
        transaction_time="2026-08-11T00:00:00+00:00",
        assertion_time="2026-08-11T00:00:00+00:00",
        provenance_stamp={"predicate": {"source_record_id": "r1"}},
        assertion_semantics={"polarity": "positive"},
        typed_metadata={"type_name": "acquired", "payload": {"k": "v"}},
    )
    off = serialize_gated(populated, ExtractionFlags())

    live = 0
    for flag_name in EXTRACTION_FLAG_NAMES:
        attr = flag_name.removeprefix(EXTRACTION_FLAG_PREFIX)
        single_on = serialize_gated(populated, ExtractionFlags(**{attr: True}))
        if single_on != off:
            live += 1

    assert live == 4, f"only {live}/4 flags changed the payload when toggled ON"


# ---------------------------------------------------------------------------
# No-throw on absent / unknown / malformed config
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "config",
    [
        None,
        {},
        {"unrelated.key": True},
        {"extraction": {}},
        {"extraction": {"not_a_flag": True}},
        {"extraction.not_a_flag": True},
    ],
    ids=[
        "none",
        "empty",
        "unrelated-namespace",
        "empty-nested",
        "unknown-nested-key",
        "unknown-dotted-key",
    ],
)
def test_absent_or_unknown_config_keys_never_throw_and_default_off(
    config: dict[str, object] | None,
) -> None:
    """A config predating this batch must load clean and see pre-batch shape."""
    flags = ExtractionFlags.from_mapping(config)
    assert flags.as_mapping() == dict.fromkeys(EXTRACTION_FLAG_NAMES, False)


def test_dotted_and_nested_config_shapes_both_work() -> None:
    dotted = ExtractionFlags.from_mapping({"extraction.wg9_temporal": True})
    nested = ExtractionFlags.from_mapping({"extraction": {"wg9_temporal": True}})
    assert dotted == nested
    assert dotted.is_enabled("extraction.wg9_temporal") is True
    assert dotted.is_enabled("extraction.wg10_provenance") is False


def test_dotted_wins_over_nested_on_conflict() -> None:
    flags = ExtractionFlags.from_mapping(
        {"extraction": {"wg9_temporal": False}, "extraction.wg9_temporal": True}
    )
    assert flags.is_enabled("extraction.wg9_temporal") is True


def test_defaults_are_all_off() -> None:
    """The contract every downstream consumer depends on."""
    assert ExtractionFlags().as_mapping() == dict.fromkeys(
        EXTRACTION_FLAG_NAMES, False
    )


def test_rapid_runtime_toggling_is_side_effect_free() -> None:
    """Flags are pure values — no global state, no reset dance.

    Serializer init must no-throw across repeated flips, and the payload must
    depend only on the flag set passed in, never on call order.
    """
    entity = Entity(
        entity_id="e1",
        entity_type="company",
        name="Acme",
        transaction_time="2026-08-11",
    )
    first_off = serialize_gated(entity, ExtractionFlags())
    for _ in range(50):
        serialize_gated(entity, ExtractionFlags.all_on())
        serialize_gated(entity, ExtractionFlags())
    assert serialize_gated(entity, ExtractionFlags()) == first_off


def test_unregistered_flag_name_is_a_loud_error() -> None:
    """Soft-missing an unknown *config key* is right; an unknown *flag name*
    passed to `is_enabled` is a programming error and must not read as False."""
    with pytest.raises(KeyError):
        ExtractionFlags().is_enabled("extraction.wg99_nonexistent")


def test_flags_are_frozen_and_reject_unknown_attributes() -> None:
    flags = ExtractionFlags()
    with pytest.raises(Exception):  # noqa: B017 - pydantic ValidationError
        flags.wg9_temporal = True  # type: ignore[misc]
    with pytest.raises(Exception):  # noqa: B017 - pydantic ValidationError
        ExtractionFlags(wg9_temporl=True)  # type: ignore[call-arg]


def test_gated_field_names_matches_gated_fields() -> None:
    assert gated_field_names() == frozenset().union(*GATED_FIELDS.values())
    # WG-9 gates two fields, so 4 flags gate 5 fields. Pinned so a future
    # edit that silently drops one is caught.
    assert len(gated_field_names()) == 5
