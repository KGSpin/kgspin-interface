# Candidate source (master growth)

## What it is

The protocol a master-data store implements so the engine can grow masters while it binds
entities. The engine asks the source for the masters that might be a name; the source answers
with candidate rows. A source that also stores growth applies the engine's output block.

Source: [`src/kgspin_interface/candidate_source.py`](../../src/kgspin_interface/candidate_source.py)
(the protocol) and [`src/kgspin_interface/master_growth.py`](../../src/kgspin_interface/master_growth.py)
(the shapes). This repo holds shapes, validation and the conformance kit only. Matching,
admission and holding are the engine's; searching and storing are the source's.

## Two levels

| Level | Protocol | Methods | Capability |
|---|---|---|---|
| 1 | `CandidateLookup` | `describe()`, `lookup(name, entity_type, type_family, *, doc_id)` | `"lookup"` |
| 2 | `CandidateStore` | level 1, plus `state()`, `held(would_be_id, *, doc_id)`, `apply(output)` | `"lookup_and_store"` |

`describe()` returns a `CandidateSourceInfo`: a name, the capability, an optional version and an
optional `ScoreScale`. A level-1 source may only snap names to existing masters: an engine asked to
grow against it refuses with `source_lookup_only`.

## What `lookup` returns

A tuple of `GrowthCandidate` rows, all in the asked type family, in candidate order:

- order is `(-search_score_ppm, -search_hits, master_id)`; a missing score or hit count sorts last;
- `search_rank` is the row's position, counting from 1 (`rank_candidates` sorts and numbers);
- rows that tie are all returned or all left out, never split;
- every master whose name or alias equals the asked name (under `raw_name_of`: case and spacing
  ignored, punctuation kept, so "Hub-Pro" is not "Hub Pro") is always returned, however far down
  the order. A grown master's name equals the name its id was made from, so this includes the
  master whose id is the asked name's grown id;
- more rows than `GROWTH_CANDIDATE_CEILING` (128) is refused with `candidate_overflow`, never cut;
- `makers` is `None` when the source does not supply makers, and `()` when it knows of none;
- a source that declares a `ScoreScale` may give each candidate its raw score as decimal text
  (`source_score`, for example `"85"` or `"0.3"`) together with `source_score_ppm`, made by
  `source_score_ppm(source_score, scale)`. The two come together. The candidate set carries the
  declared scale (`score_scale`) and refuses a score with no scale, a raw score outside the scale,
  and a ppm that is not the raw score normalised on the scale. A source that gives no scores is
  fully valid;
- numbers are read by one conversion, `exact_number`, from their decimal text, so `0.3` is exactly
  3/10 for a setting and for a source score alike; a float that does not print as a plain number
  (an array library's scalar, for example) is refused;
- `source_metrics` carries up to 16 named readings, each an integer, a boolean or a short string
  (keys up to 64 characters, strings up to 256). They are recorded only, never ranked on, and left
  out of a decision's id, so an outside reading that drifts does not change the id of an
  identical decision.

The same state and the same question give the same bytes.

## What a level-2 source adds

- `state()` returns the `MasterStateRef` the next document starts from: the snapshot id plus the
  growth log position and head.
- `held(would_be_id, *, doc_id)` returns the `HeldEvidence` for a name not yet admitted: documents
  seen, their genres and per-maker counts, counting only documents other than `doc_id`.
- `apply(output)` stores one document's `GrowthOutput` (writes, held rows, observations) as log
  lines in `log_ops()` order, all or nothing. A refused block leaves the state unchanged. It
  refuses (`growth_refused`) a `master.create` of a master it already holds, including an
  identical re-create such as a resumed load sends again; an alias or observation for a master it
  does not hold; and an `alias.grow` whose `type_family` is not the target master's.
- A write's `authority` is the authority of record of the master written: `grown` for a create,
  and for an alias the target master's own authority (`grown` exactly when the target is a grown
  master, whose id starts `grown:`).

## What the caller passes

- `resolve_master_growth(types, genre, *, genres_of_record=...)`: the engine always passes the
  genre list of record, so an unknown genre is refused; a missing genre is refused as
  `genre_missing`.
- `GrowthInput(genre=None)` is a plain validation error; the caller reports it as
  `genre_missing`.

## Ranking

The settings' `match.ranking` says which score orders the decision's candidates: `core` (the
engine's own score), `source` (the source's normalised score) or `blend` (a weighted mix, weight
`blend_weight`). When a ranking needs a source score and a candidate has none, the decision
records `ranking_used = "core_fallback"`.

## Conformance kit

```python
from kgspin_interface.testing import candidate_source_conformance

for check in candidate_source_conformance(make_source):
    check()  # raises AssertionError naming the broken obligation
```

`make_source(seed)` builds a fresh source holding `seed.masters` (from `candidate_source_seeds()`).
The kit imports nothing beyond this package. Level-1 checks: `describe`, `shapes_and_order`,
`ties_kept`, `exact_fetch`, `overflow`, `score_scale`, `deterministic`. The seeds fill the
ceiling exactly, so a source that cuts at any size below it drops an exact master or splits a
tie. A source that declares
`lookup_and_store` also gets `state`, `apply_visible`, `held_prior_only`, `apply_all_or_nothing`
and `twice_run`.

`ScriptedCandidateLookup` and `ScriptedCandidateStore` in `kgspin_interface.testing` are canned
sources that pass the kit: they answer from fixed rows and do no searching of their own.
