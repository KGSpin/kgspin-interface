# Model and data card: kgspin-interface

**Version:** `v0.60.0`

## Models loaded

None. This package loads, downloads and runs no machine-learning model. Model names appear in it only as data in its
types (for example bundle credibility fields such as `gliner`, and `ModelPin` entries in an installation config). The
KGSpin packages that run extraction load the models; their own cards name them, with source endpoints and licences.

## Data carried in this repository

| data | path | source | licence | contains gold evaluation data? |
|---|---|---|---|---|
| Synthetic test fixtures: join-spec lenses (valid and malformed), a demo entity, an installation-config wire shape, a serialization baseline | `tests/fixtures/join_spec/`, `tests/fixtures/demo_entity.json`, `tests/fixtures/installation/`, `tests/fixtures/baseline-pre-batch.json(.sha256)` | written for this repository; placeholder names only (for example "Acme") | Apache-2.0 | no |
| Contract snapshots: field sets of earlier releases, and the list of names other KGSpin repositories import | `tests/fixtures/*-field-sets-*.json`, `tests/fixtures/sdk-cross-repo-census-20261113.json` | generated from this package's own models and imports | Apache-2.0 | no |
| Structural key index of the domain-bundle schema 6.3.3 (field paths and value types only; descriptions and examples dropped) | `src/kgspin_interface/schemas/domain-schema-keys.json` | generated from the KGSpin blueprint schema `v6.3.3.yaml` | Apache-2.0 | no |
| Master-contract field sets and known-answer vectors | `src/kgspin_interface/schemas/master-contract-v1.json` | generated from this package's models | Apache-2.0 | no |
| JSON Schemas (file formats only) | `schemas/join-spec.schema.json`, `docs/contracts/gold-schema-v2.json` | generated / written for this repository | Apache-2.0 | no: the gold schema describes a file format and contains no gold records |

Gold-standard evaluation data, grader prompts and calibration records are **not** included in this repository.

## Intended use

Every file is a synthetic fixture, a generated contract snapshot or a format schema used by the tests and the
generators. None is training or evaluation data.

## Limitations

- This package verifies no model weights. A `ModelPin` pins a model by task, domain and version, and the model
  records in `kgspin_interface.models` carry hash and signature fields as data. The engines built on these types do
  not yet verify downloaded weights against a hash. See SECURITY.md.
- Some field names in the bundle types reflect the domains the engine was first built on (for example
  `registrant_role`, `financial_company_context_keywords`); their behaviour is domain-agnostic.
