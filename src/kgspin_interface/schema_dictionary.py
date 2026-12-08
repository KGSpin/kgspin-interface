"""The domain-bundle DICTIONARY OF RECORD, as this package sees it.

The ratified domain-bundle dictionary (kgspin-blueprint
``references/schemas/v6.3.3.yaml``) says which fields a compiled artifact may
carry. This module is the read side of that statement inside kgspin-interface:
it answers *is this path declared?*, and nothing else.

WHY IT EXISTS. The plugin-facing tunables contract in
:mod:`kgspin_interface.bundle` is **derived** from the dictionary rather than
maintained beside it. Before this module the contract mirrored a *different*
artifact — kgspin-core's private runtime tunables dataclass — and did so by
hand, so a field could enter the contract that no domain could ever author and
no compiled artifact would ever carry. Nineteen of them did, and stayed for
three months. A derived contract cannot acquire one: a tunable whose declared
schema path is not in :func:`declared_paths` fails
``tests/test_native_contract_derivation.py`` by name.

WHAT IT DOES NOT DO. There is no rename table and no compatibility shim here
("no backwards compat"). A dead field's name resolves
to *not declared*, the refusal names it, and the author goes to the dictionary.
Mapping the old name to a new one would be the shim under another word.

The vendored index is a GENERATED artifact — see
``scripts/generators/generate_domain_schema_key_index.py``. Never hand-edit it.
"""

from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources
from typing import Any

__all__ = [
    "DOMAIN_SCHEMA_KEY_INDEX",
    "declared_paths",
    "domain_schema_version",
    "is_declared_path",
    "path_value_type",
    "undeclared",
]

#: Package-relative location of the generated index.
DOMAIN_SCHEMA_KEY_INDEX = "schemas/domain-schema-keys.json"


@lru_cache(maxsize=1)
def _index() -> dict[str, Any]:
    text = (
        resources.files("kgspin_interface")
        .joinpath(DOMAIN_SCHEMA_KEY_INDEX)
        .read_text(encoding="utf-8")
    )
    index: dict[str, Any] = json.loads(text)
    return index


def domain_schema_version() -> str:
    """The dictionary version this package derives its contract from."""
    return str(_index()["schema_version"])


@lru_cache(maxsize=1)
def declared_paths() -> frozenset[str]:
    """Every field path the dictionary declares.

    Paths are dotted and use the dictionary's own generic key-domain markers
    for open key spaces: ``ontology.<SPACY_TYPE>.<DOMAIN_TYPE>.keywords``,
    ``relationships.<REL_NAME>.self_loop``. The markers are structural — this
    package enumerates no consumer's type or predicate names.
    """
    return frozenset(_index()["paths"])


def path_value_type(path: str) -> str | None:
    """The declared value-type for ``path``, or ``None`` if it is undeclared.

    A declared container (``relationships.<REL_NAME>.precision``) answers the
    empty string: it exists, and it has no value of its own.
    """
    paths: dict[str, str] = _index()["paths"]
    return paths.get(path)


def is_declared_path(path: str) -> bool:
    return path in declared_paths()


def undeclared(paths: tuple[str, ...] | list[str] | frozenset[str]) -> tuple[str, ...]:
    """Which of ``paths`` the dictionary does NOT declare, in the given order.

    The refusal helper: callers name every offending path at once rather than
    failing on the first, so an author fixing a plugin sees the whole list.
    """
    return tuple(p for p in paths if p not in declared_paths())
