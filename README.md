# kgspin-interface

> **Status:** **Open-source (Apache-2.0)** — part of the KGSpin open engine.

The **contract repo** for the KGSpin engine and its sibling repositories. Every type, protocol, and version
constant that crosses a repo boundary lives here. Runtime dependency surface is
`pydantic>=2.0` only — this repo is deliberately leaf-level so sibling repos
can pin it without pulling a transitive graph.

<!-- BEGIN GENERATED: readme-version (scripts/gen_models_doc.py) -->
Version: `0.60.0`.
<!-- END GENERATED: readme-version -->

## Mission

`kgspin-interface` is part of the **open-source KGSpin engine** — an open,
reproducible stack that turns documents into **provenance-backed, auditable**
knowledge graphs from a declared schema and an auditable runtime, instead of a
bespoke extraction pipeline per project. A bundle is a file: it is intended to
be driven by agentic workflows that the developer builds for their own corpus,
and the engine and compiler give such a workflow a checked, reproducible
target.

## Where this fits

`kgspin-interface` is the engine's contract layer: types, protocols, version
axes, and canonical hashing. It has no runtime, no retrieval, and no
corpus-specific data; because it is leaf-level (runtime dependency: pydantic
only), every other `kgspin-*` repo compiles against it.
**[kgspin-core](https://github.com/kgspin/kgspin-core)** is the
engine that runs extraction against these contracts;
**[kgspin-blueprint](https://github.com/kgspin/kgspin-blueprint)** holds
the schemas, bundles and genres; a registry service implements the Resource Registry contracts below;
a store adapter implements the graph-store port. Retrieval is layered: a product
application holds the world graph, and
**[kgspin-loom](https://github.com/kgspin/kgspin-loom)** joins graphs across
documents and sources.

## What this repo is

`kgspin-interface` holds the shared shapes that sibling KGSpin repos compile
against:

- **Bundle types** — the domain schema (entity types, relationship patterns,
  keywords, examples).
- **Plugin contract** — `BasePlugin` plus the four Hub ABCs
  (`DocumentPlugin`, `NormalizationPlugin`, `SynthesisPlugin`, `SievePlugin`)
  that the engine's plugin dispatch runs against.
- **The plugin-facing tunables contract** — `CompiledArtifact` (what a plugin
  reads off a compiled bundle) and `NATIVE_TUNABLES` (the reading surface,
  DERIVED from the domain-bundle dictionary of record). A plugin declares what
  it reads; `assert_plugin_contract` refuses a name no domain schema declares,
  naming the field.
- **Fetcher contracts** — `DocumentFetcher` (raw document bytes) and
  `GoldDataFetcher` (ground-truth triples). Distinct layers, distinct
  exception families.
- **Resource Registry contracts** — `Resource` envelope, `Pointer`
  discriminated union, per-kind metadata models, `ResourceRegistryClient`
  Protocol, stable-id helpers.
- **Pipeline runtime types** — `PipelineConfig`, `PipelineStage`,
  `OutputSchema`.
- **Schema gate** — `assert_schema_compatible`, `validate_pipeline_bundle`,
  `ProtocolMismatchError`. These check the version of the pre-v6 `Bundle`
  model (`SCHEMA_V2`, "5.3"); they reject the v6.3 compiled bundles that
  kgspin-blueprint ships.
- **Canonical hashing + stable ids** — `sha256_hex`, `sha256_file`, and the
  per-kind id helpers in `ids.py`.
- **The extraction record and its read port** —
  `ExtractionRecord` (the one graph record the extraction cache stores),
  the `GraphSource` Protocol that returns it, and a consumer contract-test
  kit in `kgspin_interface.testing`. See [docs/models.md](https://github.com/kgspin/kgspin-interface/blob/main/docs/models.md).
- **Version constants** — `SCHEMA_V2`, `DOCUMENT_FETCHER_CONTRACT_VERSION`,
  `PIPELINE_CONFIG_SCHEMA_VERSION`, `EXTRACTION_RECORD_FORMAT_VERSION`.

Types here are *shapes*. Values (YAML bundles, API clients, fetcher
implementations, registry persistence) live in the consuming repos.

### Public surface

<!-- BEGIN GENERATED: readme-surface (scripts/gen_models_doc.py) -->
Public surface at **0.60.0** — 471 names in `__all__`, from 41 modules. Per-symbol index: [docs/models.md](https://github.com/kgspin/kgspin-interface/blob/main/docs/models.md#export-index).

| Module | Names |
|---|---:|
| [`backend_factory`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/backend_factory.py) | 3 |
| [`bundle`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/bundle.py) | 11 |
| [`candidate_source`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/candidate_source.py) | 6 |
| [`compiled_lists`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/compiled_lists.py) | 44 |
| [`config.flags`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/config/flags.py) | 3 |
| [`domain_ontology`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/domain_ontology.py) | 22 |
| [`exceptions`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/exceptions.py) | 17 |
| [`extraction_batch`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/extraction_batch/) | 7 |
| [`extraction_method`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/extraction_method.py) | 1 |
| [`extraction_record`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/extraction_record.py) | 1 |
| [`extractor_tags`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/extractor_tags.py) | 4 |
| [`fetchers`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/fetchers.py) | 3 |
| [`gold`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/gold.py) | 16 |
| [`graph_source`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/graph_source.py) | 3 |
| [`graph_store`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/graph_store.py) | 37 |
| [`grow_live`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/grow_live.py) | 10 |
| [`hashing`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/hashing.py) | 2 |
| [`ids`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/ids.py) | 12 |
| [`ingest`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/ingest.py) | 4 |
| [`installation`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/installation.py) | 3 |
| [`landers`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/landers.py) | 1 |
| [`llm_alias`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/llm_alias.py) | 4 |
| [`master_binding`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/master_binding.py) | 32 |
| [`master_contract`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/master_contract.py) | 2 |
| [`master_diff`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/master_diff.py) | 7 |
| [`master_growth`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/master_growth.py) | 59 |
| [`master_promotion`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/master_promotion.py) | 8 |
| [`master_snapshot`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/master_snapshot.py) | 7 |
| [`models`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/models.py) | 9 |
| [`pipelines`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/pipelines.py) | 14 |
| [`plugin`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/plugin.py) | 5 |
| [`provenance`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/provenance.py) | 6 |
| [`registry_client`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/registry_client.py) | 4 |
| [`relationship_fields`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/relationship_fields.py) | 35 |
| [`resources`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/resources.py) | 22 |
| [`schema`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/schema.py) | 4 |
| [`schema_dictionary`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/schema_dictionary.py) | 4 |
| [`serializers`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/serializers/) | 1 |
| [`source_links`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/source_links.py) | 24 |
| [`tuning`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/tuning.py) | 8 |
| [`version`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/version.py) | 6 |
<!-- END GENERATED: readme-surface -->

### Deterministic and agentic runs: the choice is declared, not hidden

The value of the engine is control: a team declares, per corpus and per
pipeline, where on the deterministic ↔ agentic spectrum to run, and moves along
it as its bundle matures. Deterministic runs are reproducible, cheap and
governable; agentic runs buy recall where no mature bundle exists yet. This repo
fixes the shapes that make that choice explicit and auditable:

- `PipelineConfig` is a closed union of eight extractor specifications —
  discovery and fan-out modes at rapid/balanced/deep tiers, plus two agentic
  configurations — selected by one `extractor` field in the pipeline YAML. The
  bundle's `CompiledArtifact` and the `NATIVE_TUNABLES` it exposes are what
  a bundle edit changes. Moving a corpus toward determinism is a bundle and config change,
  not a plugin rewrite.
- Every `ExtractionRecord` header names its run tier — `deterministic` or
  `agentic` — and, for agentic runs only, the model and provider. It also
  carries the engine commit, flow and bundle hashes, genre and a digest of the
  document text, so a reader always knows which run produced a graph and from
  what.

## Who it's for

- **Sibling KGSpin repos** — every other `kgspin-*` component (the extraction
  engine, blueprint repositories, and the components a deployment may bring)
  depends on this repo.
- **External plugin authors** writing a `DocumentPlugin` / `NormalizationPlugin`
  / `SynthesisPlugin` / `SievePlugin` against the four plugin hubs (document, normalization, synthesis, sieve).
- **Partners** consuming compiled bundle artifacts.

If you're writing code that imports from `kgspin_interface`, this is the repo
that governs what's allowed to cross your boundary.

## Governance

What a data-science team gets from this repo:

- **Generated contracts cannot be hand-edited.** The structural key index from
  which the tunables contract is derived is a generated artifact; a hand edit
  is refused, and the file changes only by re-running its generator (see API
  reference below).

Runtime governance is enforced by the components that run extractions,
kgspin-core among them. This repo only fixes the record shapes those
processes write; it executes no runs and holds no gold.

## Status

Not a scaffold. The shipped modules are the contract the KGSpin engine and its
sibling repos compile against today.

## Installation

Requires **Python `>=3.11`**. Tested on macOS (Apple silicon). CI runs the tests on Linux with Python 3.11 to 3.13.
Windows is untested.
To use KGSpin, install the engine package:

```bash
pip install kgspin            # the engine: core, errors, this contract layer and blueprint
pip install 'kgspin[loom]'    # adds loom, for joining graphs across documents and sources
```

`kgspin` already includes `kgspin-interface`; you do not need to install it separately.

Install `kgspin-interface` on its own only when you need the contracts without the engine:
for example, you write an adapter or a plugin against these types and Protocols and do not run
extractions yourself.

```bash
pip install kgspin-interface
# or, with uv:
uv add kgspin-interface
```

Its only runtime dependency is `pydantic>=2.0`. Optional extras:

```bash
pip install 'kgspin-interface[text]'             # canonical_plaintext_from_html (BeautifulSoup)
pip install 'kgspin-interface[gold-jsonschema]'  # installs jsonschema, for validating gold files
```

The gold JSON Schema itself, `docs/contracts/gold-schema-v2.json`, is in this repository, not in the wheel. The YAML
checks of `kgspin-interface-validate` (`join-spec`, and `installation` on a YAML file) also need PyYAML
(`pip install pyyaml`).

To work on the contract itself, install from a clone with the dev extras
(tests and development tools):

```bash
git clone https://github.com/kgspin/kgspin-interface.git && cd kgspin-interface
uv sync --all-extras
# or, without uv:
python -m venv .venv && source .venv/bin/activate
pip install -e '.[dev]'
```

## Environment variables

**None in the package.** A source grep
(`grep -rn 'os.environ\|os.getenv\|getenv(' src/`) finds only two docstrings,
which describe what an adapter reads. `kgspin-interface` reads no environment
variables and no configuration at import time. It does no IO on import; a few
functions read files or call the network when you call them (for example,
`read_gold` reads a file and `LLMAliasResolver` calls the HTTP endpoint you
give it). A few scripts under `scripts/` read optional
variables, named in their own `--help`. Consumers that set environment
variables to drive *their* behavior own those variables in their own repos.

## Dependencies

- **Runtime:** `pydantic>=2.0`. Nothing else.
- **Dev (optional extras):** `pytest>=8`, `ruff`, `mypy`. Pinned in
  `pyproject.toml` under `[project.optional-dependencies].dev`.
- **External services:** none.
- **Other kgspin-\* repos:** none. The dependency edge runs the other way —
  sibling repos depend on this one.

```
kgspin-interface            →  (nothing beyond pydantic)
sibling repos (engine,      →  kgspin-interface
  blueprint, loom, and the
  components a deployment
  brings)
```

Any other edge is a design bug.

## Quickstart

Five-minute tour: import a model, hash a bundle, catch
`ProtocolMismatchError`. Copy-pasteable once the package is installed.

```python
from kgspin_interface import (
    ProtocolMismatchError,
    SCHEMA_V2,
    assert_schema_compatible,
    sha256_hex,
)
from kgspin_interface.bundle import Bundle, EntityType, EntitySubtype

# Build a minimal Bundle and hash it canonically.
bundle = Bundle(
    bundle_schema_version=SCHEMA_V2,
    name="demo",
    domain="example",
    version="v1",
    types=(
        EntityType(
            name="Person",
            subtypes=(
                EntitySubtype(
                    name="Researcher",
                    positive_examples=("Ada Lovelace",),
                ),
            ),
        ),
    ),
)
print(sha256_hex(bundle))  # the same on every machine

# The same content always hashes to the same bytes.
assert sha256_hex(bundle) == sha256_hex(Bundle(**bundle.model_dump()))

# Schema gate: pass when the declared version matches SCHEMA_V2.
assert_schema_compatible(bundle_schema_version=SCHEMA_V2)

# Mismatch fails fast with a structured error.
try:
    assert_schema_compatible(bundle_schema_version="1.9")
except ProtocolMismatchError as exc:
    print(exc.expected, exc.got)  # 5.3 1.9
```

Minimal plugin subclass — see [docs/protocols/](https://github.com/kgspin/kgspin-interface/blob/main/docs/protocols/README.md)
for each hub:

```python
from kgspin_interface import PluginContext, SCHEMA_V2, assert_plugin_contract
from kgspin_interface.plugin import SievePlugin


class LexiconSieve(SievePlugin):
    name = "lexicon-sieve"
    version = "0.1.0"
    # DECLARE what you read off the compiled artifact. Every name must be on
    # the plugin-facing tunables contract; `reads = ()` is fine for a plugin
    # that reads none. Declaring is what lets the check below refuse it.
    reads = ("relationship_precision",)

    def filter_triple(self, subject, predicate, obj, context: PluginContext) -> bool:
        levers = context.compiled_artifact.relationship_precision.get(predicate, {})
        sieve = levers.get("generic_endpoint_sieve") or {}
        if sieve.get("enabled") != "enabled":
            return True
        return str(obj).lower() not in {
            t.lower() for t in sieve.get("generic_noun_lexicon") or ()
        }


assert_plugin_contract(LexiconSieve)   # raises if a declared read is not on
assert LexiconSieve.schema_version == SCHEMA_V2   # the contract, naming it
```

**Not yet supported by kgspin-core.** kgspin-core 0.3.2 hands plugins its own
compiled-bundle object, which does not have the `CompiledArtifact` names such as
`relationship_precision`, and it does not call `assert_plugin_contract`. Under
the engine, this example raises `AttributeError` at its first triple; the engine
logs the error and keeps the triple, so the sieve removes nothing.

The plugin holds no domain content: every value it acts on is the artifact's
own declaration, so re-pointing it at another domain changes its behaviour with
no plugin edit.

A plugin written against a field that no domain schema declares fails
`assert_plugin_contract`:

```python
class Legacy(SievePlugin):
    name = "legacy"
    version = "0.1.0"
    reads = ("gazetteer_source",)          # died with the pre-v6.3 contract
    def filter_triple(self, *_): return True

assert_plugin_contract(Legacy)
# UndeclaredContractFieldError: Plugin 'legacy' declares reads of 1 field(s)
# the domain-bundle schema v6.3.3 does not declare: 'gazetteer_source'. ...
```

There is no rename table and no shim, by design: a guessed replacement that
lands on the wrong field restores the silent-wrong-default failure the refusal
exists to prevent.

## API reference

The public import surface is pinned in
[`src/kgspin_interface/__init__.py`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/__init__.py) `__all__`.
In-depth docs:

- [docs/protocols/](https://github.com/kgspin/kgspin-interface/blob/main/docs/protocols/README.md) — the four plugin hubs.
- [docs/protocols/candidate-source.md](https://github.com/kgspin/kgspin-interface/blob/main/docs/protocols/candidate-source.md) — the candidate source protocol for master growth.
- [docs/versioning.md](https://github.com/kgspin/kgspin-interface/blob/main/docs/versioning.md) — version axes and migration policy.
- [docs/hashing.md](https://github.com/kgspin/kgspin-interface/blob/main/docs/hashing.md) — canonical hashing and stable ids.
- [docs/models.md](https://github.com/kgspin/kgspin-interface/blob/main/docs/models.md) — module-level model map.
- The plugin-facing tunables contract is enumerated in
  [`bundle.py`](https://github.com/kgspin/kgspin-interface/blob/main/src/kgspin_interface/bundle.py) (`NATIVE_TUNABLES`), and each
  entry names the domain-bundle dictionary path it reads. The dictionary's
  structural key index is a GENERATED artifact — regenerate it with
  `uv run python scripts/generators/generate_domain_schema_key_index.py`,
  never by hand. The generator reads the domain-bundle dictionary from a
  `kgspin-blueprint` checkout beside this one (or `--dictionary PATH`); without
  one it exits with "domain-bundle dictionary not found".
- [docs/ENTRY-POINTS.md](https://github.com/kgspin/kgspin-interface/blob/main/docs/ENTRY-POINTS.md) — the four console scripts
  (`pyproject.toml [project.scripts]`) and their subcommands.

## Development

Run the test suite from a clone installed with the dev extras (see Installation):

```bash
uv run pytest
```

`pytest` is configured via `pyproject.toml` (`testpaths = ["tests"]`,
`pythonpath = ["src"]`). A few tests compare against sibling `kgspin-core` or
`kgspin-blueprint` checkouts; without them beside this one they skip.

## Contributing / ownership

- **Contract changes** (any signature in `src/kgspin_interface/`) are reviewed
  by the maintainers before they land.
- **Out-of-scope for this repo:** domain values, YAML bundles, API clients,
  registry persistence. Those belong in sibling repos.
- How to contribute (licence, DCO sign-off, tests): [CONTRIBUTING.md](https://github.com/kgspin/kgspin-interface/blob/main/CONTRIBUTING.md).
  Code of conduct: [CODE_OF_CONDUCT.md](https://github.com/kgspin/kgspin-interface/blob/main/CODE_OF_CONDUCT.md).
  Security reports: [SECURITY.md](https://github.com/kgspin/kgspin-interface/blob/main/SECURITY.md), never a public issue.

## Contact

General questions: **info@kgspin.pro**. Security issues: **security@kgspin.pro**
(see [SECURITY.md](https://github.com/kgspin/kgspin-interface/blob/main/SECURITY.md)).

## Data protection

**Data protection.** This software processes whatever text you give it, which may include personal data. It sends
no data to this project's authors; if you configure a mode that calls an external model provider, the text you
process is sent to that provider under your account and its terms. If you deploy it, you are responsible for
complying with the data-protection and privacy law that applies where you run it and to the data you process (for
example the GDPR), including the lawful basis for processing, retention, and the rights of the people named in your
documents. This package downloads no model weights; the KGSpin engines built on it download them from
third-party endpoints at run time (see SECURITY.md).

## Licence

Apache License 2.0 — see [LICENSE](https://github.com/kgspin/kgspin-interface/blob/main/LICENSE) and [NOTICE](https://github.com/kgspin/kgspin-interface/blob/main/NOTICE). Copyright 2026 Pireno, LLC.

Models and data: this package loads no model; the data it carries (test fixtures only) is listed in
[MODEL_AND_DATA_CARD.md](https://github.com/kgspin/kgspin-interface/blob/main/MODEL_AND_DATA_CARD.md).

This project is built with AI-assisted development, using an
[agentic workflow template](https://github.com/apireno/agent-workflow-template).
