"""Extractor-tag vocabulary — the SINGLE SOURCE OF TRUTH for pipeline
extractor discriminators.

## Why this module exists

An earlier rename moved the extractor vocabulary to the canonical
``<mode>_<tier>`` matrix with no back-compat aliases, and it silently
broke every consumer that had persisted the old tags: the registry
service's pipeline sync registered 0 records and its purge tooling
classified every valid record stale, and a demo application's
pipeline-ref tests failed. The root cause was ownership ambiguity:
nothing said who owns the vocabulary, who may rename a tag, or what
consumers get during a rename window.

This module fixes the ownership: the vocabulary is an enumerated,
versioned constant set HERE (kgspin-interface, the contract layer), and
renames now ship with a back-compat alias map + deprecation window. The
full ownership contract — who may rename, what a rename must ship, what
consumers must do — is documented in
``docs/architecture/extractor-tag-vocabulary.md`` in this repo.

## The vocabulary

:class:`ExtractorTag` enumerates the canonical tags 1:1 with the
``extractor`` Literal discriminators of the ``PipelineConfig`` union in
:mod:`kgspin_interface.pipelines` (a tripwire test pins the 1:1).
Consumers that need "the set of valid extractor tags" (admin's sync,
purge, registries) iterate this enum — never a hand-maintained copy.

## Back-compat aliases

:data:`EXTRACTOR_TAG_ALIASES` maps RETIRED tags to their canonical
successors. :func:`resolve_extractor_tag` is the lookup helper (returns
the canonical tag, emitting a ``DeprecationWarning`` for aliases), and
``load_pipeline_config`` applies the map automatically — a pipeline
YAML authored with a retired tag keeps loading for one deprecation
window, loudly.

Why ``fan_out`` maps to ``fan_out_balanced``: the naming record
(:mod:`kgspin_interface.pipelines` module docstring +
``FanOutBalancedExtractorConfig``) states the original ``fan_out``
pipeline (spaCy NER + greedy harvester) was renamed to
``fan_out_balanced``. The alias maps to the extractor with the SAME
BEHAVIOR — mapping it to ``fan_out_rapid`` (spaCy-only producer, no
harvester) would silently change extraction results for every legacy
ref, which is the failure class this module exists to prevent.

## Versioning

:data:`EXTRACTOR_TAG_VOCABULARY_VERSION` bumps on ANY vocabulary change
(add / rename / retire) so consumers can pin and detect drift cheaply
(admin's purge tripwire compares this instead of re-validating every
record against the union). It is a vocabulary axis distinct from
``PIPELINE_CONFIG_SCHEMA_VERSION`` (which tracks the config SHAPE):
adding a tag is not a shape change, and vice versa. Added under the
rule in ``version.py`` for new version axes.
"""

from __future__ import annotations

import warnings
from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType

# Bumps on ANY change to the canonical tag set or the alias map.
# History:
#   1 — initial enumeration:
#       the 6-cell zero-LLM matrix + 2 agentic tags, with aliases for
#       the original `fan_out` and the earlier adjective_noun names.
EXTRACTOR_TAG_VOCABULARY_VERSION: int = 1


class ExtractorTag(StrEnum):
    """Canonical extractor tags — 1:1 with the ``extractor`` Literal
    discriminators of the ``PipelineConfig`` union (pinned by test).

    `StrEnum`: members compare and serialize as their wire strings, so
    ``ExtractorTag.FAN_OUT_BALANCED == "fan_out_balanced"``.
    """

    DISCOVERY_RAPID = "discovery_rapid"
    DISCOVERY_BALANCED = "discovery_balanced"
    DISCOVERY_DEEP = "discovery_deep"
    FAN_OUT_RAPID = "fan_out_rapid"
    FAN_OUT_BALANCED = "fan_out_balanced"
    FAN_OUT_DEEP = "fan_out_deep"
    AGENTIC_FLASH = "agentic_flash"
    AGENTIC_ANALYST = "agentic_analyst"


#: Retired tag → canonical successor. Every entry maps to the extractor
#: with the SAME runtime behavior as the retired name had — an alias is
#: a rename, never a behavior change.
#:
#: Deprecation path (see docs/architecture/extractor-tag-vocabulary.md):
#: an alias lives here for ONE minor-version window after its
#: introduction; resolution emits ``DeprecationWarning`` naming the
#: replacement. Consumers migrate persisted tags during the window
#: (admin: a re-register pass; YAML authors: rename the ``extractor``
#: key). The window for the entries below closes when the version after
#: 0.19.x removes them — after which the retired tags hard-fail again.
#:
#: NOTE the unaliasable hazard: the earliest name ``discovery_rapid``
#: denoted today's ``discovery_balanced``, but the string now names a
#: different canonical cell — a collision an alias map cannot express.
#: Pre-cleanup ``discovery_rapid`` refs must be audited by hand (the
#: ownership doc covers this).
EXTRACTOR_TAG_ALIASES: Mapping[str, ExtractorTag] = MappingProxyType(
    {
        # Original name. Renamed to its strict S/M/L slot in
        # the naming cleanup: spaCy NER + greedy
        # harvester == today's BALANCED fan-out cell.
        "fan_out": ExtractorTag.FAN_OUT_BALANCED,
        # Earlier adjective_noun names — mechanical word-order swaps of
        # the same cells.
        "rapid_fan_out": ExtractorTag.FAN_OUT_RAPID,
        "deep_fan_out": ExtractorTag.FAN_OUT_DEEP,
        "rapid_discovery": ExtractorTag.DISCOVERY_RAPID,
    }
)


def resolve_extractor_tag(tag: str) -> ExtractorTag:
    """Resolve ``tag`` to its canonical :class:`ExtractorTag`.

    - A canonical tag returns its enum member unchanged.
    - A retired tag in :data:`EXTRACTOR_TAG_ALIASES` returns the
      canonical successor and emits a ``DeprecationWarning`` naming the
      replacement and the removal window.
    - Anything else raises ``ValueError`` listing the canonical
      vocabulary (fail-loud — an unknown tag is a config bug or
      version skew, never something to guess about).
    """
    try:
        return ExtractorTag(tag)
    except ValueError:
        pass
    canonical = EXTRACTOR_TAG_ALIASES.get(tag)
    if canonical is not None:
        warnings.warn(
            f"Extractor tag {tag!r} is retired; use {canonical.value!r}. "
            f"The back-compat alias is removed one minor version after "
            f"kgspin-interface 0.19 — migrate persisted refs and YAML "
            f"now. See docs/architecture/extractor-tag-vocabulary.md.",
            DeprecationWarning,
            stacklevel=2,
        )
        return canonical
    raise ValueError(
        f"Unknown extractor tag {tag!r}. Canonical vocabulary "
        f"(EXTRACTOR_TAG_VOCABULARY_VERSION="
        f"{EXTRACTOR_TAG_VOCABULARY_VERSION}): "
        f"{[t.value for t in ExtractorTag]}; retired aliases still "
        f"accepted this window: {sorted(EXTRACTOR_TAG_ALIASES)}."
    )


__all__ = [
    "EXTRACTOR_TAG_ALIASES",
    "EXTRACTOR_TAG_VOCABULARY_VERSION",
    "ExtractorTag",
    "resolve_extractor_tag",
]
