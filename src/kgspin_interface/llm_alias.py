"""LLMAliasResolver — admin-registry client for `llm_alias` records.

Resolves `llm_alias` resource ids to concrete `(provider, model, opts)`
records via the registry service's HTTP API.

- Per-process, in-memory cache keyed by alias id.
- One HTTP hit per alias id per process lifetime unless `refresh()` clears the cache.
- Admin-unreachable raises `AliasRegistryUnreachableError` (clear error,
  no silent fallback — the no-null contract).
- Not-found raises `AliasNotFoundError` naming the alias.
- Uses stdlib `urllib.request` so kgspin-interface keeps its
  zero-runtime-deps-beyond-pydantic posture.

Secrets boundary: alias records hold
`provider`, `model`, `max_tokens`, `temperature_default`, `base_url`,
`provider_options` — never API keys. Keys stay env-only, resolved at
backend construction.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from kgspin_interface.exceptions import KGSpinInterfaceError


class LLMAliasRecord(BaseModel):
    """One `llm_alias` resource as returned by admin.

    Fields mirror the registry's alias record; `provider_options` is an opaque dict so
    admin can version new provider-specific settings without breaking
    older consumers — unknown keys pass through and backends that don't
    recognise a key simply ignore it.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    provider: str
    model: str
    max_tokens: int | None = None
    temperature_default: float | None = None
    base_url: str | None = None
    provider_options: dict[str, Any] = Field(default_factory=dict)


class AliasNotFoundError(KGSpinInterfaceError):
    """Raised when admin has no record for the requested alias id.

    Message names the alias so operators can paste-correct the typo /
    add the record without grepping logs.
    """

    def __init__(self, alias_id: str, admin_url: str) -> None:
        self.alias_id = alias_id
        self.admin_url = admin_url
        super().__init__(
            f"LLM alias {alias_id!r} not found in admin at {admin_url!r}. "
            f"Register alias id {alias_id} with the registry service or "
            f"update your config to reference an existing alias id."
        )

    def __reduce__(self) -> tuple:
        """Pickle-safe reconstruction.

        ``BaseException``'s default ``__reduce__`` replays ``self.args``
        (the single formatted message) positionally through ``__init__``,
        which requires two positional arguments — so a worker-side raise
        under ``ProcessPoolExecutor`` (alias resolution runs inside
        extraction workers per ``InstallationConfig.extraction_max_workers``)
        dies with ``BrokenProcessPool`` instead of surfacing the real
        error. Same defect class ``ProtocolMismatchError.__reduce__``
        fixes; the package-wide pickle property test
        (``tests/test_exception_pickle_property.py``) enforces the
        pattern for every exception in the package.
        """
        return (self.__class__, (self.alias_id, self.admin_url))


class AliasRegistryUnreachableError(KGSpinInterfaceError):
    """Raised when the admin HTTP endpoint is unreachable or returns 5xx.

    Distinct from `AliasNotFoundError` so operators can tell a
    connectivity/availability problem apart from a data problem.
    """

    def __init__(self, admin_url: str, cause: str) -> None:
        self.admin_url = admin_url
        self.cause = cause
        super().__init__(
            f"LLM alias registry at {admin_url!r} is unreachable: {cause}. "
            f"Check that the registry service is running and that "
            f"`admin_url` in your config points at it. The no-null "
            f"contract forbids silent fallback."
        )

    def __reduce__(self) -> tuple:
        """Pickle-safe reconstruction.

        See ``AliasNotFoundError.__reduce__`` — same multi-arg
        ``__init__`` defect, same fix.
        """
        return (self.__class__, (self.admin_url, self.cause))


HttpGetCallable = Callable[[str], bytes]
"""Injectable HTTP GET callable for testing. Takes a URL, returns body bytes.
Must raise ``AliasNotFoundError`` for 404 and ``AliasRegistryUnreachableError``
for anything else non-2xx."""


