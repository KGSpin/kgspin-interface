# Installing kgspin-interface for local development

`kgspin-interface` is the KGSpin contract layer: pydantic types and Protocols, runtime dependency
`pydantic>=2.0` only. No other KGSpin repo is needed to import it.

- **Using it once installed:** [usage.md](usage.md).

## Prerequisites

- Python `>=3.11` (`requires-python` in `pyproject.toml`).
- `uv` is recommended (`uv.lock` is committed); `pip` works too.

No environment variables, no services, no secrets: the package reads no configuration at import time.

## Install

To use the package, install the release from PyPI:

```bash
pip install kgspin-interface          # or: uv add kgspin-interface
```

To develop it, install from a clone:

```bash
git clone https://github.com/kgspin/kgspin-interface.git && cd kgspin-interface
uv sync                          # runtime + the dev group
uv sync --all-extras --locked    # every optional extra, without rewriting the lock
```

Without `uv`:

```bash
python3 -m venv .venv && . .venv/bin/activate && pip install -e '.[dev]'
```

| Extra | Pulls | Needed for |
|---|---|---|
| `dev` | pytest, ruff, mypy, beautifulsoup4, pyyaml | the test suite |
| `text` | beautifulsoup4 | `text.normalize.canonical_plaintext_from_html` (imported lazily) |
| `gold-jsonschema` | jsonschema | validating a gold file against `docs/contracts/gold-schema-v2.json` with a JSON Schema engine; `read_gold` does not need it |

## Run the tests

```bash
uv run pytest
```

On a clone with no other KGSpin checkout beside it, the suite gives `2404 passed, 17 skipped` (0.60.0).

Some tests compare this contract against `kgspin-core` or `kgspin-blueprint` checked out **next to** this
one (`../kgspin-core`, `../kgspin-blueprint`). Without those checkouts they skip; they are counted in the
skips above.

## Using it from another repo

Other repos depend on this one; this repo imports none of them. Declare it as a dependency in your
`pyproject.toml` (`kgspin-interface>=0.60.0`), or install a local clone with `pip install -e <path>` while
changing the contract alongside your repo.
