"""Demo — kgspin-interface 0.59.0: the compiled-lists contract.

Prints one section per contract part (§P1.1–§P1.5, §P1.7). Synthetic data only; no files,
no network, no model.
Run: ``uv run python scripts/demo/compiled_lists_059.py``.
"""

from __future__ import annotations

import hashlib
import json

import kgspin_interface
from kgspin_interface.compiled_lists import (
    COMPILED_LISTS_CONTRACT_DIGEST,
    ORIGINS_REQUIRED_FROM_SCHEMA,
    CompiledListField,
    CompiledMapField,
    CompiledSingleField,
    ListEntryOrigin,
    origins_required,
    parse_file_id,
    parse_list_reference,
    read_compiled_lists,
    source_kind,
)
from kgspin_interface.hashing import canonical_bytes
from kgspin_interface.master_contract import MASTER_CONTRACT_DIGEST
from kgspin_interface.testing import COMPILED_LIST_CASES, compiled_list_case_model

REF = "fixtures/lists@1.0.0#tokens"
INC = "fixtures/defaults@1.0.0"


def _o(source):
    return {"source": source, "removed_by_not": False}


def _refusal(label: str, fn) -> None:
    try:
        fn()
    except ValueError as exc:  # pydantic ValidationError is a ValueError
        errors = getattr(exc, "errors", None)
        if callable(errors):
            err = errors()[0]
            loc = ".".join(str(p) for p in err["loc"])
            text = f"{loc}: {err['msg']}" if loc else err["msg"]
        else:
            text = str(exc)
        print(f"  refused [{label}]: {text[:150]}")
    else:
        print(f"  ACCEPTED [{label}] (unexpected)")


def _list(entry_type, entries, origins=None, **kw):
    return CompiledListField.model_validate(
        {"entry_type": entry_type, "entries": entries,
         "origins": origins if origins is not None else [_o("inline") for _ in entries], **kw})


