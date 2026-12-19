# Canonical hashing, stable ids, and gold identity

`kgspin-interface` (0.43.0) has two canonical-hashing paths, one raw-file
hash, one id-helper module, and — since 0.43.0 — a gold-fact identity rule.
Developers reach for the wrong one often enough that the first thing in this
doc is a decision rule.

This page covers only how this repo turns bundles, gold files and registry
resources into digests and ids.

## Decision rule (read this first)

| You have… | Use | Result |
|---|---|---|
| A pydantic model instance or a full object graph | [`hashing.sha256_hex`](../src/kgspin_interface/hashing.py) | SHA-256 hex of canonical JSON |
| A plain value (`dict`, `list`, `str`, `int`) | `hashing.sha256_hex` **or** `ids.canonical_json_hash` | Same serialization contract; pick the module you are already in |
| An on-disk file's raw bytes | `hashing.sha256_file` | SHA-256 hex of the bytes (equals `shasum -a 256 <path>`) |
| A registry id for a known resource kind | the kind helper in [`ids.py`](../src/kgspin_interface/ids.py) | deterministic `"{kind}:{...}"` string |
| The acquisition context of a fetched gold triple | `sha256_hex(FetcherContext(...))` → `TruePositive.fetch_context_hash` | SHA-256 hex, required on every `TruePositive` |
| A gold fact's id, when the triple came from a `GoldDataFetcher` | `TruePositive.to_fact()` | `fact_id` = SHA-256 of the acquired triple |
| A gold fact read from a gold file | nothing — `read_gold` keeps `fact_id` / `gold_id` verbatim | the file's own id |

Common foot-guns:

- Reaching for `sha256_hex` when you want a resource id. You want the kind
  helper (`ids.corpus_document_id(...)` and friends).
- Passing a pydantic model to `ids.canonical_json_hash`. It does not accept
  models — you would pass a raw dict and lose `model_dump(mode="json")`
  coercion. Use `sha256_hex`.
- Hashing an on-disk compiled bundle with `sha256_hex`. Use `sha256_file` so
  the digest matches `shasum -a 256`.
- Re-hashing a gold fact to identify it. A gold file's `fact_id` / `gold_id`
  is the identity; migration (`migrate_v1_fact`) and reading (`read_gold`)
  never change it.

## Canonical JSON hashing (`sha256_hex` / `canonical_bytes`)

Implemented in [`src/kgspin_interface/hashing.py`](../src/kgspin_interface/hashing.py).
Rules:

- Keys sorted (recursively).
- No whitespace between tokens — `separators=(",", ":")`.
- UTF-8, `ensure_ascii=False` (Unicode preserved).
- NaN and infinities are refused (`ValueError`): they are not JSON. `ids.canonical_json_bytes` refuses them too.
- Timestamps are ISO-8601 UTC. Pydantic's encoder produces that for `datetime`
  fields with UTC `tzinfo`; the caller must not feed non-UTC timestamps.
- Algorithm: SHA-256.

Accepts pydantic `BaseModel` instances (dispatched through
`model_dump(mode="json")`) and plain JSON-serializable values.

Determinism contract: the same content produces the same bytes, and therefore
the same hash, across machines, repos and languages. A consumer that needs to
match a hash this repo produced MUST use `sha256_hex`.

Verified by running (key order does not change the digest):

```python
from kgspin_interface import sha256_hex
assert sha256_hex({"b": 1, "a": 2}) == sha256_hex({"a": 2, "b": 1})   # True
```

## Raw-file hashing (`sha256_file`)

- **When:** on-disk compiled bundles, downloaded documents, gold files,
  manifest payloads — anything whose identity is the bytes on disk.
- **Operator check:** the output equals `shasum -a 256 <path>`.
- **Constant memory:** reads in 64 KiB chunks.

Verified by running, against a file committed in this repo:

```text
>>> sha256_file(Path("tests/fixtures/demo_entity.json"))
d3cf9ef2bceade19abc6aeddf286061945ccbc43388bfa303f0381a182f4c8c7
$ shasum -a 256 tests/fixtures/demo_entity.json
d3cf9ef2bceade19abc6aeddf286061945ccbc43388bfa303f0381a182f4c8c7  tests/fixtures/demo_entity.json
```

`sha256_hex` and `sha256_file` deliberately share no code path, so a caller
has to choose.

## Gold identity (gold schema 1 | 2, since 0.43.0)

Gold files are read by one reader, `kgspin_interface.gold.read_gold`; the wire
shape is [`docs/contracts/gold-schema-v2.md`](contracts/gold-schema-v2.md).
Three hashing facts follow from it.

