"""Installation-config schema — the INSTALLATION layer.

The third config layer (after the bundle and the pipeline). Holds the
deployment-resource-coupled tunables that vary legitimately per deployment
(GPU memory, worker count, prompt budget) but never per domain. Read-only
from a workflow's perspective — the registry service owns the write path.

The Pydantic class below is the **cross-repo contract surface** that
the registry service (storage), kgspin-core (orchestrator read site), and
a downstream app (response shape) all marshal against. The hash function
``kgspin_interface.hashing.sha256_hex(installation_config)`` produces the
``installation_version_hash`` that joins ``pipeline_version_hash`` and
``bundle_version_hash`` to form the customer-facing triple-hash
reproducibility commitment.

## Range-constraint rubric

Mirrors the bundle's resource-control rubric with bounds tuned for
deployment-shape resources rather than per-domain tunables:

| Field shape | Constraint | Why this bound |
|---|---|---|
| Resource concurrency cap (workers, batch size) | ``Field(ge=1, le=<deployment-ceiling>)`` | 1 disables the consumer; ceiling matches the largest production deployment shape observed. |
| Token / character window | ``Field(ge=1, le=<prompt-budget-ceiling>)`` | Floor 1 (below 1 unrepresentable); ceiling matches the largest production model's prompt budget. |
| Fractional overlap | ``Field(ge=0.0, le=<sensible-cap>)`` | Unit-interval-bounded except where overlap semantics cap below 1.0 (overlap=1.0 would loop forever). |
| Optional resource cap (None permitted) | ``int | None`` with bounds | ``None`` preserves the "missing knob → strategy default" semantic. |
| Method discriminator | ``Literal[...]`` | Pydantic ``Literal`` rejects out-of-set values. |

Bounds are deliberately wide in V1 — they catch operator-typo (negatives,
zeros, runaway values like ``chunking_max_chars: 4_000_000``) rather than
opining on optimal tuning.

## Versioning

``INSTALLATION_CONFIG_SCHEMA_V1`` (in ``kgspin_interface.version``) is the
schema-version constant. Bump policy mirrors kgspin-core's bundle versioning:

- **Additive field changes** bump minor (V1 → V1.1 → V1.2…). The constant
  remains an ``int`` for V1; minor revisions during V1's life are tracked
  in this module's docstring change-log section, not by changing the int.
- **Breaking field changes** bump major (V1 → V2). New constant
  ``INSTALLATION_CONFIG_SCHEMA_V2`` lands at that point.

## Hash policy (body / envelope separation)

``installation_version_hash = sha256_hex(installation_config)`` operates
on the ``InstallationConfig`` body only — NOT on the
``InstallationConfigVersion`` envelope. Two registrations of the same
config body with different ``comment`` / ``display_name`` / ``authored_by``
collapse to the same ``installation_version_hash`` (and admin's storage
layer correctly de-duplicates). This is the same body/envelope separation
used for compiled-bundle metadata.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from kgspin_interface.models import ModelTask


class ModelPin(BaseModel):
    """Per-deployment pin overriding a bundle's model dependency spec.

    Layer 3 of the three-tier domain-model resolution (see
    :mod:`kgspin_interface.models`):

    1. PIPELINE YAML: ``PipelineFeatures`` flag.
    2. BUNDLE YAML: ``ModelDependency`` declares spec (``"latest"`` or
       semver range or exact).
    3. INSTALLATION YAML (this model): pins exact version per
       deployment, overriding the bundle's spec.

    Use case: a regulated production deployment that pins to a
    qualified model version while staging follows ``"latest"`` from
    the bundle. The pin is a hard override — admin's resolver picks
    this version even when the bundle's spec would resolve to a newer
    one.

    ``(task, domain)`` is the resolution key. A pin without a matching
    bundle dependency is a configuration error (admin's ``doctor``
    surfaces it). The pin's ``version`` must be an exact version
    string; ranges are not supported here — pinning is by definition
    deterministic.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    task: ModelTask = Field(
        description=(
            "Task this pin targets. Matches the corresponding "
            "``ModelDependency.task`` in the bundle."
        ),
    )
    domain: str = Field(
        min_length=1,
        description=(
            "Domain identifier matching ``Bundle.domain``. The pin is "
            "scoped to this ``(task, domain)`` pair."
        ),
    )
    version: str = Field(
        min_length=1,
        description=(
            "Exact version pin (``\"v0.2.1\"``). Ranges and "
            "``\"latest\"`` are NOT permitted — pins are by definition "
            "deterministic. Admin's resolver rejects invocation if "
            "this exact version is not registered."
        ),
    )


