"""audit_installation CLI helper tests."""

from __future__ import annotations

import json
from pathlib import Path

from kgspin_interface.tools.audit_installation import audit


def _write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data))


def test_audit_clean_installation_returns_zero(tmp_path: Path, capsys) -> None:
    cfg = tmp_path / "installation.json"
    _write_json(
        cfg,
        {
            "extraction_max_workers": 8,
            "chunking_max_chars": 20000,
        },
    )
    rc = audit(cfg)
    assert rc == 0
    out = capsys.readouterr().out
    assert "OK" in out


def test_audit_out_of_range_workers_returns_one(tmp_path: Path, capsys) -> None:
    cfg = tmp_path / "installation.json"
    _write_json(
        cfg,
        {
            "extraction_max_workers": 256,  # above le=128
        },
    )
    rc = audit(cfg)
    assert rc == 1
    err = capsys.readouterr().err
    assert "OUT-OF-RANGE" in err
    assert "extraction_max_workers" in err


def test_audit_out_of_range_chunking_overlap_reports_field(
    tmp_path: Path, capsys
) -> None:
    cfg = tmp_path / "installation.json"
    _write_json(
        cfg,
        {
            "chunking_overlap": 0.9,  # above le=0.5
        },
    )
    rc = audit(cfg)
    assert rc == 1
    err = capsys.readouterr().err
    assert "chunking_overlap" in err


def test_audit_invalid_chunking_method_rejected(tmp_path: Path, capsys) -> None:
    cfg = tmp_path / "installation.json"
    _write_json(cfg, {"chunking_method": "rolling_window"})
    rc = audit(cfg)
    assert rc == 1
    err = capsys.readouterr().err
    assert "chunking_method" in err


def test_audit_missing_file_returns_two(tmp_path: Path, capsys) -> None:
    rc = audit(tmp_path / "does-not-exist.json")
    assert rc == 2
    err = capsys.readouterr().err
    assert "not found" in err.lower()


def test_audit_malformed_json_returns_two(tmp_path: Path, capsys) -> None:
    cfg = tmp_path / "installation.json"
    cfg.write_text("not-valid-json{{{{")
    rc = audit(cfg)
    assert rc == 2


def test_audit_non_dict_top_level_returns_two(tmp_path: Path, capsys) -> None:
    cfg = tmp_path / "installation.json"
    cfg.write_text(json.dumps(["not", "a", "mapping"]))
    rc = audit(cfg)
    assert rc == 2


def test_audit_slices_unknown_keys(tmp_path: Path, capsys) -> None:
    """The helper MUST slice the loaded dict to InstallationConfig's
    declared fields, otherwise legacy keys would trigger extra="forbid"
    errors at the audit stage."""
    cfg = tmp_path / "installation.json"
    _write_json(
        cfg,
        {
            "extraction_max_workers": 4,
            # legacy non-InstallationConfig keys — admin's loader
            # would route these elsewhere
            "deployment_label": "prod-east",
            "kgspin_admin_version": "1.2.3",
        },
    )
    rc = audit(cfg)
    assert rc == 0


def test_audit_yaml_clean(tmp_path: Path, capsys) -> None:
    """YAML files load via PyYAML when the suffix is .yaml/.yml."""
    cfg = tmp_path / "installation.yaml"
    cfg.write_text(
        "extraction_max_workers: 8\n"
        "chunking_max_chars: 20000\n"
        "chunking_method: sentence_chunk\n"
    )
    rc = audit(cfg)
    assert rc == 0


def test_audit_yaml_out_of_range(tmp_path: Path, capsys) -> None:
    cfg = tmp_path / "installation.yml"
    cfg.write_text(
        "extraction_max_workers: 999\n"  # above 128
    )
    rc = audit(cfg)
    assert rc == 1
    err = capsys.readouterr().err
    assert "extraction_max_workers" in err
