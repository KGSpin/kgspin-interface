"""BackendFactory + ModelBackend Protocol.

Typed keyword-only signatures — no more
``**opts: Any`` / ``**kwargs: Any`` escape hatches. Unknown keyword
arguments raise ``TypeError`` at call time instead of being silently
ignored. Vendor-specific options still ride on the concrete-class
method (subclass may extend with more keyword-only params); the
Protocol declares the minimum every backend must accept.

The Protocol that every consumer in the
KGSpin fleet imports to resolve an LLM backend instance. Concrete
implementation lives in ``kgspin_core.agents.backend_factory`` —
applications and other consumers reference this Protocol so they do
not pull in the full core engine just to get an ``LLMAliasResolver``
or a ``BackendFactory`` typed argument.

Precedence:

1. ``alias`` — via admin-registry resolution (preferred).
2. ``provider`` + ``model`` — direct vendor/model pair (escape hatch).
3. ``provider`` alone — legacy path, uses config default model with
   DeprecationWarning.
4. ambiguous (``alias`` AND ``provider``/``model``) — ``ValueError``.
5. neither — ``ValueError`` (no null contract).

The ``ModelBackend`` Protocol captures the minimal shape consumers
need: a synchronous ``complete()`` and an asynchronous
``complete_async()`` that both accept a per-call ``model`` override
(a single backend instance can serve multiple models per call), plus a
``complete_with_document`` path for vendors that support document-upload
semantics (Gemini Files API, etc.). Backends that do not support uploads raise
``NotImplementedError``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass
class BackendResult:
    """Result from a backend completion call.

    Mirrors ``kgspin_core.agents.backends._base.BackendResult`` — kept here
    so the Protocol in interface can be typed without pulling core in.
    Consumers duck-type: as long as the result carries ``text``,
    ``tokens_used``, ``model``, and ``finish_reason``, the Protocol is
    satisfied.
    """

    text: str
    tokens_used: int
    model: str
    finish_reason: str = ""


class ModelBackend(Protocol):
    """Minimal Protocol every vendor backend must satisfy.

    Kept slim so the interface repo stays dep-free — full docstrings,
    caching kwargs, and vendor-specific extensions live in core's
    concrete classes. Consumers that only need the factory contract
    import this Protocol; tests stub it with a
    ``MagicMock(spec=ModelBackend)``.

    All methods use keyword-only parameters (``*, prompt, ...``) and
    no ``**kwargs: Any`` escape hatch — an unknown kwarg (typo,
    vendor-specific option not declared on this Protocol) raises
    ``TypeError`` at call time. Concrete backends MAY extend with
    additional keyword-only params; callers that hold the concrete
    class reference get those extensions, callers that hold the
    Protocol reference get only what this Protocol declares.
    """

    def complete(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        cache_key: str | None = None,
        cached_prefix: str | None = None,
        model: str | None = None,
    ) -> BackendResult: ...

    async def complete_async(
        self,
        prompt: str,
        *,
        system_prompt: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        cache_key: str | None = None,
        cached_prefix: str | None = None,
        model: str | None = None,
    ) -> BackendResult: ...

    def complete_with_document(
        self,
        prompt: str,
        *,
        document_bytes: bytes,
        document_mime_type: str,
        document_name: str | None = None,
        system_prompt: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
        model: str | None = None,
    ) -> BackendResult:
        """Single-call generation with an uploaded document.

        Vendors that support document upload (Gemini Files API,
        Anthropic's file attachments) implement this; vendors that
        don't raise ``NotImplementedError``. Callers that need
        whole-document single-shot extraction (e.g. the demo's
        ``AgenticFlashExtractor``) call this path explicitly and
        handle the ``NotImplementedError`` by falling back to inline
        ``complete()`` calls if appropriate.
        """
        ...


class BackendFactory(Protocol):
    """Factory Protocol consumed by every LLM call site in the fleet.

    Implementations (currently
    ``kgspin_core.agents.backend_factory.DefaultBackendFactory``)
    encapsulate alias resolution + vendor dispatch. Consumers receive
    a ``BackendFactory`` via DI so they never hardcode
    ``create_backend`` or import core's vendor registry directly.

    The method is ``@staticmethod`` so both classes and class-like
    singletons satisfy the Protocol (Python's structural typing).

    The Protocol declares
    the full alias-record route. The previous 3-param signature left
    ``LLMAliasRecord``'s ``max_tokens`` / ``temperature_default`` /
    ``base_url`` / ``provider_options`` with NO sanctioned path into a
    backend, while the canonical usage example in
    ``kgspin_interface.llm_alias.LLMAliasResolver`` passed them anyway —
    a strictly-conforming implementation raised ``TypeError`` on the
    documented call. The Protocol was under-declared; the docstring was
    right.

    **Routing obligation:** every accepted
    parameter MUST be mapped onto the constructed backend — an
    implementation may not accept-and-drop any of them (a swallowed
    kwarg is a silent failure). Specifically:

    - ``max_tokens`` → the backend's default per-call output budget
      (overridable per ``complete(..., max_tokens=...)`` call).
    - ``temperature`` → the backend's default sampling temperature
      (per-call override likewise). Alias call sites pass
      ``record.temperature_default`` here.
    - ``base_url`` → the vendor endpoint override (self-hosted /
      proxy deployments).
    - ``provider_options`` → forwarded to the vendor SDK/client
      constructor. This is an explicit, typed dict parameter — NOT a
      ``**kwargs`` escape hatch; per the ``LLMAliasRecord`` contract,
      keys a given backend does not recognise are ignored *by the
      vendor adapter* (admin can version new provider settings without
      breaking older consumers), but the dict itself must reach the
      adapter.

    ``None`` (or ``{}``) means "not specified" — the implementation
    falls through to vendor/config defaults; nothing is silently
    dropped because there is nothing to route.
    """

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
    ) -> ModelBackend: ...


__all__ = [
    "BackendFactory",
    "BackendResult",
    "ModelBackend",
]
