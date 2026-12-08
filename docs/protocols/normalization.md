# Hub 2 — `NormalizationPlugin`

## What it is

The per-entity canonicalization hub. `NormalizationPlugin` subclasses run
post-H-Module, pre-DocumentContext on every extracted entity.

Source:
[`src/kgspin_interface/plugin.py`](../../src/kgspin_interface/plugin.py).

## What it's for

Typical implementations:

- Ticker-to-CIK mapping for securities.
- Drug-name canonicalization against a master-data source.
- Person-name deduplication across formatting variants.

## Method a plugin must implement

```python
@abstractmethod
def normalize_entity(
    self, entity: Any, context: PluginContext
) -> Any | None:
    ...
```

- **Input:** a single extracted entity (`Any` — the engine's entity type)
  and the `PluginContext`.
- **Output:** the possibly-modified entity, **or `None`**.

## Contract guarantees

- **`None` drops the entity.** The engine's post-dispatch filter removes
  `None` results before the final result payload. Use `None` for explicit
  "this was not actually an entity of my domain" rejection.
- **Raising is not the same as dropping.** An exception is logged at ERROR
  level and the engine keeps the entity unmodified (permissive on failure).
  Return `None` when you want to remove; raise only on genuine error.
- **Per-entity.** The method is called once per entity. State shared across
  calls must be side-effect-free (plugin instances may be reused).

## Minimal example

```python
from typing import Any

from kgspin_interface import PluginContext
from kgspin_interface.plugin import NormalizationPlugin


class UppercaseNormalizer(NormalizationPlugin):
    name = "uppercase-normalizer"
    version = "0.1.0"

    def normalize_entity(
        self, entity: Any, context: PluginContext
    ) -> Any | None:
        # Interface-conformance example: uppercase a name-like field.
        # Real plugins look up master data and may return None to drop.
        if getattr(entity, "name", None):
            entity = entity.model_copy(update={"name": entity.name.upper()})
        return entity
```