1. **A gold fact is identified by its own id, not by a hash of its content.**
   `GoldFact` requires `fact_id` or `gold_id`. `read_gold`, `normalise_fact`
   and `migrate_v1_fact` carry every existing key verbatim; the only keys a
   migration adds are `subject_member`, `object_member` and `compact`. So a
   schema-1 fact and its schema-2 migration have the **same id**, and
   migrating twice changes nothing (verified: `migrate_v1_fact(m, ...) == m`).
   Do not re-derive a fact id from the migrated body — the members changed,
   the identity did not.
2. **A fetched triple is stamped with its acquisition context.**
   `TruePositive.fetch_context_hash` is required (no default) and is
   `sha256_hex(context)` over the `FetcherContext` (`domain`, `entity_key`,
   `fetch_timestamp`, `source_hint`). Same entity key and same fetch timestamp
   → same hash.
3. **`TruePositive.to_fact()` mints a content id.** The bridge from the fetcher
   wire triple to a schema-2 `GoldFact` sets
   `fact_id = sha256_hex([subject, subject_type, predicate, object,
   object_type, source_url, source_snippet, fetch_context_hash])`. The
   verification stamp (`verified_by`, `verified_at`) is NOT in the identity, so
   a triple keeps its id when it is later verified.

A gold FILE as a whole is bytes on disk: use `sha256_file` when a receipt
needs its digest.

## Stable resource ids (`ids.py`)

Every resource kind has a helper that produces a deterministic string, so
registry participants (the registry service and its clients) predict ids without
a round-trip to the registry service.

**Content-hash id.**

| Helper | Id shape | Hash input |
|---|---|---|
| `corpus_document_id(domain, source, identifier)` | `corpus:{domain}:{source}:{hash[:16]}` | `identifier` dict |
| `bundle_compiled_id(domain, bundle_hash)` | `bundle_compiled:{domain}:{bundle_hash[:12]}` | caller-supplied bundle hash |
| `bundle_source_id(bundle_yaml_hash)` | `bundle_source:{bundle_yaml_hash[:12]}` | caller-supplied YAML hash |
| `installation_config_id(installation_version_hash)` | `installation_config:{hash[:12]}` | caller computes `sha256_hex(installation_config)` |

**Name-tuple id** (the identifying strings ARE the id).

| Helper | Id shape |
|---|---|
| `fetcher_id(fetcher_name)` | `fetcher:{fetcher_name}` |
| `plugin_id(plugin_name)` | `plugin:{plugin_name}` |
| `pipeline_config_id(name, version)` | `pipeline_config:{name}:{version}` |
| `prompt_template_id(name, version)` | `prompt_template:{name}:{version}` |
| `graph_backend_id(name, version)` | `graph_backend:{name}:{version}` |

**Caller-supplied uuid id.**

| Helper | Id shape | Why |
|---|---|---|
| `tuning_run_id(uuid_str)` | `run:{uuid_str}` | the same inputs can run more than once; a content hash would collide |

Verified by running: `graph_backend_id("example-engine", "1")` →
`graph_backend:example-engine:1`; `pipeline_config_id("my-pipeline", "1")` →
`pipeline_config:my-pipeline:1`.

Overwrite semantics differ by kind, and they are the registry service's to
enforce: re-registering a `pipeline_config` / `prompt_template` under the same
`(name, version)` overwrites (the service emits an audit line); a second
`graph_backend` under the same `(name, version)` is rejected — bump the version.

### Ids and the registry protocol reconciliation

The registry contract is split into four Protocols. Id computation is the same on
every side of that split — ids are computed client-side from `ids.py`, never
fetched:

| Protocol | Who implements it | Ids it takes |
|---|---|---|
| `ReadOnlyResourceRegistry` (`get` / `list` / `resolve_pointer`) | every consumer that reads | any id from `ids.py` |
| `ResourceRegistryClient` (+ the eight general `register_*`) | clients that register resources | registers the eight general kinds |
| `GraphBackendRegistrar` (`register_graph_backend`) | the registry service only | `graph_backend_id(name, version)` |
| `ReadWriteResourceRegistry` (both write surfaces) | the registry service's canonical client | all of the above |

`graph_backend` and `installation_config` have id helpers but no general
`register_*` on `ResourceRegistryClient`: graph backends register through the
registry service's own registrar. How the registry service registers
`installation_config` resources is that service's code, not this repo's.

## Module separation (`hashing` vs `ids`)

`hashing.canonical_bytes` and `ids.canonical_json_bytes` implement the same
serialization contract and are kept apart by scope:

- `hashing.canonical_bytes` / `sha256_hex` — accepts pydantic models. Use for
  bundles, manifests, `FetcherContext`, any model.
- `ids.canonical_json_bytes` / `canonical_json_hash` — plain values only; the
  path the `ids.py` helpers use.

Do not introduce a third canonical-hashing utility; a new need goes into
whichever of the two fits. (`text/normalize.py` also uses `hashlib`, for a
digest of normalized plaintext, which is not a canonical-JSON hash.)
