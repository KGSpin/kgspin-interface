# Hub 1 — `DocumentPlugin`

## What it is

The byte-level document-preprocessing hub. `DocumentPlugin` subclasses
transform raw document bytes into plain text *before* any engine-owned text
transformation (docling, BeautifulSoup, HTML-entity decoding) runs.

Source:
[`src/kgspin_interface/plugin.py`](../../src/kgspin_interface/plugin.py).

## What it's for

Typical implementations:

- iXBRL tag stripping for SEC filings.
- PDF text extraction.
- Markdown → plain-text conversion.
- HTML-entity decoding for legacy feeds.

Plugins route on `context.document_metadata.mime_type` and
`context.document_metadata.extras` when they handle multiple input formats.

## Method a plugin must implement

```python
@abstractmethod
def preprocess_document(
    self, raw_content: bytes, context: PluginContext
) -> str:
    ...
```

- **Input:** raw document bytes, plus a `PluginContext` carrying document
  metadata (`mime_type`, `source_url`, `fetch_timestamp`, `etag`, free-form
  `extras`).
- **Output:** a `str` — the cleaned text. Downstream extraction consumes
  this verbatim.

## Contract guarantees

- **Pre-core transformation.** Runs before engine text transforms; plugins
  get original raw bytes.
- **Multi-plugin chain.** When a bundle lists several `DocumentPlugin`
  invocations, each plugin receives the previous plugin's output re-encoded
  as bytes. The last plugin's return value is the cleaned string consumed by
  the extractor.
- **Permissive on failure.** A raising plugin is logged at ERROR level; the
  engine falls back to the previous chain step's output (or the raw bytes if
  the failing plugin was first).

## Minimal example

```python
from kgspin_interface import PluginContext
from kgspin_interface.plugin import DocumentPlugin


class PassthroughDocPlugin(DocumentPlugin):
    name = "passthrough-doc"
    version = "0.1.0"

    def preprocess_document(
        self, raw_content: bytes, context: PluginContext
    ) -> str:
        # Interface-conformance example: decode UTF-8 and return.
        # Real plugins dispatch on context.document_metadata.mime_type.
        return raw_content.decode("utf-8", errors="replace")
```

`schema_version` is inherited from `BasePlugin` and must stay equal to
`SCHEMA_V2`.
