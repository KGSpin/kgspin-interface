# Hub 3 — `SynthesisPlugin`

## What it is

The multi-entity consolidation hub. `SynthesisPlugin` subclasses run during
H-Module entity fusion, before L-Module relationship extraction, on the
union of extraction candidates for a document.

Source:
[`src/kgspin_interface/plugin.py`](../../src/kgspin_interface/plugin.py).

## What it's for

Typical implementations:

- Multi-chunk entity fusion (one entity mentioned across multiple chunks).
- De-duplication across formatting variants ("IBM", "I.B.M.", "International
  Business Machines").
- Co-reference chain resolution for pronouns and named references.

## Method a plugin must implement

```python
@abstractmethod
def synthesize_entities(
    self, candidates: list[Any], context: PluginContext
) -> list[Any]:
    ...
```

- **Input:** the union of extraction candidates for a document (`list[Any]`).
- **Output:** the merged list the engine commits.

## Contract guarantees

- **Trace-to-input required.** Every output entity MUST derive from one or
  more input candidates. Plugins may fuse, split, or drop — they may NOT
  fabricate entities from whole cloth. The engine asserts this via
  lineage-provenance tests and raises `PluginContractViolation` on a
  violation.
- **No ordering guarantee.** Output order is not load-bearing. Downstream
  passes re-sort.
- **Permissive on failure.** A raising plugin is logged at ERROR level and
  the engine falls back to the unmerged candidate list.

## Minimal example

```python
from typing import Any

from kgspin_interface import PluginContext
from kgspin_interface.plugin import SynthesisPlugin


class DedupeByNameSynthesizer(SynthesisPlugin):
    name = "dedupe-by-name"
    version = "0.1.0"

    def synthesize_entities(
        self, candidates: list[Any], context: PluginContext
    ) -> list[Any]:
        # Interface-conformance example: keep the first candidate per name.
        # Real plugins consult master data and resolve co-reference chains.
        seen: dict[str, Any] = {}
        for c in candidates:
            key = getattr(c, "name", "")
            if key and key not in seen:
                seen[key] = c
        return list(seen.values())
```
