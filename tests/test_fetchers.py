"""fetchers.py: DocumentFetcher ABC + FetchResult."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import ValidationError

from kgspin_interface.exceptions import KGSpinInterfaceError
from kgspin_interface.fetchers import (
    DocumentFetcher,
    FetcherError,
    FetcherNotFoundError,
    FetchResult,
)
from kgspin_interface.resources import FilePointer
from kgspin_interface.version import DOCUMENT_FETCHER_CONTRACT_VERSION


def test_document_fetcher_contract_version_constant_is_one() -> None:
    assert DOCUMENT_FETCHER_CONTRACT_VERSION == "1.0"


def test_fetch_result_is_frozen_and_extra_forbid() -> None:
    r = FetchResult(pointer=FilePointer(value="/tmp/x"), metadata={})
    with pytest.raises(ValidationError):
        r.hash = "deadbeef"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        FetchResult(  # type: ignore[call-arg]
            pointer=FilePointer(value="/tmp/x"),
            metadata={},
            smuggled="nope",
        )


def test_document_fetcher_cannot_instantiate_without_fetch_impl() -> None:
    class Incomplete(DocumentFetcher):
        name = "incomplete"
        version = "0.0.1"
        contract_version = DOCUMENT_FETCHER_CONTRACT_VERSION

    with pytest.raises(TypeError):
        Incomplete()  # type: ignore[abstract]


def test_concrete_document_fetcher_instantiates_with_class_attrs() -> None:
    class FakeEdgar(DocumentFetcher):
        name = "fake_edgar"
        version = "1.0.0"
        contract_version = DOCUMENT_FETCHER_CONTRACT_VERSION

        def fetch(
            self,
            domain: str,
            source: str,
            identifier: dict[str, str],
            **kwargs: Any,
        ) -> FetchResult:
            return FetchResult(
                pointer=FilePointer(
                    value=f"/tmp/{domain}/{source}/{identifier.get('ticker','X')}.html"
                ),
                metadata={"domain": domain, "source": source},
            )

    f = FakeEdgar()
    assert f.name == "fake_edgar"
    assert f.contract_version == DOCUMENT_FETCHER_CONTRACT_VERSION
    result = f.fetch("financial", "sec", {"ticker": "ACME"})
    assert result.pointer.value == "/tmp/financial/sec/ACME.html"


def test_fetcher_error_is_kgspin_interface_error_subclass() -> None:
    """The exception-hierarchy rule, extended to the DocumentFetcher
    family. FetcherError catchable via KGSpinInterfaceError."""
    assert issubclass(FetcherError, KGSpinInterfaceError)
    assert issubclass(FetcherNotFoundError, FetcherError)


def test_fetcher_error_catchable_via_root() -> None:
    with pytest.raises(KGSpinInterfaceError):
        raise FetcherError("upstream 500")


def test_fetcher_not_found_error_catchable_via_fetcher_error() -> None:
    with pytest.raises(FetcherError):
        raise FetcherNotFoundError("CIK not found")


def test_fetcher_abc_raises_on_direct_instantiation() -> None:
    with pytest.raises(TypeError):
        DocumentFetcher()  # type: ignore[abstract]
