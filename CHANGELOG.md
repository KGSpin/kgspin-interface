# Changelog

## Unreleased

- `hashing.canonical_bytes` / `sha256_hex` and `ids.canonical_json_bytes` refuse NaN and the infinities with
  `ValueError`. They used to write `NaN` / `Infinity`, which are not JSON, so no other language could reproduce the
  bytes. No hash of a payload without them changes (`docs/hashing.md`).
- `ProtocolMismatchError` pointed at a document that is not in this repository. Its message now says what to do
  (recompile the bundle with a matching kgspin-blueprint release) and links `docs/versioning.md`.

## 0.59.1

Packaging only; no change to the contract (types, Protocols, version constants or hashing are those of 0.59.0).

- Published on PyPI: `pip install kgspin-interface`. The README, which is also the PyPI project page, now installs by
  pip, and its links are absolute so they resolve on PyPI.
- SECURITY.md, CONTRIBUTING.md and docs/installation.md no longer say the package is not on PyPI.
- A release workflow builds, checks and publishes each `v*` tag: TestPyPI first, then PyPI behind a reviewed
  environment, using trusted publishing.

## 0.59.0

First public release. The contract types, Protocols, version constants and canonical hashing that `kgspin-core`,
`kgspin-blueprint` and `kgspin-loom` build against. See [README.md](README.md) for the public surface and
[docs/versioning.md](docs/versioning.md) for the version axes and their bump rules.
