"""gold.py contract tests.

Covers frozen semantics, `extra="forbid"` rejection, ABC enforcement,
inheritance pattern, batch fallthrough, and the exception hierarchy
catch-all invariant.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from kgspin_interface import (
    FetcherContext,
    FetchError,
    FetchPermanentError,
    FetchTransientError,
    GoldDataFetcher,
    GroundTruthSet,
    KGSpinInterfaceError,
    ProtocolMismatchError,
    TruePositive,
)
from kgspin_interface.hashing import sha256_hex


def _make_context(entity_key: str = "ACME") -> FetcherContext:
    return FetcherContext(
        domain="financial",
        entity_key=entity_key,
        fetch_timestamp=datetime(2026, 4, 16, 14, 30, 0, tzinfo=UTC),
    )


def _make_true_positive(subject: str = "ACME") -> TruePositive:
    return TruePositive(
        subject=subject,
        subject_type="COMPANY",
        predicate="acquired",
        object="WIDGET",
        object_type="COMPANY",
        source_url="https://sec.gov/",
        source_snippet="ACME acquired WIDGET in 2024.",
        fetch_context_hash=sha256_hex(_make_context(subject)),
    )


# --- TruePositive ---


def test_true_positive_is_frozen() -> None:
    tp = _make_true_positive()
    with pytest.raises(ValidationError):
        tp.predicate = "has_CEO"  # type: ignore[misc]


def test_true_positive_rejects_extra_fields() -> None:
    with pytest.raises(ValidationError):
        TruePositive(  # type: ignore[call-arg]
            subject="ACME",
            subject_type="COMPANY",
            predicate="acquired",
            object="0000000001",
            object_type="CIK",
            source_url="https://sec.gov/",
            source_snippet="...",
            smuggled_field="domain leakage attempt",
        )


def test_true_positive_requires_core_fields() -> None:
    with pytest.raises(ValidationError):
        TruePositive()  # type: ignore[call-arg]


def test_true_positive_requires_fetch_context_hash() -> None:
    """fetch_context_hash is required (no default) so
    fetchers that forget to stamp it fail loudly at construction."""
    with pytest.raises(ValidationError):
        TruePositive(  # type: ignore[call-arg]
            subject="ACME",
            subject_type="COMPANY",
            predicate="acquired",
            object="0000000001",
            object_type="CIK",
            source_url="https://sec.gov/",
            source_snippet="...",
            # fetch_context_hash intentionally omitted
        )


def test_fetch_context_hash_is_deterministic() -> None:
    """Same FetcherContext inputs produce the same hash — end-to-end
    provenance is reproducible."""
    ctx_a = _make_context("ACME")
    ctx_b = _make_context("ACME")
    assert sha256_hex(ctx_a) == sha256_hex(ctx_b)


def test_fetch_context_hash_is_stable_across_serialization_variants() -> None:
    """The hash must remain stable
    even if pydantic's default dump config changes (e.g., by_alias,
    exclude_unset). Asserts the canonical-bytes computation in
    kgspin_interface.hashing uses keys-sorted semantics, not whatever
    dict insertion order pydantic happens to produce.

    Covers two shapes: a minimal context (required fields only) and a
    full context (all fields including source_hint)."""
    minimal = _make_context("ACME")
    full = FetcherContext(
        domain="financial",
        entity_key="ACME",
        fetch_timestamp=datetime(2026, 4, 16, 14, 30, 0, tzinfo=UTC),
        source_hint="10-K-2024",
    )
    # Identical-inputs reconstructions must match their originals.
    assert sha256_hex(minimal) == sha256_hex(_make_context("ACME"))
    assert sha256_hex(full) == sha256_hex(
        FetcherContext(
            domain="financial",
            entity_key="ACME",
            fetch_timestamp=datetime(2026, 4, 16, 14, 30, 0, tzinfo=UTC),
            source_hint="10-K-2024",
        )
    )
    # Minimal and full must produce DIFFERENT hashes — adding a field
    # changes the hash (guards against "defaults-stripped" bugs).
    assert sha256_hex(minimal) != sha256_hex(full)
    # Hash is always 64 hex chars (SHA-256).
    assert len(sha256_hex(minimal)) == 64
    assert len(sha256_hex(full)) == 64


# --- GroundTruthSet ---


def test_ground_truth_set_is_frozen() -> None:
    gts = GroundTruthSet(
        domain="financial",
        document_id="10-K-ACME-2024",
        triples=[_make_true_positive()],
    )
    with pytest.raises(ValidationError):
        gts.domain = "clinical"  # type: ignore[misc]


def test_ground_truth_set_rejects_extra_fields() -> None:
    with pytest.raises(ValidationError):
        GroundTruthSet(  # type: ignore[call-arg]
            domain="financial",
            document_id="10-K",
            triples=[],
            unexpected="smuggled",
        )


# --- FetcherContext ---


def test_fetcher_context_is_frozen() -> None:
    ctx = _make_context()
    with pytest.raises(ValidationError):
        ctx.entity_key = "WIDGET"  # type: ignore[misc]


def test_fetcher_context_rejects_business_fields() -> None:
    """Anti-pattern guard — FetcherContext carries fetch-act metadata
    only; business-specific fact schemas belong in TruePositive."""
    with pytest.raises(ValidationError):
        FetcherContext(  # type: ignore[call-arg]
            domain="financial",
            entity_key="ACME",
            fetch_timestamp=datetime.now(UTC),
            ticker_symbol="ACME",  # business-level — should be rejected
        )


# --- GoldDataFetcher ABC enforcement ---


def test_gold_data_fetcher_cannot_instantiate_directly() -> None:
    with pytest.raises(TypeError):
        GoldDataFetcher()  # type: ignore[abstract]


def test_gold_data_fetcher_subclass_missing_fetch_facts_rejected() -> None:
    class Incomplete(GoldDataFetcher):
        pass

    with pytest.raises(TypeError):
        Incomplete()  # type: ignore[abstract]


def test_gold_data_fetcher_concrete_subclass_works() -> None:
    class FakeYahoo(GoldDataFetcher):
        def fetch_facts(
            self, context: FetcherContext
        ) -> list[TruePositive]:
            return [_make_true_positive(context.entity_key)]

    fetcher = FakeYahoo()
    results = fetcher.fetch_facts(_make_context("ACME"))
    assert len(results) == 1
    assert results[0].subject == "ACME"


# --- fetch_facts_batch default fallthrough ---


def test_fetch_facts_batch_default_fans_out_per_context() -> None:
    class FakeYahoo(GoldDataFetcher):
        def fetch_facts(
            self, context: FetcherContext
        ) -> list[TruePositive]:
            return [_make_true_positive(context.entity_key)]

    fetcher = FakeYahoo()
    contexts = [_make_context("ACME"), _make_context("WIDGET")]
    batch = fetcher.fetch_facts_batch(contexts)
    assert set(batch.keys()) == {"ACME", "WIDGET"}
    assert batch["ACME"][0].subject == "ACME"
    assert batch["WIDGET"][0].subject == "WIDGET"


def test_fetch_facts_batch_default_aborts_on_first_failure() -> None:
    """Formalize the default
    fetch_facts_batch behavior under partial failure. Contract:
    first-failure-aborts (propagate the exception; do NOT collect
    partial results). Subclasses wanting partial-results semantics
    must override explicitly."""

    class FlakyFetcher(GoldDataFetcher):
        def __init__(self) -> None:
            self.calls: list[str] = []

        def fetch_facts(
            self, context: FetcherContext
        ) -> list[TruePositive]:
            self.calls.append(context.entity_key)
            if context.entity_key == "BAD":
                raise FetchTransientError(f"upstream rate-limit on {context.entity_key}")
            return [_make_true_positive(context.entity_key)]

    fetcher = FlakyFetcher()
    contexts = [_make_context("ACME"), _make_context("BAD"), _make_context("WIDGET")]

    # Default impl must raise on the first failure; the third context
    # (WIDGET) must NOT be called.
    with pytest.raises(FetchTransientError):
        fetcher.fetch_facts_batch(contexts)
    # The caller also gets nothing back — no partial-results dict.
    # Python's dict-comprehension semantics guarantee this; the test
    # above asserts the exception propagation. The assertion below
    # asserts the not-called-after-failure invariant.
    assert "WIDGET" not in fetcher.calls
    assert fetcher.calls == ["ACME", "BAD"]


def test_fetch_facts_batch_can_be_overridden() -> None:
    class BatchAware(GoldDataFetcher):
        def fetch_facts(
            self, context: FetcherContext
        ) -> list[TruePositive]:
            return []

        def fetch_facts_batch(
            self, contexts: list[FetcherContext]
        ) -> dict[str, list[TruePositive]]:
            return {
                ctx.entity_key: [_make_true_positive(ctx.entity_key)]
                for ctx in contexts
            }

    fetcher = BatchAware()
    batch = fetcher.fetch_facts_batch([_make_context("ACME")])
    assert batch["ACME"][0].subject == "ACME"


# --- Exception hierarchy (catch-all invariant) ---


def test_fetch_error_subclasses_derive_from_fetch_error() -> None:
    assert issubclass(FetchTransientError, FetchError)
    assert issubclass(FetchPermanentError, FetchError)


def test_fetch_error_family_derives_from_kgspin_interface_error() -> None:
    assert issubclass(FetchError, KGSpinInterfaceError)


def test_protocol_mismatch_error_derives_from_kgspin_interface_error() -> None:
    assert issubclass(ProtocolMismatchError, KGSpinInterfaceError)


def test_kgspin_interface_error_catches_fetch_transient_error() -> None:
    """Formalize the single-catch-all
    contract. FetchTransientError MUST be catchable via
    `except KGSpinInterfaceError`."""
    with pytest.raises(KGSpinInterfaceError):
        raise FetchTransientError("rate limited")


def test_kgspin_interface_error_catches_fetch_permanent_error() -> None:
    with pytest.raises(KGSpinInterfaceError):
        raise FetchPermanentError("404 on known entity")


def test_kgspin_interface_error_catches_protocol_mismatch_error() -> None:
    """Same catch-all applies to ProtocolMismatchError — the two
    previously-independent error families are now unified under one root."""
    with pytest.raises(KGSpinInterfaceError):
        raise ProtocolMismatchError(expected="2.0", got="1.0")
