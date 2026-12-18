# Changelog

## 0.60.0

Master growth moves to format 2, and the candidate source protocol is new. No users depend on
format 1, so it is removed, not translated: a format-1 decision or candidate set is refused.

- Settings replace the growth declarations. `MasterGrowthSettings` holds a mode (`grow`,
  `snap_only` or `off`), match settings (`threshold`, `maker_must_agree`, `ranking`, and
  `blend_weight` for a blended ranking) and admission settings (`min_documents`, `min_genres`,
  `min_same_maker_documents`). Decimals in a settings record become parts per million; more than
  six decimal places is refused. A type with no settings does not grow. A genre record replaces
  the type's base record whole. `resolve_master_growth` reads a settings mapping for one genre;
  `growth_settings_types` reads the interim settings file (`kgspin-growth-settings/1`).
- `TypeGrowthDeclaration`, `MasterGrowthCriteria`, their rules and the string-shape admission
  fields are removed. The fixed values are constants: the grown authority, the match margin, the
  one-token rule, the hold minimum and the candidate ceiling (128).
- `type_family_of` reads an entity type's parent from the compiled artifact.
- Candidate sets carry search hit counts, makers, a source score on a declared scale, a few named
  source readings, and the held evidence for the name. Candidates are ordered by score, then hits,
  then id; more than the ceiling is refused with `candidate_overflow`, never cut.
- `GrowthDecision` format 2 records the mode, genre, type family, document sequence number, the
  log op it asks for, the tests it ran, which ranking it used and the settings hash. It no longer
  records the master state after or a log entry: the engine returns those in one
  `GrowthOutput` block per document (`writes`, `held`, `observations`).
- `GrowthRefused` names a closed set of refusal reasons. The decision reasons hold no
  "no candidates" or "below threshold": such a name falls through to admission and hold.
- New `CandidateLookup` and `CandidateStore` protocols, `CandidateSourceInfo`, `ScoreScale` and
  `source_score_ppm`. See [docs/protocols/candidate-source.md](docs/protocols/candidate-source.md).
- New conformance kit, `kgspin_interface.testing.candidate_source_conformance`, with scripted
  sources that pass it. The in-memory fake now grows through a scripted source.
- One number conversion, `exact_number`, reads settings decimals and source scores from their
  decimal text, so `0.3` is 300000 ppm on both paths. A float that does not print as a plain
  number is refused.
- A candidate carries the source's raw score as decimal text (`source_score`) beside
  `source_score_ppm`; the candidate set carries the declared `score_scale` and refuses a pair that
  disagrees. `ScoreScale` bounds dump as decimal text.
- `source_metrics` are bounded (16 keys, keys up to 64 characters, strings up to 256) and left out
  of a decision's id.
- Stricter decision records: an exact alias matched on an equal name, the fuzzy margin, the score
  formula, and the reasons `below_margin`, `admission_refused` and
  `core_fallback` each checked against what the record holds.
- An `alias.grow` carries its target master's authority, and a store refuses one of another
  type family.
- The master contract digest and vectors change with these shapes.

## 0.59.1

Packaging only; no change to the contract (types, Protocols, version constants or hashing are those of 0.59.0).

- Published on PyPI: `pip install kgspin-interface`. The README, which is also the PyPI project page, now installs by
  pip, and its links are absolute so they resolve on PyPI.
- SECURITY.md, CONTRIBUTING.md and docs/installation.md no longer say the package is not on PyPI.
- A release workflow builds, checks and publishes each `v*` tag: TestPyPI first, then PyPI behind a reviewed
  environment, using trusted publishing.

## 0.59.0

First public release. The contract types, Protocols, version constants and canonical hashing that `kgspin-core`,
`kgspin-blueprint` and `kgspin-loom` build against. See [README.md](README.md) for the public surface and
[docs/versioning.md](docs/versioning.md) for the version axes and their bump rules.
