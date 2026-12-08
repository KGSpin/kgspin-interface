"""linguistic_schema deprecation hook tests.

The bundle-side ``linguistic_schema`` field is a deprecated mirror of the
canonical pipeline-side ``_ZeroLLMExtractorBase.linguistic_schema``. Bundle constructed
with a non-default value of ``linguistic_schema`` MUST emit a ``DeprecationWarning`` whose
message names the migration target.

The hook is implemented as ``model_validator(mode='after')`` —
warning fires once per Bundle instantiation that carries a non-default
value, NOT on every attribute access (so ``model_dump()`` and round-trip
code paths do NOT produce a warning storm).
"""

from __future__ import annotations

import warnings

from kgspin_interface.bundle import Bundle
from kgspin_interface.version import SCHEMA_V2


def test_constructing_bundle_with_non_default_linguistic_schema_emits_warning() -> None:
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        Bundle(bundle_schema_version=SCHEMA_V2, domain="d", version="v0", linguistic_schema="v7.1")
    deprecations = [
        w for w in caught if issubclass(w.category, DeprecationWarning)
    ]
    assert deprecations, (
        "Expected DeprecationWarning when constructing Bundle with "
        "non-default linguistic_schema; got none."
    )
    message = str(deprecations[-1].message)
    assert "linguistic_schema" in message
    assert "_ZeroLLMExtractorBase.linguistic_schema" in message


def test_warning_message_names_canonical_home() -> None:
    """The deprecation message MUST point at the migration target so
    callers have a concrete next step."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        Bundle(bundle_schema_version=SCHEMA_V2, domain="d", version="v0", linguistic_schema="v8.0")
    [w] = [w for w in caught if issubclass(w.category, DeprecationWarning)]
    message = str(w.message)
    assert "kgspin_interface.pipelines" in message
    assert "removed in a future release" in message


def test_default_construction_does_not_warn() -> None:
    """Constructing Bundle without ``linguistic_schema`` (default empty
    string) MUST NOT emit a DeprecationWarning. Emission is lifted out of
    attribute lookup into post-init validation, so the warning fires only
    when a non-default value is supplied."""
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        Bundle(bundle_schema_version=SCHEMA_V2, domain="d", version="v0")
    deprecations = [
        w for w in caught if issubclass(w.category, DeprecationWarning)
    ]
    assert not deprecations, (
        "Default Bundle construction should not emit a "
        f"DeprecationWarning. Got: {[str(w.message) for w in deprecations]}"
    )


def test_model_dump_does_not_warn() -> None:
    """``model_dump()`` MUST NOT trigger the deprecation warning. The
    warning fires once at construction, not on every attribute lookup."""
    bundle = Bundle(bundle_schema_version=SCHEMA_V2, domain="d", version="v0", linguistic_schema="v7.1")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        bundle.model_dump()
    deprecations = [
        w for w in caught if issubclass(w.category, DeprecationWarning)
    ]
    assert not deprecations, (
        "model_dump should not produce a deprecation warning storm."
    )


def test_attribute_read_does_not_warn() -> None:
    """Reading ``bundle.linguistic_schema`` after construction MUST NOT
    trigger the warning. The warning is lifted out of attribute lookup
    into post-init validation."""
    bundle = Bundle(bundle_schema_version=SCHEMA_V2, domain="d", version="v0", linguistic_schema="v7.1")
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        _ = bundle.linguistic_schema
    deprecations = [
        w for w in caught if issubclass(w.category, DeprecationWarning)
    ]
    assert not deprecations
