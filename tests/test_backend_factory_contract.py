"""BackendFactory Protocol vs
documented usage.

A review found the canonical alias-consumption example in
``LLMAliasResolver``'s docstring passed kwargs (``max_tokens``,
``**provider_options``) the 3-param ``BackendFactory.get`` Protocol did
not declare — so a strictly-conforming implementation (no ``**kwargs``
escape hatch, per the module's own convention) raised ``TypeError``
on the documented call. The Protocol was extended with the full
alias-record route; the docstring example was fixed to pass
``provider_options`` as an explicit dict.

This suite pins the reconciliation from three directions:

1. **The documented example executes VERBATIM** — extracted from the
   live docstring, not copy-pasted, so the doc and the test cannot
   drift apart again.
2. **No swallowed kwargs**: the fake
   factory here routes every accepted parameter onto the backend and
   the test asserts each one arrived. The Protocol declares no
   ``**kwargs`` — asserted structurally.
3. **Every alias-record routing field has a sanctioned path** — the
   record's ``max_tokens`` / ``temperature_default`` / ``base_url`` /
   ``provider_options`` each map to a declared ``get()`` parameter.
"""

from __future__ import annotations

import inspect
import re
import textwrap
from typing import Any

from kgspin_interface.backend_factory import BackendFactory, BackendResult
from kgspin_interface.llm_alias import LLMAliasRecord, LLMAliasResolver


class _RecordedBackend:
    """Minimal ModelBackend stand-in that remembers its construction
    parameters so the test can assert every factory kwarg was routed."""

    def __init__(self, **routed: Any) -> None:
        self.routed = routed

    def complete(self, prompt, *, system_prompt=None, max_tokens=None,
                 temperature=None, cache_key=None, cached_prefix=None,
                 model=None):
        return BackendResult(text="", tokens_used=0, model=model or "")

    async def complete_async(self, prompt, *, system_prompt=None,
                             max_tokens=None, temperature=None,
                             cache_key=None, cached_prefix=None, model=None):
        return BackendResult(text="", tokens_used=0, model=model or "")

    def complete_with_document(self, prompt, *, document_bytes,
                               document_mime_type, document_name=None,
                               system_prompt=None, max_tokens=None,
                               temperature=None, model=None):
        raise NotImplementedError


class _StrictConformingFactory:
    """Implements ``BackendFactory.get`` with EXACTLY the Protocol
    signature — keyword-only, no ``**kwargs`` escape hatch — and routes
    every accepted parameter onto the backend (no swallowed kwargs)."""

    last_backend: _RecordedBackend | None = None

    @staticmethod
    def get(
        *,
        alias: str | None = None,
        provider: str | None = None,
        model: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        base_url: str | None = None,
        provider_options: dict[str, Any] | None = None,
    ):
        backend = _RecordedBackend(
            alias=alias,
            provider=provider,
            model=model,
            max_tokens=max_tokens,
            temperature=temperature,
            base_url=base_url,
            provider_options=provider_options,
        )
        _StrictConformingFactory.last_backend = backend
        return backend


_SAMPLE_RECORD = LLMAliasRecord(
    id="gemini_lite",
    provider="google",
    model="gemini-2.5-flash-lite",
    max_tokens=8192,
    temperature_default=0.2,
    base_url="https://llm-proxy.internal:8443",
    provider_options={"safety_settings": "BLOCK_NONE", "top_p": 0.9},
)


def _extract_documented_example() -> str:
    """Pull the ``backend = factory.get(...)`` block out of the LIVE
    ``LLMAliasResolver`` class docstring, so this test executes what the
    docs actually say — not a copy that can drift."""
    doc = inspect.getdoc(LLMAliasResolver)
    assert doc is not None
    match = re.search(
        r"^(?P<example>[ \t]*backend = factory\.get\(\n(?:.+\n)*?[ \t]*\))",
        doc,
        re.MULTILINE,
    )
    assert match is not None, (
        "Could not locate the `backend = factory.get(...)` example in "
        "LLMAliasResolver's docstring — if the example moved or was "
        "reformatted, update the extraction regex here."
    )
    return textwrap.dedent(match.group("example"))


def test_documented_example_executes_verbatim_against_conforming_factory() -> None:
    """THE M-3 acceptance signal: the docstring example, extracted
    verbatim, runs without TypeError against a factory that conforms to
    the Protocol exactly (no **kwargs)."""
    example = _extract_documented_example()
    namespace: dict[str, Any] = {
        "factory": _StrictConformingFactory,
        "record": _SAMPLE_RECORD,
    }
    exec(compile(example, "<LLMAliasResolver docstring>", "exec"), namespace)
    backend = namespace["backend"]
    assert isinstance(backend, _RecordedBackend)


def test_no_swallowed_kwargs_every_param_routed() -> None:
    """Every parameter the factory accepted
    must arrive on the backend — none accepted-but-dropped."""
    example = _extract_documented_example()
    namespace: dict[str, Any] = {
        "factory": _StrictConformingFactory,
        "record": _SAMPLE_RECORD,
    }
    exec(compile(example, "<LLMAliasResolver docstring>", "exec"), namespace)
    routed = namespace["backend"].routed
    assert routed["provider"] == "google"
    assert routed["model"] == "gemini-2.5-flash-lite"
    assert routed["max_tokens"] == 8192
    assert routed["temperature"] == 0.2
    assert routed["base_url"] == "https://llm-proxy.internal:8443"
    assert routed["provider_options"] == {
        "safety_settings": "BLOCK_NONE",
        "top_p": 0.9,
    }


def test_protocol_signature_has_no_kwargs_escape_hatch() -> None:
    """The no-escape-hatch convention holds: ``BackendFactory.get`` declares no
    ``**kwargs`` — every parameter is named, typed, keyword-only."""
    sig = inspect.signature(BackendFactory.get)
    kinds = {p.kind for p in sig.parameters.values()}
    assert inspect.Parameter.VAR_KEYWORD not in kinds
    assert inspect.Parameter.VAR_POSITIONAL not in kinds
    non_self = [p for p in sig.parameters.values() if p.name != "self"]
    assert all(p.kind is inspect.Parameter.KEYWORD_ONLY for p in non_self)


def test_protocol_declares_every_alias_record_routing_field() -> None:
    """Each LLMAliasRecord field that must reach a backend has a
    declared parameter on the Protocol — no field is left without a
    sanctioned route (the M-3 root cause)."""
    sig = inspect.signature(BackendFactory.get)
    declared = set(sig.parameters)
    # record field → Protocol parameter that carries it
    routes = {
        "provider": "provider",
        "model": "model",
        "max_tokens": "max_tokens",
        "temperature_default": "temperature",
        "base_url": "base_url",
        "provider_options": "provider_options",
    }
    for record_field, protocol_param in routes.items():
        assert record_field in LLMAliasRecord.model_fields
        assert protocol_param in declared, (
            f"LLMAliasRecord.{record_field} has no sanctioned route: "
            f"BackendFactory.get declares no {protocol_param!r} parameter."
        )
