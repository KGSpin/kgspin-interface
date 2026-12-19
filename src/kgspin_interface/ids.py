"""Stable canonical id + hash helpers shared across cluster registries.

Every participant in the Resource Registry (core, the registry service,
applications and their fetchers) must compute ids identically so sibling services can predict
ids without round-tripping to admin. The hash algorithm is SHA-256 over
a deterministic JSON serialization.

## Relationship to `kgspin_interface.hashing`

This module and `kgspin_interface.hashing` implement the **same
serialization contract** (sorted keys, no whitespace, UTF-8, SHA-256).
They are deliberately kept separate by scope:

- `kgspin_interface.hashing.canonical_bytes` / `sha256_hex` — canonical
  hashing path for Bundle / Manifest / arbitrary pydantic values where
  the caller hands in a full object graph. Accepts pydantic `BaseModel`
  instances (model-dumps internally).
- `kgspin_interface.ids.canonical_json_bytes` / `canonical_json_hash` —
  canonical path for **registry-id computation** where the payload is
  already a plain Python value (dict, str, tuple). Does NOT accept
  pydantic models directly; callers must pre-convert.

**Do NOT introduce a third canonical-hashing utility.** If you find
yourself reaching for a new helper, the existing two cover every need;
add to whichever fits and cross-reference the other in the docstring.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any


def canonical_json_bytes(payload: Any) -> bytes:
    """Deterministic JSON serialization used for all registry hashing.

    Same serialization contract as
    `kgspin_interface.hashing.canonical_bytes`. Use this function when
    you already hold a plain Python value; use `hashing.canonical_bytes`
    when you hold a pydantic `BaseModel`.

    Rules:
    - Keys sorted ASCII (recursive).
    - Separators: `(",", ":")` — no extra whitespace.
    - `ensure_ascii=False` — Unicode preserved.
    - UTF-8 encoding.
    - Callers must pre-convert non-JSON-primitive values (datetime,
      Path) to strings before passing in. No default converter is
      applied; passing a non-JSON-primitive raises TypeError.
    - NaN and infinities are refused (ValueError): they are not JSON.
    """
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def canonical_json_hash(payload: Any) -> str:
    """SHA-256 hex digest of the canonical JSON serialization.

    Mirrors `kgspin_interface.hashing.sha256_hex` for plain-value inputs.
    Output is always 64 hex chars.
    """
    return hashlib.sha256(canonical_json_bytes(payload)).hexdigest()


def corpus_document_id(
    domain: str, source: str, identifier: dict[str, str]
) -> str:
    """Compute the stable id for a corpus_document resource.

    Identifier-dict hashes use the first 16 hex chars of SHA-256.
    """
    h = canonical_json_hash(identifier)[:16]
    return f"corpus:{domain}:{source}:{h}"


def bundle_compiled_id(domain: str, bundle_hash: str) -> str:
    """Compute the stable id for a bundle_compiled resource.

    `bundle_hash` is the sha256 hex of the canonical-JSON-serialized
    Bundle model (caller computes once via
    `kgspin_interface.hashing.sha256_hex(bundle)`; first 12 hex chars
    used).
    """
    return f"bundle_compiled:{domain}:{bundle_hash[:12]}"


def bundle_source_id(bundle_yaml_hash: str) -> str:
    """Compute the stable id for a bundle_source_yaml resource."""
    return f"bundle_source:{bundle_yaml_hash[:12]}"


def fetcher_id(fetcher_name: str) -> str:
    """Compute the stable id for a fetcher resource."""
    return f"fetcher:{fetcher_name}"


def plugin_id(plugin_name: str) -> str:
    """Compute the stable id for a plugin resource."""
    return f"plugin:{plugin_name}"


def tuning_run_id(uuid_str: str) -> str:
    """Compute the stable id for a tuning_run resource.

    Tuning runs use a caller-supplied uuid4 rather than a content hash —
    the same inputs can be tuned multiple times legitimately.
    """
    return f"run:{uuid_str}"


def pipeline_config_id(name: str, version: str) -> str:
    """Compute the stable id for a pipeline_config resource.

    Caller-supplied, not content-hashed (matches `tuning_run_id`
    pattern). Registering a modified config with the same
    ``(name, version)`` overwrites the registry record — admin's
    storage layer should emit an audit line on overwrite so operators
    have a trail.
    """
    return f"pipeline_config:{name}:{version}"


def installation_config_id(installation_version_hash: str) -> str:
    """Compute the stable id for an `installation_config` resource.

    Pattern follows `bundle_compiled_id`: returns
    `f"installation_config:{installation_version_hash[:12]}"`. Used by
    admin's storage layer to compute the registry id without round-
    tripping. `installation_version_hash` is the sha256 hex of the
    canonical-JSON-serialized `InstallationConfig` body (caller computes
    once via `kgspin_interface.hashing.sha256_hex(installation_config)`).
    """
    return f"installation_config:{installation_version_hash[:12]}"


def prompt_template_id(name: str, version: str) -> str:
    """Compute the stable id for a prompt_template resource.

    Same caller-supplied pattern as `pipeline_config_id`. Prompts are
    independently versionable to support A/B testing.
    """
    return f"prompt_template:{name}:{version}"


def graph_backend_id(name: str, version: str) -> str:
    """Compute the stable id for a ``graph_backend`` resource.

    Caller-supplied ``(name, version)`` — same pattern as
    ``pipeline_config_id`` / ``prompt_template_id`` — e.g.
    ``graph_backend_id("surrealdb", "1") -> "graph_backend:surrealdb:1"``.
    Registering a second backend under the same ``(name, version)`` is
    rejected at the admin layer (reject-on-duplicate); bump the version to
    publish a changed backend record.
    """
    return f"graph_backend:{name}:{version}"
