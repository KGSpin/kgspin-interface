# Extractor-Tag Vocabulary — Ownership Contract

**Status:** Active
**Owner module:** `src/kgspin_interface/extractor_tags.py`
**Applies to:** kgspin-interface (owner) and every consumer of pipeline extractor tags — kgspin-core, kgspin-blueprint, the registry service, applications.

## What the vocabulary is

The extractor tags are the `extractor` discriminator strings of the
`PipelineConfig` union (`kgspin_interface.pipelines`) — e.g.
`fan_out_balanced`, `agentic_flash`. They are persisted far beyond YAML:
the registry service registers `pipeline_config` resources keyed by them,
applications hold pipeline refs and record them in run params. A tag is therefore
**wire format**, not an internal identifier.

## The incident this contract exists to prevent

A pipeline-naming cleanup once renamed the vocabulary
("no back-compat aliases") without a deprecation path. Consequences:

- the registry service's pipeline sync registered **0** records and its
  stale-record purge classified **100% of valid records as stale**; a
  >50%-stale tripwire had to be added to stop the purge from mass-deleting
  valid data.
- an application's pipeline-ref tests went red.

A vocabulary rename without an alias window is a silent cross-repo
breaking change, regardless of how "internal" the rename feels.

## Ownership rules

1. **kgspin-interface owns the vocabulary.** The canonical set is the
   `ExtractorTag` enum; the union's `Literal` discriminators must stay
   1:1 with it (pinned by `tests/test_extractor_tags.py`). Consumers
   MUST derive "the set of valid tags" from `ExtractorTag` (or the
   union) — never hand-maintain a copy.
2. **Only this repo may add, rename, or retire a tag**, and only
   through its reviewed change process. Consumer repos
   that want a vocabulary change file a request against this repo.
3. **Every rename/retirement MUST ship, in the same change:**
   - the new canonical tag in `ExtractorTag`;
   - an entry in `EXTRACTOR_TAG_ALIASES` mapping the retired tag to the
     canonical tag **with identical runtime behavior** (an alias is a
     rename, never a behavior change);
   - a bump of `EXTRACTOR_TAG_VOCABULARY_VERSION`;
   - a changelog entry naming every affected consumer repo.
4. **Deprecation window:** an alias lives for **one minor version** of
   kgspin-interface after introduction. During the window,
   `load_pipeline_config` and `resolve_extractor_tag` accept the retired
   tag and emit a `DeprecationWarning` naming the replacement. After the
   window the alias entry is deleted and the retired tag hard-fails.
5. **Consumers must, during the window:** migrate persisted tags
   (registry: re-register / migrate records; YAML authors: rename the
   `extractor` key; applications: update refs) and treat the
   `DeprecationWarning` as a CI-visible signal, not noise.
6. **Reusing a retired string for a different cell is forbidden.** The
   pre-Phase-E `discovery_rapid` (which meant today's
   `discovery_balanced`) now names a *different* canonical cell — a
   collision no alias map can express. References written
   before the 2026-05-26 pipeline renaming that say `discovery_rapid`
   must be audited by hand.

## Current state (vocabulary version 1)

Canonical (8): `discovery_rapid`, `discovery_balanced`, `discovery_deep`,
`fan_out_rapid`, `fan_out_balanced`, `fan_out_deep`, `agentic_flash`,
`agentic_analyst`.

Aliases (window closes one minor version after 0.19):

| Retired tag | Canonical | Rationale |
|---|---|---|
| `fan_out` | `fan_out_balanced` | The spaCy NER + greedy harvester pipeline, renamed to its strict S/M/L slot — see `FanOutBalancedExtractorConfig`. Not `fan_out_rapid`, which is a different behavior (spaCy-only, no harvester). |
| `rapid_fan_out` | `fan_out_rapid` | adjective_noun word-order swap, same cell. |
| `deep_fan_out` | `fan_out_deep` | word-order swap, same cell. |
| `rapid_discovery` | `discovery_rapid` | word-order swap, same cell. |
