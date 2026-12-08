"""audit_bundle CLI helper tests."""

from __future__ import annotations

import json
from pathlib import Path

from kgspin_interface.tools.audit_bundle import audit
from kgspin_interface.version import SCHEMA_V2


def _write_bundle(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data))


def test_audit_clean_bundle_returns_zero(tmp_path: Path, capsys) -> None:
    bundle = tmp_path / "bundle.json"
    _write_bundle(
        bundle,
        {
            "bundle_schema_version": SCHEMA_V2,
            "domain": "synth",
            "version": "v0",
            "glirel_top_k": 5,
            "confidence_threshold": 0.7,
        },
    )
    rc = audit(bundle)
    assert rc == 0
    out = capsys.readouterr().out
    assert "OK" in out


def test_audit_out_of_range_top_k_returns_one(tmp_path: Path, capsys) -> None:
    bundle = tmp_path / "bundle.json"
    _write_bundle(
        bundle,
        {
            "bundle_schema_version": SCHEMA_V2,
            "domain": "synth",
            "version": "v0",
            "glirel_top_k": 25,
        },
    )
    rc = audit(bundle)
    assert rc == 1
    err = capsys.readouterr().err
    assert "OUT-OF-RANGE" in err
    assert "glirel_top_k" in err


def test_audit_out_of_range_threshold_reports_field(
    tmp_path: Path, capsys
) -> None:
    bundle = tmp_path / "bundle.json"
    _write_bundle(
        bundle,
        {
            "bundle_schema_version": SCHEMA_V2,
            "domain": "synth",
            "version": "v0",
            "semantic_threshold": 1.5,
        },
    )
    rc = audit(bundle)
    assert rc == 1
    err = capsys.readouterr().err
    assert "semantic_threshold" in err


def test_audit_missing_file_returns_two(tmp_path: Path, capsys) -> None:
    rc = audit(tmp_path / "does-not-exist.json")
    assert rc == 2
    err = capsys.readouterr().err
    assert "not found" in err.lower()


def test_audit_malformed_json_returns_two(tmp_path: Path, capsys) -> None:
    bundle = tmp_path / "bundle.json"
    bundle.write_text("not-valid-json{{{{")
    rc = audit(bundle)
    assert rc == 2


def test_audit_non_dict_top_level_returns_two(
    tmp_path: Path, capsys
) -> None:
    bundle = tmp_path / "bundle.json"
    bundle.write_text(json.dumps(["not", "an", "object"]))
    rc = audit(bundle)
    assert rc == 2


def test_audit_slices_unknown_keys_to_bundle_fields(
    tmp_path: Path, capsys
) -> None:
    """The helper MUST slice the loaded dict to Bundle's declared fields,
    otherwise legacy keys (entity_constraints, type_signatures, etc.)
    would trigger extra="forbid" errors at the audit stage."""
    bundle = tmp_path / "bundle.json"
    _write_bundle(
        bundle,
        {
            "bundle_schema_version": SCHEMA_V2,
            "domain": "synth",
            "version": "v0",
            "glirel_top_k": 5,
            # legacy non-Bundle keys — the dataclass owns these
            "entity_constraints": {"precision_pass": {}},
            "type_signatures": {"PERSON": {}},
            "rrf_k": 60,  # legacy CONSTANT-promoted key
        },
    )
    rc = audit(bundle)
    assert rc == 0  # slice removes the legacy keys; bundle validates clean


def test_audit_supplies_placeholder_when_required_fields_missing(
    tmp_path: Path, capsys
) -> None:
    """A truncated bundle.json missing `domain`/`version` should still
    audit (the helper supplies placeholder values so bound errors are
    surfaced even on incomplete fixtures)."""
    bundle = tmp_path / "bundle.json"
    _write_bundle(
        bundle,
        {
            "glirel_top_k": 25,  # out of range
        },
    )
    rc = audit(bundle)
    assert rc == 1
    err = capsys.readouterr().err
    assert "glirel_top_k" in err