def _default_http_get(admin_url: str) -> HttpGetCallable:
    """Build the default stdlib-based GET callable for a given admin URL.

    Closing over `admin_url` keeps the error messages specific and lets
    tests replace the callable wholesale via
    `LLMAliasResolver(admin_url=..., http_get=my_fake)`.
    """

    def _get(url: str) -> bytes:
        try:
            with urllib.request.urlopen(url, timeout=10) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                # Propagate a sentinel that `resolve()` translates into
                # the right domain error. Carrying the alias through
                # `_get` would couple the HTTP adapter to alias logic.
                raise _NotFoundSentinel() from e
            raise AliasRegistryUnreachableError(
                admin_url, f"HTTP {e.code} {e.reason}"
            ) from e
        except urllib.error.URLError as e:
            raise AliasRegistryUnreachableError(admin_url, str(e.reason)) from e
        except (TimeoutError, ConnectionError) as e:
            raise AliasRegistryUnreachableError(admin_url, str(e)) from e

    return _get


class _NotFoundSentinel(Exception):
    """Private marker so `_default_http_get` can signal "404 here" to
    the resolver without knowing which alias was being resolved."""


class LLMAliasResolver:
    """Admin-registry client for LLM alias records.

    Usage::

        resolver = LLMAliasResolver(admin_url=settings.admin_url)
        record = resolver.resolve("gemini_lite")
        backend = factory.get(
            provider=record.provider,
            model=record.model,
            max_tokens=record.max_tokens,
            temperature=record.temperature_default,
            base_url=record.base_url,
            provider_options=record.provider_options,
        )

    Every kwarg above is declared on the ``BackendFactory.get``
    Protocol — note
    ``provider_options`` is passed as an explicit dict, NOT splatted:
    the Protocol has no ``**kwargs`` escape hatch, so splatting would
    raise ``TypeError`` on any conforming implementation. The test
    suite executes this example verbatim against a strictly-conforming
    factory (``tests/test_backend_factory_contract.py``).

    The cache is per-process, per-startup. Callers that want to pick up
    registry-side edits without restarting (e.g. a long-running workflow
    daemon) can call `resolver.refresh()` on SIGHUP or similar.
    """

    # Admin's HTTP endpoint for reading a single resource by id
    # (the registry service owns the implementation).
    # Kept as a class-level constant so overriding per instance (for a
    # non-standard admin layout) is a subclass, not a config knob.
    RESOURCE_PATH_TEMPLATE = "/resources/llm_alias/{alias_id}"

    def __init__(
        self,
        admin_url: str,
        *,
        http_get: HttpGetCallable | None = None,
    ) -> None:
        """Args:
            admin_url: Base URL of the admin service (no trailing slash).
            http_get: Optional HTTP GET callable for tests / custom
                transports. Default uses stdlib ``urllib.request``.
        """
        self._admin_url = admin_url.rstrip("/")
        self._http_get = http_get or _default_http_get(self._admin_url)
        self._cache: dict[str, LLMAliasRecord] = {}

    @property
    def admin_url(self) -> str:
        return self._admin_url

    def resolve(self, alias_id: str) -> LLMAliasRecord:
        """Return the alias record for `alias_id`, hitting admin once per process.

        Subsequent calls with the same id return the cached record. Call
        `refresh()` to clear the cache.
        """
        if alias_id in self._cache:
            return self._cache[alias_id]

        path = self.RESOURCE_PATH_TEMPLATE.format(
            alias_id=urllib.parse.quote(alias_id, safe=""),
        )
        url = f"{self._admin_url}{path}"

        try:
            body = self._http_get(url)
        except _NotFoundSentinel as e:
            raise AliasNotFoundError(alias_id, self._admin_url) from e

        try:
            data = json.loads(body)
        except json.JSONDecodeError as e:
            raise AliasRegistryUnreachableError(
                self._admin_url,
                f"malformed JSON for alias {alias_id!r}: {e}",
            ) from e

        record = LLMAliasRecord.model_validate(data)
        self._cache[alias_id] = record
        return record

    def refresh(self) -> None:
        """Drop the in-memory cache. Next `resolve()` call hits admin.

        Callers can wire this to SIGHUP or to a CLI `--refresh-aliases`
        flag; the contract does not prescribe the trigger.
        """
        self._cache.clear()


__all__ = [
    "AliasNotFoundError",
    "AliasRegistryUnreachableError",
    "HttpGetCallable",
    "LLMAliasRecord",
    "LLMAliasResolver",
]