def main() -> None:
    print(f"kgspin_interface {kgspin_interface.__version__}")

    print("\n§P1.1 reference grammar (core's: <file>@<X.Y.Z>#<list>)")
    ref = parse_list_reference(REF)
    print(f"  {REF} -> file={ref.file} version={ref.version} list={ref.list}")
    print(f"  {INC} -> {parse_file_id(INC)}")
    print(f"  source kinds: inline={source_kind('inline')} {REF}={source_kind(REF)} "
          f"{INC}={source_kind(INC)}")
    _refusal("version not X.Y.Z", lambda: parse_list_reference("a@1.0#x"))
    _refusal("dot-dot segment", lambda: parse_list_reference("a/../b@1.0.0#x"))

    print("\n§P1.2 origin record")
    one = ListEntryOrigin.model_validate(_o(REF))
    two = ListEntryOrigin.model_validate(_o([REF, "inline"]))
    print(f"  one source: {canonical_bytes(one).decode()}")
    print(f"  arrived twice: {canonical_bytes(two).decode()}")
    _refusal("one-element array", lambda: ListEntryOrigin.model_validate(_o([REF])))
    _refusal("repeated source", lambda: ListEntryOrigin.model_validate(_o([REF, REF])))
    _refusal("removed_by_not true in __origins",
             lambda: _list("words", ["a"], [{"source": REF, "removed_by_not": True}]))

    print("\n§P1.3 entry types (one refusal per class)")
    _refusal("non-string in words", lambda: _list("words", ["a", {"ref": REF}]))
    _refusal("empty word", lambda: _list("words", [""]))
    _refusal("pattern missing meaning", lambda: _list("pattern", [{"key": "k", "pattern": "^a"}]))
    _refusal("pattern unknown key",
             lambda: _list("pattern", [{"key": "k", "pattern": "^a", "meaning": "m", "x": 1}]))
    _refusal("legal form with no letter", lambda: _list("legal_form", [{"form": "..."}]))
    _refusal("nested provenance value",
             lambda: _list("legal_form", [{"form": "F", "note": {"n": 1}}]))
    _refusal("duplicate legal form by key", lambda: _list("legal_form", [{"form": "F.G."},
                                                                          {"form": "fg"}]))
    _refusal("duplicate word", lambda: _list("words", ["a", "a"]))

    print("\n§P1.4 field shapes, the record reader and the 6.3.47 gate")
    _refusal("origins not parallel", lambda: _list("words", ["a", "b"], [_o("inline")]))
    _refusal("map key of another type", lambda: CompiledMapField.model_validate(
        {"entry_type": "words", "keys": {"k": {"entry_type": "pattern", "entries": [],
                                               "origins": []}}}))
    _refusal("single with two sources", lambda: CompiledSingleField.model_validate(
        {"value": "sov", "origin": _o([REF, "inline"])}))
    for v in ("6.3.44", "6.3.46", "6.3.47", "6.4.0"):
        print(f"  origins_required({v}) = {origins_required(v)}")
    print(f"  ORIGINS_REQUIRED_FROM_SCHEMA = {ORIGINS_REQUIRED_FROM_SCHEMA}")
    record = next(c for c in COMPILED_LIST_CASES if c.kind == "record").payload
    types = {"words": {"kind": "list", "entry_type": "words"}, "order": {"kind": "single"}}
    fields = read_compiled_lists(record, field_types=types, schema_version="6.3.47")
    print(f"  record read at 6.3.47: fields {sorted(fields or {})}")
    print(f"  record absent at 6.3.46: "
          f"{read_compiled_lists(None, field_types=types, schema_version='6.3.46')}")
    _refusal("record absent at 6.3.47",
             lambda: read_compiled_lists(None, field_types=types, schema_version="6.3.47"))
    _refusal("record present at 6.3.46",
             lambda: read_compiled_lists(record, field_types=types, schema_version="6.3.46"))
    _refusal("undeclared key in lists", lambda: read_compiled_lists(
        record, field_types={"words": types["words"]}, schema_version="6.3.47"))

    print("\n§P1.5 the three parts that are ordinary contract")
    import kgspin_interface.compiled_lists as cl
    print(f"  PROVISIONAL_SHAPE_PARTS present: {hasattr(cl, 'PROVISIONAL_SHAPE_PARTS')}")
    print(f"  key suffixes: {cl.ORIGINS_SUFFIX} {cl.REMOVED_SUFFIX}")
    inc_origin = ListEntryOrigin.model_validate(_o(INC))
    print(f"  include origin {INC}: {canonical_bytes(inc_origin).decode()}")
    rec = {"value": "z", "source": REF, "removed_by_not": True, "not_position": 0,
           "not_source": INC}
    removed = _list("words", ["a"], removed=[rec])
    print(f"  removed record: {canonical_bytes(removed.removed[0]).decode()}")

    print("\n§P1.7 known-answer cases and digests")
    hashes = []
    for case in COMPILED_LIST_CASES:
        model = compiled_list_case_model(case)
        got = hashlib.sha256(canonical_bytes(model)).hexdigest()
        raw = json.dumps(case.payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        stdlib = hashlib.sha256(raw.encode()).hexdigest()
        hashes.append(got)
        print(f"  {case.name:20} kind={case.kind:6} sha256={got[:16]}… pinned={got == case.sha256} "
              f"stdlib={stdlib == got} round_trip={model.model_dump(mode='json') == case.payload}")
    print(f"  cases_sha256 {hashlib.sha256(''.join(hashes).encode()).hexdigest()}")
    print(f"  COMPILED_LISTS_CONTRACT_DIGEST = {COMPILED_LISTS_CONTRACT_DIGEST}")
    print(f"  MASTER_CONTRACT_DIGEST         = {MASTER_CONTRACT_DIGEST}")
    print("  master digest unchanged from 0.58.0: "
          f"{MASTER_CONTRACT_DIGEST.startswith('22a2df3d85f580cf')}")


if __name__ == "__main__":
    main()
