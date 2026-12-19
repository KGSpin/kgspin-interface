"""Pickle-safety as a CLASS property (0.19.0).

An earlier fix repaired
``ProtocolMismatchError``'s pickle round-trip; a later review
found ``AliasNotFoundError`` / ``AliasRegistryUnreachableError``
with the exact same multi-arg ``__init__`` defect. The lesson: fixing
exceptions one-at-a-time does not scale. This module makes pickle-safety
a PROPERTY of the package:

1. **Enumerate** — walk every module under ``kgspin_interface`` and
   collect every ``BaseException`` subclass defined in the package.
   A new exception module cannot dodge the sweep.
2. **Construct** — exceptions whose ``__init__`` is inherited from
   ``BaseException`` get a generic message; exceptions with a custom
   multi-arg ``__init__`` MUST have an entry in ``_SAMPLE_CONSTRUCTION``
   below. A new multi-arg exception without an entry FAILS this suite
   with instructions — so it cannot land untested.
3. **Round-trip** — every instance must survive
   ``pickle.loads(pickle.dumps(exc))`` with identical type, message,
   ``args``, and public attribute dict. An exception that replays a
   formatted message positionally through a multi-arg ``__init__``
   (the ``BrokenProcessPool`` failure mode) fails here, at unit-test
   time, instead of inside a ``ProcessPoolExecutor`` worker in
   production.
"""

from __future__ import annotations

import importlib
import inspect
import pickle
import pkgutil

import pytest

import kgspin_interface


def _iter_package_exception_classes() -> list[type[BaseException]]:
    """Every BaseException subclass defined anywhere in the package.

    Walks all submodules (including subpackages like ``text`` and
    ``tools``) so a future exception cannot escape enumeration by
    living in a new module.
    """
    classes: dict[str, type[BaseException]] = {}
    modules = [kgspin_interface]
    for mod_info in pkgutil.walk_packages(
        kgspin_interface.__path__, prefix=kgspin_interface.__name__ + "."
    ):
        modules.append(importlib.import_module(mod_info.name))
    for module in modules:
        for _, obj in inspect.getmembers(module, inspect.isclass):
            if not issubclass(obj, BaseException):
                continue
            if not obj.__module__.startswith(kgspin_interface.__name__):
                continue  # stdlib / third-party bases re-exported by import
            classes[f"{obj.__module__}.{obj.__qualname__}"] = obj
    return [classes[key] for key in sorted(classes)]


# Construction recipes for exceptions with a CUSTOM ``__init__``.
# Key: class name. Value: (args, kwargs) that produce a representative
# instance. When you add an exception with a non-trivial ``__init__``,
# the test below FAILS until you add a recipe here — that is the point.
_SAMPLE_CONSTRUCTION: dict[str, tuple[tuple, dict]] = {
    # 0.42.0: the plugin-load contract gate.
    # `fields` is the whole reason this needs a recipe — a load refusal that
    # crossed a worker boundary carrying only its formatted message would name
    # the dead fields in prose and expose none of them to a caller.
    "UndeclaredContractFieldError": (
        (),
        {
            "plugin": "synthetic-plugin",
            "fields": ("a_field_no_schema_declares",),
            "schema_version": "6.3.3",
            "known": ("entity_anchors",),
        },
    ),
    # Likewise: a value outside a declared closed vocabulary. `expected`
    # carries the vocabulary, which is the actionable half of the message.
    "MalformedArtifactError": (
        (),
        {
            "where": "ontology.<TYPE>.span_completion",
            "value": "off",
            "expected": ("disabled", "enabled"),
        },
    ),
    "ProtocolMismatchError": (
        (),
        {"expected": "3.1", "got": None, "artifact_path": "/tmp/bundle.json"},
    ),
    # 0.43.0: a gold file/fact the gold schema refuses.
    # `where` names the file + fact index; a reader running in a worker pool
    # must get it back, not just the formatted message.
    # 0.44.0: a cache reader in a
    # worker pool must get back WHICH major it refused, not just the message.
    "ExtractionRecordFormatError": (
        (),
        {"declared": 2, "supported": (1,)},
    ),
    # 0.48.0: the source-link
    # port's typed errors. A sidecar reader / replace worker in a pool must
    # get back the key, row and document, not just the message.
    "_SidecarError": ((), {"key": "sha256:" + "ab" * 32, "kind": "decision", "row_id": "L1"}),
    "SidecarMissing": ((), {"key": "sha256:" + "ab" * 32, "kind": "decision", "row_id": "L1"}),
    "SidecarCorrupt": ((), {"key": "sha256:" + "ab" * 32, "kind": "chunk_map", "row_id": "c1"}),
    "ReplaceRetryExhausted": ((), {"doc_id": "doc-1", "attempts": 5}),
    "UnknownFormatVersion": ((), {"found": 2, "known": 1}),
    # 0.51.0: a refusal crosses the worker → queue boundary with its reason.
    "IngestRefused": (("chunk_map_absent", "no map"), {"doc_id": "doc-1"}),
    # 0.60.0: the growth step's named refusal keeps its reason and detail.
    "GrowthRefused": (("candidate_overflow", "129 candidates"), {}),
    # 0.60.0: a document plugin's refusal keeps its context.
    "PreprocessingError": (("cannot strip markup",), {"context": {"stage": "parse"}}),
    # 0.52.0: bindings_for_masters' refusal keeps the bind link ids.
    "BindingUnresolvable": ((("link-1", "link-2"),), {}),
    "GoldSchemaError": (
        (),
        {
            "where": "/tmp/gold.json: facts[3]",
            "value": 3,
            "reason": "known gold schemas are [1, 2]",
        },
    ),
    # WS-D (0.35.0): raised when a bundle
    # names a schema version with no archived artifact. Multi-arg __init__ +
    # __reduce__ — the `available` tuple must survive the worker boundary or
    # the operator gets "9.9 is wrong" without "these are the real ones".
    "UnknownSchemaVersionError": (
        (),
        {
            "declared": "9.9",
            "archive_dir": "/tmp/references/schemas",
            "available": ("3.1", "4"),
            "artifact_path": "/tmp/bundle.json",
        },
    ),
    "AliasNotFoundError": (("gemini_lite", "https://admin.local:8000"), {}),
    "AliasRegistryUnreachableError": (
        ("https://admin.local:8000", "connection refused"),
        {},
    ),
    # The graph_backend resolver errors. Same multi-arg __init__ + __reduce__
    # discipline as the alias errors — resolution may run inside
    # extraction workers under ProcessPoolExecutor.
    "GraphBackendNotFoundError": (
        ("graph_backend:surrealdb:1", "https://admin.local:8000"),
        {},
    ),
    "GraphBackendRegistryUnreachableError": (
        ("https://admin.local:8000", "connection refused"),
        {},
    ),
    "GraphBackendAdapterError": (
        ("my_adapter:MyGraphStore", "ImportError: no module"),
        {},
    ),
    # Localized join-spec validation
    # error. Custom multi-arg __init__ + __reduce__ → `problems` must
    # survive the pickle round-trip (not just the formatted message).
    "JoinSpecValidationError": (
        (
            "Join-spec validation failed at $.structural_join.guards.x (line 9): "
            "Extra inputs are not permitted",
        ),
        {
            "problems": [
                {
                    "jsonpath": "$.structural_join.guards.x",
                    "line": 9,
                    "message": "Extra inputs are not permitted",
                }
            ]
        },
    ),
}


