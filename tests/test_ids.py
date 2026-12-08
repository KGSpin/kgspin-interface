"""ids.py canonical JSON + id helpers."""

from __future__ import annotations

from kgspin_interface.ids import (
    bundle_compiled_id,
    bundle_source_id,
    canonical_json_bytes,
    canonical_json_hash,
    corpus_document_id,
    fetcher_id,
    pipeline_config_id,
    plugin_id,
    prompt_template_id,
    tuning_run_id,
)


def test_canonical_json_hash_is_key_order_independent() -> None:
    assert canonical_json_hash({"b": 1, "a": 2}) == canonical_json_hash(
        {"a": 2, "b": 1}
    )


def test_canonical_json_hash_is_deterministic() -> None:
    payload = {"ticker": "ACME", "form": "10-K", "year": "2024"}
    assert canonical_json_hash(payload) == canonical_json_hash(payload)


def test_canonical_json_hash_length_is_sha256() -> None:
    assert len(canonical_json_hash({"a": 1})) == 64


def test_canonical_json_bytes_utf8_preserved() -> None:
    payload = {"name": "Société", "city": "金融"}
    raw = canonical_json_bytes(payload)
    # If UTF-8 encoding is correct, we can decode and parse back.
    decoded = raw.decode("utf-8")
    assert "Société" in decoded
    assert "金融" in decoded


def test_corpus_document_id_shape() -> None:
    cid = corpus_document_id(
        "financial", "sec", {"ticker": "ACME", "form": "10-K"}
    )
    assert cid.startswith("corpus:financial:sec:")
    # 16-hex-char suffix (per REQ-004)
    suffix = cid.rsplit(":", 1)[-1]
    assert len(suffix) == 16
    assert all(c in "0123456789abcdef" for c in suffix)


def test_corpus_document_id_stable_across_key_order() -> None:
    cid_a = corpus_document_id(
        "financial", "sec", {"ticker": "ACME", "form": "10-K"}
    )
    cid_b = corpus_document_id(
        "financial", "sec", {"form": "10-K", "ticker": "ACME"}
    )
    assert cid_a == cid_b


def test_bundle_compiled_id_uses_first_12_hex() -> None:
    bhash = "a" * 64
    bid = bundle_compiled_id("financial", bhash)
    assert bid == "bundle_compiled:financial:aaaaaaaaaaaa"


def test_bundle_source_id_uses_first_12_hex() -> None:
    yhash = "b" * 64
    assert bundle_source_id(yhash) == "bundle_source:bbbbbbbbbbbb"


def test_fetcher_id_wraps_name() -> None:
    assert fetcher_id("edgar") == "fetcher:edgar"


def test_plugin_id_wraps_name() -> None:
    assert plugin_id("ixbrl_strip") == "plugin:ixbrl_strip"


def test_tuning_run_id_wraps_uuid_without_hashing() -> None:
    uid = "3d9b5c1a-72ef-4082-a7d2-1234abcd5678"
    assert tuning_run_id(uid) == f"run:{uid}"


# --- id builders for pipeline configs and prompt templates ---


def test_pipeline_config_id_format() -> None:
    assert (
        pipeline_config_id("agentic_flash", "1.0.0")
        == "pipeline_config:agentic_flash:1.0.0"
    )


def test_prompt_template_id_format() -> None:
    assert (
        prompt_template_id("h_module_v1", "1.0.0")
        == "prompt_template:h_module_v1:1.0.0"
    )
