# Plugin protocols (V8 four-hub dispatch)

Every KGSpin plugin is a subclass of [`BasePlugin`](../../src/kgspin_interface/plugin.py)
that implements one or more of the four Hub ABCs. This directory documents the
contract as it stands at 0.43.0 — since 0.42.0 a plugin reads its tunables off
the **compiled artifact**, not off a mirror of an engine dataclass.

## The four hubs

| Hub | ABC | Abstract method | Layer |
|---|---|---|---|
| 1. Document preprocessing | [`DocumentPlugin`](document.md) | `preprocess_document(raw_content: bytes, context) -> str` | bytes → text |
| 2. Entity normalization | [`NormalizationPlugin`](normalization.md) | `normalize_entity(entity, context) -> Any \| None` | per-entity refinement |
| 3. Entity synthesis | [`SynthesisPlugin`](synthesis.md) | `synthesize_entities(candidates: list, context) -> list` | multi-candidate fusion |
| 4. Triple sieve | [`SievePlugin`](sieve.md) | `filter_triple(subject, predicate: str, obj, context) -> bool` | post-extraction precision |

A plugin may participate in more than one hub by subclassing several ABCs.
Where a per-hub page (`document.md`, `normalization.md`, `synthesis.md`,
`sieve.md`) disagrees with this page or with `plugin.py`, the source wins.

## Contract fields

```python
from kgspin_interface.plugin import SievePlugin

class MyPlugin(SievePlugin):
    name = "my-plugin"         # bundle lookup key (required)
    version = "0.1.0"          # SemVer; pinned by {name, version} (required)
    reads = ()                 # names from NATIVE_TUNABLE_NAMES this plugin reads
    # schema_version inherited from BasePlugin = SCHEMA_V2 — do not override
    # priority = 100           # reserved; not consulted by dispatch
```

| Attribute | Default | Meaning |
|---|---|---|
| `name` | — | Identifier bundles reference the plugin by. |
| `version` | — | SemVer; bundles pin `{name, version}`. |
| `schema_version` | `SCHEMA_V2` (`"5.3"` at 0.43.0) | The bundle contract the plugin was built against. |
| `reads` | `()` | Tunables the plugin reads off the compiled artifact. Every name must be in `kgspin_interface.bundle.NATIVE_TUNABLE_NAMES`. Empty is legitimate (a preprocessor that only looks at bytes and mime type). |
| `priority` | `100` | Reserved. Bundle list order is the dispatch order. |

## The load-time gate: `assert_plugin_contract`

The host calls `assert_plugin_contract(plugin)` **before the first document**.
It raises:

- `ProtocolMismatchError` — `schema_version != SCHEMA_V2`;
- `UndeclaredContractFieldError` — a name in `reads` is not on the
  plugin-facing tunables contract, naming every offender at once.

The second check exists because a dead field used to *read*: it returned a
mirrored default, and a plugin gated on it ran as a silent no-op. Nineteen such
fields were removed in 0.42.0 with no rename table and no shim. See the
[README quickstart](../../README.md#quickstart) for a plugin that is refused by
name.

Master growth has its own protocol, outside the four hubs: a store of master data implements
[`CandidateLookup` / `CandidateStore`](candidate-source.md).

## Plugin context

Every hub method receives a [`PluginContext`](../../src/kgspin_interface/plugin.py)
— frozen, `extra="forbid"`. Plugins read; they do not mutate.

| Field | Type | Notes |
|---|---|---|
| `flow` | `FlowIdentity` | Which compiled artifact this run is against: `domain`, `domain_version`, `schema_version`, `digest`, `linguistic_pack`. Build it with `FlowIdentity.of(artifact)`. A plugin REPORTS with these; it does not tune on them (they are not accepted in `reads`). |
| `artifact` | `CompiledArtifact` (typed `Any` at the pydantic layer) | The compiled artifact, a live reader object. Read it through the typed accessor `context.compiled_artifact`. Never serialized into a hash. |
| `main_entity` | `str` | The primary entity the extraction is anchored on. |
| `source_document` | `str` | Document identifier (not bytes). |
| `document_metadata` | `DocumentMetadata` | `mime_type`, `source_url`, optional `fetch_timestamp`, `etag`, open `extras` dict. |
| `chunk_id` | `str \| None` | Chunk identifier when extraction is chunked. |

**Breaking since 0.42.0:** `bundle_version` and `bundle_domain` are gone. A
caller passing them is refused by name (`extra="forbid"`); use `flow.domain`
and `flow.domain_version`.

## Dispatch semantics (as the contract states them)

The ABC docstrings in `plugin.py` are the contract statement. The engine that
honours them is kgspin-core; **UNVERIFIED in this repo** that core's current
dispatcher implements each rule — settled by reading core's plugin dispatch and
its tests.

- **Domain-agnostic.** A plugin declares no domain. Bundles list plugin
  invocations per hub by `{name, version}`; list order is dispatch order.
- **Document chain.** Each `DocumentPlugin` receives the previous plugin's
  output re-encoded as bytes; the last returns the final string.
- **Normalization.** Return the (possibly modified) entity to keep it; return
  `None` to drop it. Raising is logged at ERROR (permissive on failure), not a
  drop.
- **Synthesis.** Output entities MUST trace to input candidates — fuse, split
  or drop, never fabricate.
- **Sieve.** Any-false-drops across the chain; no consensus voting. A plugin
  that raises votes *keep*.

## Examples in these docs

Hub pages show minimal subclasses demonstrating interface conformance only —
no domain logic. A plugin holds no domain content: every value it acts on is
the artifact's own declaration.

## Source of truth

[`src/kgspin_interface/plugin.py`](../../src/kgspin_interface/plugin.py) — the
four hub ABCs, `BasePlugin`, `PluginContext`, `FlowIdentity`,
`assert_plugin_contract`. The tunables contract is `NATIVE_TUNABLES` in
[`bundle.py`](../../src/kgspin_interface/bundle.py).

Current as of 0cb583b (2026-09-14)
