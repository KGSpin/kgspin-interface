# Using kgspin-interface

What you do with the contract once it is installed ([installation.md](installation.md)).
Every snippet below was run against this checkout and its real output is pasted
under it.

This repo has no service — it ships types, Protocols, a few pure functions, three
audit tools and the console scripts in [ENTRY-POINTS.md](ENTRY-POINTS.md). The public import surface is
`kgspin_interface.__all__`; the module map is [models.md](models.md).

## 1. Read gold — `read_gold`

Gold files are read through one reader. The contract (both shapes, refusals,
migration rule) is [`docs/contracts/gold-schema-v2.md`](contracts/gold-schema-v2.md).

```python
import json, pathlib, tempfile
from kgspin_interface import read_gold

facts = [{"gold_id": "ex-001", "subject": "Example Corp.", "predicate": "offers",
          "object": "Widgets", "evidence": "Widgets are the Company’s main product line."}]
path = pathlib.Path(tempfile.mkdtemp()) / "gold.json"
path.write_text(json.dumps(facts))

doc = read_gold(path)
print(doc.gold_schema, doc.schema_declared, len(doc.facts))
fact = doc.facts[0]
print(fact.subject_member.to_dict(), fact.compact)
```

```text
gold file <tmp>/gold.json declares no gold_schema; reading it as schema 1
1 False 1
{'surface': 'Example Corp.', 'type': None} [['?', 'Example Corp.'], 'offers', ['?', 'Widgets']]
```

- `read_gold` returns a `GoldDoc` whose facts are **always** schema-2
  `GoldFact`s. A schema-1 file gets a synthesised, untyped member pair and a
  logged WARNING, never a refusal.
- **Key on the member pair** (`subject_member` / `object_member`), never on the
  `subject` / `object` strings.
- A bad file raises `GoldSchemaError` naming the file and the fact index.
- Lower-level: `detect_schema(parsed_json) -> 1 | 2`, and
  `normalise_fact(fact_dict, schema) -> dict` for one fact.

## 2. Migrate a schema-1 fact — `migrate_v1_fact`

Recovers self-references. The self-reference tokens are **injected** — this
layer ships no token list; a bundle declares them in its
`protagonist.self_reference`.

```python
from kgspin_interface import migrate_v1_fact, normalise_fact

raw = {"gold_id": "ex-001", "subject": "Example Corp.", "predicate": "offers",
       "object": "Widgets", "evidence": "Widgets are the Company’s main product line."}
m = migrate_v1_fact(raw, main_entity="Example Corp.", self_ref_tokens=["the Company", "We"])
print(m["subject_member"])
print(m["compact"])
print(migrate_v1_fact(m, "Example Corp.", ["the Company"]) == m)   # idempotent
print(normalise_fact(m, 2) == m)                                    # valid schema 2
```

```text
{'surface': 'the Company', 'type': 'SELF_REF', 'self_ref': True, 'resolved': 'Example Corp.'}
[['SELF_REF', 'the Company'], 'offers', ['?', 'Widgets']]
True
True
```

The fact keeps `gold_id` and `subject` verbatim; only `subject_member`,
`object_member` and `compact` are added.

To write a migrated file, build a `GoldDoc` and call `to_dict()` — it emits
`{"gold_schema": 2, **provenance, <facts_key>: [...]}`.

## 3. Resolve extractor tags — `resolve_extractor_tag`

Pipeline extractor tags are wire format. The vocabulary and its rename
contract are owned here ([`architecture/extractor-tag-vocabulary.md`](architecture/extractor-tag-vocabulary.md)).

```python
import warnings
from kgspin_interface import ExtractorTag, EXTRACTOR_TAG_VOCABULARY_VERSION, resolve_extractor_tag

print(resolve_extractor_tag("discovery_deep"), EXTRACTOR_TAG_VOCABULARY_VERSION)
print([t.value for t in ExtractorTag])
with warnings.catch_warnings(record=True) as w:
    warnings.simplefilter("always")
    print(resolve_extractor_tag("fan_out"), w[0].category.__name__)   # retired alias
resolve_extractor_tag("nope")                                          # ValueError
```

```text
discovery_deep 1
['discovery_rapid', 'discovery_balanced', 'discovery_deep', 'fan_out_rapid', 'fan_out_balanced', 'fan_out_deep', 'agentic_flash', 'agentic_analyst']
fan_out_balanced DeprecationWarning
ValueError
```

- Iterate `ExtractorTag` for "the valid tags" — never a hand-kept copy.
- `EXTRACTOR_TAG_ALIASES` maps retired tags to successors; `load_pipeline_config`
  applies it automatically.
- Compare `EXTRACTOR_TAG_VOCABULARY_VERSION` to detect vocabulary drift cheaply.

## 4. Hash and id

```python
from kgspin_interface import sha256_hex, sha256_file, graph_backend_id, pipeline_config_id
sha256_hex({"b": 1, "a": 2}) == sha256_hex({"a": 2, "b": 1})   # True
graph_backend_id("example-engine", "1")                         # 'graph_backend:example-engine:1'
pipeline_config_id("my-pipeline", "1")                          # 'pipeline_config:my-pipeline:1'
```

Which helper to use, and how gold facts are identified: [hashing.md](hashing.md).

## 5. Write a plugin

Subclass a hub ABC, declare `reads`, and let the host call
`assert_plugin_contract` at load. Worked example (including a plugin refused by
name): the [README quickstart](../README.md#quickstart). Contract detail:
[protocols/README.md](protocols/README.md).

## 6. Program against the registry

Depend on the narrowest Protocol you need and inject the client (admin ships
the canonical implementation; this repo never imports it):

| You… | Type your handle as |
|---|---|
| only read resources | `ReadOnlyResourceRegistry` |
| register corpus documents, bundles, fetchers, plugins, runs, pipeline configs, prompt templates | `ResourceRegistryClient` |
| register a graph backend (admin) | `GraphBackendRegistrar` / `ReadWriteResourceRegistry` |


## 7. Audit tools (CLI)

```bash
uv run python -m kgspin_interface.tools.audit_bundle --help
uv run python -m kgspin_interface.tools.audit_installation --help
uv run python -m kgspin_interface.tools.validate_join_spec --help
```

```text
usage: python -m kgspin_interface.tools.audit_bundle [-h] bundle_path
Audit a bundle.json file against the typed Bundle schema. Reports any out-of-
range tunings.

usage: python -m kgspin_interface.tools.audit_installation [-h] installation_path
Audit an installation config (YAML or JSON) against the InstallationConfig V1
schema. Reports out-of-range tunings.

usage: validate_join_spec.py [-h] lens
Validate a join-spec lens YAML file.
```

`audit_bundle` accepts a current v6.3 compiled artifact from a sibling
`kgspin-blueprint` checkout:

```text
$ uv run python -m kgspin_interface.tools.audit_bundle ../kgspin-blueprint/references/bundles/compiled/financial-v6.3.12/bundle.json
OK: ../kgspin-blueprint/references/bundles/compiled/financial-v6.3.12/bundle.json validates cleanly against the Bundle schema.
```

It exits 0. Only that one artifact was tried.