class InstallationConfig(BaseModel):
    """Typed deployment-resource configuration.

    Every field is a resource-coupled tunable that varies legitimately
    between deployment sites (GPU memory, CPU count, prompt budget) but
    never per domain. The rubric for what belongs here is in this
    module's docstring.

    Frozen + ``extra="forbid"`` mirror the Bundle convention: shadow-schema
    keys would change canonical hashes without being validated, breaking
    the triple-hash reproducibility commitment.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    nli_max_candidates_per_sentence: int = Field(
        default=64,
        ge=1,
        le=512,
        description=(
            "Resource cap on NLI candidate batch size per sentence. 1 is "
            "the minimum useful batch; 512 is the GPU-memory ceiling we "
            "have observed productive (>512 risks OOM on 24 GB GPUs which "
            "are the deployment floor)."
        ),
    )

    chunking_method: Literal["macro_chunk", "sentence_chunk", "fixed_window"] = Field(
        default="macro_chunk",
        description=(
            "Document-chunking strategy selector. Deployments pick this by "
            "storage / memory budget and corpus shape; not per-domain."
        ),
    )

    chunking_max_chars: int = Field(
        default=40000,
        ge=1000,
        le=200000,
        description=(
            "Per-chunk character ceiling. 1000 is the floor for any usable "
            "chunk; 200000 is the upper bound where prompt budgets on the "
            "largest production model still fit."
        ),
    )

    chunking_overlap: float = Field(
        default=0.15,
        ge=0.0,
        le=0.5,
        description=(
            "Inter-chunk overlap as a fraction of ``chunking_max_chars``. "
            "0.0 is the no-overlap floor; 0.5 is the maximum sensible "
            "overlap (above 0.5 the consumer pays >50% redundancy with no "
            "recall gain we have observed)."
        ),
    )

    extraction_max_workers: int = Field(
        default=1,
        ge=1,
        le=128,
        description=(
            "ProcessPoolExecutor concurrency cap for the extraction stage. "
            "1 is the sequential floor; 128 is the upper bound from the "
            "largest deployment we have observed (single-host beefy box). "
            "Values above 128 risk OS-level pid exhaustion on shared "
            "hosts. If production data later demonstrates a need for 256+ "
            "on specialized hardware, treat as a schema-minor bump (V1.1)."
        ),
    )

    fan_out_window_tokens: int | None = Field(
        default=None,
        ge=1,
        le=131072,
        description=(
            "Token-budget cap for fan-out windowing. 131072 is the prompt-"
            "budget ceiling on the largest production model. ``None`` "
            "preserves the 'missing knob → strategy default' semantic."
        ),
    )

    fan_out_sentence_size_estimate: int | None = Field(
        default=None,
        ge=1,
        le=10000,
        description=(
            "Estimated tokens-per-sentence; heuristic input to the fan-out "
            "scheduler. 10000 is far above any sentence we'd actually "
            "expect (defensive ceiling); 1 is the floor. ``None`` falls "
            "back to the strategy default."
        ),
    )

    heuristic_distance_max_chars: int = Field(
        default=1500,
        ge=1,
        le=100000,
        description=(
            "Character-distance window cap for the heuristic scorer. "
            "100000 is the per-document length we have observed; 1 is the "
            "floor."
        ),
    )

    # --- Domain-model pins (0.9.0) ----------------------------------------
    # Optional per-deployment pins overriding bundle ``model_dependencies``
    # spec resolution. Default empty so existing installation YAMLs are
    # unchanged. See :class:`ModelPin` for resolution semantics and the
    # three-tier design in :mod:`kgspin_interface.models`.
    model_pins: tuple[ModelPin, ...] = Field(
        default=(),
        description=(
            "Per-deployment exact-version pins for domain models. Each "
            "pin overrides the bundle's ``ModelDependency.spec`` for the "
            "matching ``(task, domain)`` pair."
        ),
    )


class InstallationConfigVersion(BaseModel):
    """Per-version envelope for a registered ``InstallationConfig``.

    The envelope carries the registry-side metadata the registry service stamps
    on every version (hash, commit-id, comment, display-name, parent
    pointer, authored-by, authored-at, schema-version). The envelope is
    NOT part of the canonical-hash body — see the body/envelope
    separation discussion in this module's docstring.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    installation_version_hash: str = Field(
        description=(
            "sha256 hex digest of the canonical-JSON-serialized "
            "``InstallationConfig`` body. Computed via "
            "``kgspin_interface.hashing.sha256_hex(installation_config)`` — "
            "the canonical-form contract is the same one Bundle uses."
        ),
    )

    commit_id: str = Field(
        description=(
            "Short hash id (first 12 chars of ``installation_version_hash``) "
            "for git-style 'I can name a version by a short hash' UX. "
            "Computed by the helper, not authored by the operator."
        ),
    )

    comment: str = Field(
        min_length=1,
        description=(
            "Free-form change-justification authored at write time. "
            "Required (non-empty) so every version has a justification on "
            "record. NOT part of the canonical-hash body — two "
            "registrations of the same config body with different "
            "comments share the same ``installation_version_hash``."
        ),
    )

    display_name: str = Field(
        default="",
        max_length=80,
        description=(
            "Optional human-readable label for admin's Settings list view. "
            "Empty string means 'admin's UX falls back to ``comment[:60]``.' "
            "Example: 'Production GPU cluster — 24GB profile — 2026-Q2'. "
            "NOT part of the canonical-hash body (same body/envelope "
            "separation as ``comment``, ``authored_by``, ``authored_at``)."
        ),
    )

    parent_version_hash: str | None = Field(
        default=None,
        description=(
            "Pointer to the previous installation version. Admin's "
            "storage layer maintains the chain for history / diff. "
            "``None`` for the very first version."
        ),
    )

    authored_by: str = Field(
        description=(
            "Actor id propagated from admin's ``X-Actor`` header / library "
            "call. Mirrors ``Provenance.registered_by``."
        ),
    )

    authored_at: datetime = Field(
        description=(
            "UTC timestamp of the registration. ISO-8601 serialization "
            "per the canonical-form contract in ``hashing.py``."
        ),
    )

    schema_version: int = Field(
        description=(
            "Pinned to ``INSTALLATION_CONFIG_SCHEMA_V1`` at write time; "
            "admin validates on register that this matches the current "
            "canonical value."
        ),
    )
