#!/usr/bin/env python3
"""GENERATOR — the vendored structural key index of the domain-bundle dictionary.

Emits ``src/kgspin_interface/schemas/domain-schema-keys.json``: the set of field
PATHS the ratified domain-bundle dictionary declares, with each path's declared
value-type. Nothing else crosses the repo boundary.

WHY VENDOR AT ALL. The plugin-facing tunables contract in
``kgspin_interface.bundle`` is DERIVED from the dictionary — a tunable this
package exposes that the dictionary does not declare is a contract defect, and
``tests/test_native_contract_derivation.py`` fails on it. That test has to run
in CI, in a wheel, and on a clone with no sibling repos, so the derivation input
travels with the package. The dictionary itself stays where it is: this repo
never edits kgspin-blueprint, and re-running this generator is the only way the
vendored copy changes.

WHY ONLY PATHS AND TYPES. kgspin-interface is domain-agnostic (an engine repo
carries zero domain content). The dictionary's ``description:`` and
``example:`` leaves carry a consumer's domain vocabulary — type names, example
tokens, self-reference literals. They are DROPPED here, deliberately and not as
a size optimisation: vendoring them would import one customer's domain into the
contract layer, which the repo-purity lint exists to prevent. Placeholder
segments (``<SPACY_TYPE>``, ``<DOMAIN_TYPE>``, ``<REL_NAME>``, ``<SECTION_NAME>``)
are the dictionary's own generic key-domain markers and are kept verbatim.

Usage::

    python scripts/generators/generate_domain_schema_key_index.py \
        [--dictionary PATH] [--out PATH] [--check]

``--dictionary`` defaults to ``$KGSPIN_DOMAIN_SCHEMA_DICTIONARY``, then to the
sibling checkout ``../kgspin-blueprint/references/schemas/v6.3.3.yaml``. Nothing
in the package reads that path at run time — only this generator does.
``--check`` re-derives and exits non-zero when the vendored file is stale.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

import yaml

REPO = Path(__file__).resolve().parents[2]
DEFAULT_OUT = REPO / "src" / "kgspin_interface" / "schemas" / "domain-schema-keys.json"
DEFAULT_DICTIONARY = (
    REPO.parent / "kgspin-blueprint" / "references" / "schemas" / "v6.3.3.yaml"
)

#: The marker keys a dictionary node uses to DESCRIBE itself. A node carrying
#: any of them is a declared FIELD; a node carrying none is ordinary data (the
#: contents of an ``example:``, say) and is not walked into.
#:
#: Membership is decided on the CHILD node, never on the child's NAME — the
#: dictionary declares a real field called ``identity.description``, and a
#: name-based filter drops it while keeping the prose it was meant to skip.
_DESCRIPTOR_KEYS = frozenset(
    {"description", "value", "example", "example_key", "issued_only"}
)

#: Header keys of the dictionary FILE — they describe the schema, they are not
#: fields of an instance. ``scripts/v63/dictionary.py`` in kgspin-blueprint skips
#: the same set when it builds the instance skeleton.
_HEADER_KEYS = ("artifact", "schema_version", "status", "legacy_key_index")


def _is_field(node: Any) -> bool:
    return isinstance(node, dict) and bool(_DESCRIPTOR_KEYS & set(node))


def _walk(node: Any, path: str, out: dict[str, str]) -> None:
    """Record ``path`` and recurse into its declared sub-fields.

    A node's declared type is its ``value:``; a pure container (``precision``,
    ``examples``, ``identity.provenance``) has none and records the empty
    string. Two of the precision levers carry ``value:`` AND sub-fields — the
    6.3.2 bare enum and the 6.3.3 block, both legal — and both spellings are
    recorded, because the gate checks whichever one an instance used.
    """
    if not isinstance(node, dict):
        return
    raw_value = node.get("value")
    out[path] = str(raw_value).strip() if isinstance(raw_value, (str, int, float)) else ""
    for key, child in node.items():
        if _is_field(child):
            _walk(child, f"{path}.{key}" if path else str(key), out)


def derive(dictionary_path: Path) -> dict[str, Any]:
    raw = dictionary_path.read_bytes()
    doc = yaml.safe_load(raw.decode("utf-8"))
    paths: dict[str, str] = {}
    for top in doc:
        if top in _HEADER_KEYS:
            continue
        _walk(doc[top], str(top), paths)
    return {
        "artifact": str(doc.get("artifact", "")),
        "schema_version": str(doc.get("schema_version", "")),
        "source_file": dictionary_path.name,
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "generator": "scripts/generators/generate_domain_schema_key_index.py",
        "paths": dict(sorted(paths.items())),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dictionary", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args(argv)

    dictionary = args.dictionary or Path(
        os.environ.get("KGSPIN_DOMAIN_SCHEMA_DICTIONARY") or DEFAULT_DICTIONARY
    )
    if not dictionary.is_file():
        print(
            f"error: domain-bundle dictionary not found at {dictionary}.\n"
            f"       Pass --dictionary, or set KGSPIN_DOMAIN_SCHEMA_DICTIONARY.",
            file=sys.stderr,
        )
        return 2

    index = derive(dictionary)
    rendered = json.dumps(index, indent=2, sort_keys=False, ensure_ascii=False) + "\n"

    if args.check:
        current = args.out.read_text(encoding="utf-8") if args.out.is_file() else ""
        if current != rendered:
            print(
                f"STALE: {args.out} does not match {dictionary}. "
                f"Re-run without --check.",
                file=sys.stderr,
            )
            return 1
        print(f"OK: {args.out} is current against {dictionary}")
        return 0

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(rendered, encoding="utf-8")
    print(
        f"wrote {args.out} — {len(index['paths'])} declared paths from "
        f"{index['source_file']} (schema_version {index['schema_version']})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
