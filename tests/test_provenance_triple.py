"""ProvenanceTriple carriage (0.19.0).

Pins the typed provenance-triple carriage contract:

1. ``ProvenanceTriple`` — frozen, ``extra="forbid"``, validator-enforced
   sentinel discipline (a value is resolvable or a documented
   non-colliding sentinel — NEVER empty / "unknown" / a silent constant).
2. Optional typed carriage on the boundary-crossing models:
   ``BundleCompiledMetadata`` (the shape admin mirrors — its sync
   DROPPED the triple pre-fix because ``extra="forbid"`` had no field
   for it), ``BundleSourceYamlMetadata``, ``TuningRunMetadata``, and
   the compiled ``Bundle`` itself.
3. ``Provenance.updated_at`` / ``updated_by`` (admin wave-1 T4
   deviation: it had to fake "record changed" via ``last_seen_at``).
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from kgspin_interface.bundle import Bundle
from kgspin_interface.provenance import (
    PROVENANCE_DIST_PREFIX,
    PROVENANCE_UNRESOLVABLE_PREFIX,
    ProvenanceTriple,
)
from kgspin_interface.resources import (
    BundleCompiledMetadata,
    BundleSourceYamlMetadata,
    Provenance,
)
from kgspin_interface.tuning import (
    GoldDataNone,
    TuningRunInputs,
    TuningRunMetadata,
)
from kgspin_interface.version import SCHEMA_V2

_TRIPLE = ProvenanceTriple(
    code_sha="a1b2c3d4e5f6",
    bundle_version="sha256:9f8e7d6c5b4a",
    pipeline_version="agentic_flash:1.2.0",
)


# --- The triple itself ------------------------------------------------------


def test_triple_round_trips_through_model_dump() -> None:
    rebuilt = ProvenanceTriple.model_validate(_TRIPLE.model_dump())
    assert rebuilt == _TRIPLE
    assert rebuilt.code_sha == "a1b2c3d4e5f6"
    assert rebuilt.bundle_version == "sha256:9f8e7d6c5b4a"
    assert rebuilt.pipeline_version == "agentic_flash:1.2.0"


def test_triple_is_frozen_and_extra_forbid() -> None:
    with pytest.raises(ValidationError):
        _TRIPLE.code_sha = "other"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        ProvenanceTriple(
            code_sha="abc123",
            bundle_version="v1",
            pipeline_version="p1",
            ghost_key=True,  # type: ignore[call-arg]
        )


@pytest.mark.parametrize("field", ["code_sha", "bundle_version", "pipeline_version"])
@pytest.mark.parametrize("banned", ["unknown", "UNKNOWN", "Unknown", "", "  ",
                                    "none", "null", "n/a", "-", "tbd"])
def test_sentinel_discipline_rejects_silent_constants(field: str, banned: str) -> None:
    """'unknown' (any case), empty, and the usual
    silent-constant suspects are validator-rejected on every field."""
    values = {
        "code_sha": "abc123",
        "bundle_version": "v1",
        "pipeline_version": "p1",
    }
    values[field] = banned
    with pytest.raises(ValidationError) as exc_info:
        ProvenanceTriple(**values)
    assert field in str(exc_info.value)


def test_sanctioned_sentinel_forms_are_accepted() -> None:
    """The documented non-colliding forms pass: ``unresolvable-<scope>-rev``
    for unresolvable identities, ``dist-<version>`` for released artifacts."""
    t = ProvenanceTriple(
        code_sha=f"{PROVENANCE_UNRESOLVABLE_PREFIX}core-rev",
        bundle_version="v22d",
        pipeline_version="discovery_balanced:2.0.0",
    )
    assert t.code_sha == "unresolvable-core-rev"
    t2 = ProvenanceTriple(
        code_sha=f"{PROVENANCE_DIST_PREFIX}0.19.0",
        bundle_version="v22d",
        pipeline_version="discovery_balanced:2.0.0",
    )
    assert t2.code_sha == "dist-0.19.0"


# --- Carriage on boundary-crossing models -----------------------------------


def test_bundle_compiled_metadata_carries_triple() -> None:
    """The exact admin failure: BundleCompiledMetadata is extra='forbid';
    pre-fix the triple keys had no field and sync dropped them. Now the
    typed field round-trips them."""
    meta = BundleCompiledMetadata(
        domain="financial",
        bundle_schema_version="3.1",
        bundle_hash="sha256:abc",
        compiled_at=datetime(2026, 6, 9, tzinfo=UTC),
        compiler="kgspin-core@1.5.3",
        provenance_triple=_TRIPLE,
    )
    rebuilt = BundleCompiledMetadata.model_validate(meta.model_dump())
    assert rebuilt.provenance_triple == _TRIPLE
    assert "provenance_triple" in BundleCompiledMetadata.safe_for_export_fields()


def test_bundle_compiled_metadata_triple_is_optional() -> None:
    """Adoption-wave artifacts without a triple still validate (the
    field is optional; the OBLIGATION to stamp is the emitters')."""
    meta = BundleCompiledMetadata(
        domain="financial",
        bundle_schema_version="3.1",
        bundle_hash="sha256:abc",
        compiled_at=datetime(2026, 6, 9, tzinfo=UTC),
        compiler="kgspin-core@1.5.3",
    )
    assert meta.provenance_triple is None


def test_bundle_source_yaml_metadata_carries_triple() -> None:
    meta = BundleSourceYamlMetadata(
        domain="financial",
        bundle_yaml_hash="sha256:def",
        provenance_triple=_TRIPLE,
    )
    rebuilt = BundleSourceYamlMetadata.model_validate(meta.model_dump())
    assert rebuilt.provenance_triple == _TRIPLE


def test_tuning_run_metadata_carries_triple() -> None:
    meta = TuningRunMetadata(
        tuner_version="0.9.1",
        started_at=datetime(2026, 6, 9, tzinfo=UTC),
        inputs=TuningRunInputs(gold_data=GoldDataNone()),
        provenance_triple=_TRIPLE,
    )
    rebuilt = TuningRunMetadata.model_validate(meta.model_dump())
    assert rebuilt.provenance_triple == _TRIPLE
    assert "provenance_triple" in TuningRunMetadata.safe_for_export_fields()


def test_compiled_bundle_carries_triple() -> None:
    """Blueprint's compiled bundle.json gets a typed stamp slot — the
    gap that compiled bundles carried only version + compiled_at."""
    bundle = Bundle(
        bundle_schema_version=SCHEMA_V2,
        domain="financial",
        version="v22d",
        provenance_triple=_TRIPLE.model_dump(),
    )
    rebuilt = Bundle.model_validate(bundle.model_dump())
    assert rebuilt.provenance_triple == _TRIPLE
    # And the default stays None for pre-adoption bundles.
    assert Bundle(bundle_schema_version=SCHEMA_V2, domain="t", version="v0").provenance_triple is None


def test_bundle_triple_sentinel_discipline_fires_nested() -> None:
    """The validator fires through the nested path too — a compiled
    bundle stamped code_sha='unknown' fails the LOAD, not some later
    comparison."""
    with pytest.raises(ValidationError):
        Bundle(
            bundle_schema_version=SCHEMA_V2,
            domain="financial",
            version="v22d",
            provenance_triple={
                "code_sha": "unknown",
                "bundle_version": "v22d",
                "pipeline_version": "p1",
            },
        )


# --- Provenance.updated_at / updated_by --------------------------------------


def test_provenance_updated_at_by_round_trip() -> None:
    """Admin wave-1 T4 deviation closed: a real 'record changed' slot
    instead of faking it via last_seen_at."""
    prov = Provenance(
        registered_at=datetime(2026, 6, 1, tzinfo=UTC),
        registered_by="admin:sync",
        updated_at=datetime(2026, 6, 9, 12, 30, tzinfo=UTC),
        updated_by="admin:resync-job",
    )
    rebuilt = Provenance.model_validate(prov.model_dump())
    assert rebuilt.updated_at == datetime(2026, 6, 9, 12, 30, tzinfo=UTC)
    assert rebuilt.updated_by == "admin:resync-job"


def test_provenance_updated_fields_default_none() -> None:
    """Additive + optional: existing records without the new keys keep
    validating (None = never updated since registration)."""
    prov = Provenance(
        registered_at=datetime(2026, 6, 1, tzinfo=UTC),
        registered_by="admin:sync",
    )
    assert prov.updated_at is None
    assert prov.updated_by is None


def test_provenance_update_idiom_is_model_copy() -> None:
    """Provenance stays frozen — the sanctioned update path is
    model_copy(update=...) + re-registration, not in-place mutation."""
    prov = Provenance(
        registered_at=datetime(2026, 6, 1, tzinfo=UTC),
        registered_by="admin:sync",
    )
    with pytest.raises(ValidationError):
        prov.updated_by = "someone"  # type: ignore[misc]
    updated = prov.model_copy(
        update={
            "updated_at": datetime(2026, 6, 9, tzinfo=UTC),
            "updated_by": "admin:resync-job",
        }
    )
    assert updated.updated_by == "admin:resync-job"
    assert prov.updated_by is None  # original untouched
