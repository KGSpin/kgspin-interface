# Gold schema v2: the gold file wire shape

**Owner:** kgspin-interface (contract layer) · **Since:** 0.43.0
**Machine-readable:** [`gold-schema-v2.json`](gold-schema-v2.json) (JSON Schema 2020-12)
**Reader:** `kgspin_interface.gold`: `read_gold`, `detect_schema`, `normalise_fact`, `migrate_v1_fact`

This page describes the files a gold set is stored in, so that any scorer reads them the same
way. It carries no gold data.

## The two shapes

Every gold file declares `gold_schema` at the top level. If it is absent or `null`, the file is schema 1. The reader then logs a WARNING but does not refuse the file. Any value other than 1 or 2 is refused (`GoldSchemaError`).

| | Schema 1 | Schema 2 |
|---|---|---|
| File | a JSON array of facts, or an object with the facts under `facts` or `relationship_facts` | `{"gold_schema": 2, "self_reference_tokens": [...], ...provenance, "relationship_facts": [...]}` (`facts` is also accepted, but exactly one container is allowed) |
| Member strings | `subject`/`object` **or** `subject_text`/`object_text` | **kept**, for schema-1 readers |
| Typed members | none | `subject_member` / `object_member`: **the authority** |
| `compact` | none | `[<subject compact>, predicate, <object compact>]`, stored |

A fact carries `predicate` and `evidence`, plus `fact_id` or `gold_id`. It carries each side's text under exactly one of `subject`/`subject_text` (likewise for `object`). Optional fields are `doc_id`, `importance`, `admissible` and `adjudication`. Any other key (`evidence_source`, `arm`, `split`, `literal`, `admissibility`, `tier`, …) is provenance and passes through untouched.

A member (`subject_member`, `object_member`) is exactly one of:

```json
{"surface": "Northeastern University", "type": "COMPANY"}                      // type may be null
{"surface": "We", "type": "SELF_REF", "self_ref": true, "resolved": null}      // resolved: the name, when known
```

`surface` is always the text as printed in the evidence sentence. `resolved` names the entity a self-reference denotes when the document's main entity is known, for example a company filing. For a paper with no declared protagonist it is `null`. A writer should always write `type` (`"SELF_REF"` on a self-reference). A reader also accepts a self-reference member without `type`.

A member's **compact** form is `["SELF_REF", surface]` for a self-reference and `[type or "?", surface]` otherwise, for example `[["PERSON", "Jane Doe"], "holds_position_at", ["COMPANY", "Northeastern University"]]`. It exists for display, but it **is stored**, and the reader refuses a `compact` that disagrees with the members.

A schema-2 fact's member strings are **not** required to equal the member surfaces. A migrated row keeps `subject_text: "Example Corp."` for schema-1 readers while its `subject_member` is the self-reference "the Company".

## Reading

`read_gold(path) -> GoldDoc` hands back every fact in the schema-2 shape, whatever the file declared. **Readers key on the member pair**, never on the strings, so no scorer or adjudicator branches on the shape.

- **Schema 1:** every key is carried verbatim, and the pair is **synthesised**: `subject_member`/`object_member` = `{"surface": <string>, "type": null}`, plus the matching `compact` (`["?", surface]`). No self-reference is inferred at read time, not even for a bare "We".
- **Schema 2:** facts are validated and passed through unchanged. A schema-2 file round-trips through `GoldDoc.to_dict()`.
- **Refusals:**
  - member keys or `compact` in a file that doesn't declare schema 2;
  - a side with no string, or with both `subject` and `subject_text`;
  - a typed member missing `type`, or a self-ref member missing `resolved`;
  - `resolved` on a plain member;
  - a `compact` that disagrees with the members;
  - a fact without an id;
  - a missing or doubled fact container;
  - a malformed `self_reference_tokens`.

## The migration rule (schema 1 → 2)

`migrate_v1_fact(fact, main_entity, self_ref_tokens)` implements the rule as a pure function:

> A member whose string **equals `main_entity`** and is **absent** from the fact's evidence sentence, while a declared self-reference token **is present** in that sentence, becomes `{"surface": <the token as printed in the sentence>, "type": "SELF_REF", "self_ref": true, "resolved": main_entity}`. Every other member becomes `{"surface": <string>, "type": null}`. Every existing key is kept verbatim, including `gold_id`/`fact_id` and the member strings. The only keys added are `subject_member`, `object_member` and `compact`.

- **Presence:** case-insensitive and on word boundaries. `'` and `’` are interchangeable, and any run of whitespace matches a space. The token "we" does not match inside "were".
- **Several tokens present:** the earliest in the sentence wins; on a tie, the longest.
- **Equals:** exact string equality with `main_entity`. A variant spelling is carried verbatim and fails closed.
- **Tokens are injected:** they come from the artifact's `protagonist.self_reference`. This layer ships no token list.
- **Idempotent:** a fact that already carries members passes through, so `migrate(migrate(x)) == migrate(x)` and `normalise(migrate(x), 2) == migrate(x)`.

Example (a synthetic fact, main entity "Example Corp."): subject "Example Corp.", evidence "Widgets are the Company’s main product line.". The fact keeps `subject_text: "Example Corp."` and gains `subject_member: {"surface": "the Company", "type": "SELF_REF", "self_ref": true, "resolved": "Example Corp."}` and `compact: [["SELF_REF", "the Company"], "offers", ["?", "Widgets"]]`.
