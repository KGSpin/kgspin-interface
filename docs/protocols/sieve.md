# Hub 4 — `SievePlugin`

## What it is

The post-extraction precision-filtering hub. `SievePlugin` subclasses vote
on each candidate `(subject, predicate, object)` triple.

Source:
[`src/kgspin_interface/plugin.py`](../../src/kgspin_interface/plugin.py).

## What it's for

Typical implementations:

- Connectivity checks (does the subject connect to the extracted graph?).
- Signal-to-noise pruning.
- Domain-specific anchor validation.

## Method a plugin must implement

```python
@abstractmethod
def filter_triple(
    self,
    subject: Any,
    predicate: str,
    obj: Any,
    context: PluginContext,
) -> bool:
    ...
```

- **Input:** a single candidate triple plus the `PluginContext`.
- **Output:** `True` to keep the triple, `False` to reject.

## Contract guarantees

- **Any-false-drops.** If ANY plugin in the dispatch chain returns `False`
  for a given triple, the triple is dropped. Consensus models
  (majority-vote, weighted-vote) are NOT supported by this hub — a future
  Hub ships if needed.
- **Rejection is not failure.** Returning `False` is the sieve's normal
  operating mode. It is not logged as an error.
- **Permissive on raise.** If a plugin raises, its vote defaults to "keep".
  Other plugins' votes still apply. A crashing plugin cannot silently
  destroy extracted data.

## Minimal example

```python
from typing import Any

from kgspin_interface import PluginContext
from kgspin_interface.plugin import SievePlugin


class KeepAllSieve(SievePlugin):
    name = "keep-all-sieve"
    version = "0.1.0"

    def filter_triple(
        self,
        subject: Any,
        predicate: str,
        obj: Any,
        context: PluginContext,
    ) -> bool:
        # Interface-conformance example: always keep. A real sieve
        # runs a domain-specific anchor or connectivity check.
        return True
```