def _has_custom_init(exc_cls: type[BaseException]) -> bool:
    """True when the class (or a package-defined ancestor) overrides
    ``__init__`` — i.e., default args-replay reconstruction is not
    guaranteed to work."""
    return any(
        "__init__" in ancestor.__dict__
        for ancestor in exc_cls.__mro__
        if ancestor.__module__.startswith(kgspin_interface.__name__)
    )


def _construct(exc_cls: type[BaseException]) -> BaseException:
    recipe = _SAMPLE_CONSTRUCTION.get(exc_cls.__name__)
    if recipe is not None:
        args, kwargs = recipe
        return exc_cls(*args, **kwargs)
    if _has_custom_init(exc_cls):
        pytest.fail(
            f"{exc_cls.__module__}.{exc_cls.__qualname__} has a custom "
            f"__init__ but no construction recipe in _SAMPLE_CONSTRUCTION "
            f"(tests/test_exception_pickle_property.py). Add a recipe so "
            f"its pickle round-trip is enforced — multi-arg exceptions "
            f"without a __reduce__ die with BrokenProcessPool when raised "
            f"inside a ProcessPoolExecutor worker."
        )
    return exc_cls("synthetic test message for pickle round-trip")


_ALL_EXCEPTION_CLASSES = _iter_package_exception_classes()


def test_enumeration_finds_the_known_family() -> None:
    """Sanity tripwire: the sweep must see the exception family we know
    about today. If this shrinks, the walker broke — not the package."""
    names = {cls.__name__ for cls in _ALL_EXCEPTION_CLASSES}
    assert {
        "KGSpinInterfaceError",
        "ProtocolMismatchError",
        "AliasNotFoundError",
        "AliasRegistryUnreachableError",
        "GraphBackendNotFoundError",
        "GraphBackendRegistryUnreachableError",
        "GraphBackendAdapterError",
        "FetchError",
        "FetchTransientError",
        "FetchPermanentError",
        "FetcherError",
        "FetcherNotFoundError",
        "InstallationConfigError",
        "PipelineConfigError",
        "ResourceMetadataValidationError",
    } <= names


@pytest.mark.parametrize(
    "exc_cls",
    _ALL_EXCEPTION_CLASSES,
    ids=[f"{cls.__module__}.{cls.__qualname__}" for cls in _ALL_EXCEPTION_CLASSES],
)
def test_every_package_exception_pickle_round_trips(
    exc_cls: type[BaseException],
) -> None:
    """THE property: every exception in the package survives a pickle
    round-trip — type, message, args, and public attributes intact.

    This is exactly what happens at the ``ProcessPoolExecutor``
    boundary: a worker-side raise is pickled back to the parent. An
    exception that fails here masks its real error detail in
    production (``BrokenProcessPool``)."""
    original = _construct(exc_cls)

    restored = pickle.loads(pickle.dumps(original))

    assert type(restored) is type(original)
    assert str(restored) == str(original)
    assert restored.args == original.args
    public_attrs = {
        k: v for k, v in vars(original).items() if not k.startswith("__")
    }
    restored_attrs = {
        k: v for k, v in vars(restored).items() if not k.startswith("__")
    }
    assert restored_attrs == public_attrs


def test_alias_errors_round_trip_with_structured_fields() -> None:
    """B-1 regression pin: the two alias errors reconstruct their
    structured fields (not just the formatted message)."""
    from kgspin_interface.llm_alias import (
        AliasNotFoundError,
        AliasRegistryUnreachableError,
    )

    not_found = pickle.loads(
        pickle.dumps(AliasNotFoundError("gemini_lite", "https://a.local"))
    )
    assert not_found.alias_id == "gemini_lite"
    assert not_found.admin_url == "https://a.local"

    unreachable = pickle.loads(
        pickle.dumps(AliasRegistryUnreachableError("https://a.local", "HTTP 503"))
    )
    assert unreachable.admin_url == "https://a.local"
    assert unreachable.cause == "HTTP 503"
