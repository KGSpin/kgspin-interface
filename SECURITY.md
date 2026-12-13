# Security policy

## Reporting a vulnerability

Please report security issues privately to **security@kgspin.pro**. Do not open a public issue, pull request or
discussion for a suspected vulnerability.

Include, where you can:
- the affected repository and the commit hash or tag;
- what the issue is and what an attacker could do with it;
- steps to reproduce, or a proof of concept;
- whether you believe it is already public.

What happens next:
1. We acknowledge your report.
2. We confirm or rule out the issue and tell you which.
3. If confirmed, we prepare a fix, agree a disclosure date with you, and credit you in the release notes unless you
   ask us not to.

Please give us a reasonable chance to fix the issue before you disclose it.

## Supported versions

This project is published on PyPI as `kgspin-interface`; each release is built from the git tag `v<version>` of
the same version. Security fixes are made on the latest release only; older releases are not patched.

| version | supported |
|---|---|
| latest release (latest `v<version>` tag) | yes |
| older releases | no |
| untagged commits | no |

## What this package does at run time

`kgspin-interface` is a contract layer: pydantic models, Protocols and pure functions. It **downloads and runs no
model**. Model names appear in it only as data (for example `ModelPin` entries in an installation config).

Its only network access is two registry lookups, each made only when the caller invokes them with a URL the caller
supplies: `GraphStoreResolver` and `LLMAliasResolver` send an HTTP GET to that registry URL (timeout 10 s). They add
no authentication and no certificate pinning of their own; point them only at a registry you trust, over HTTPS.

## Known limitation

**Downloaded model weights are not verified against a hash.** This package downloads no weights. It carries model
identity and hash fields as data (for example `ModelPin` pins a model by task, domain and version; the model records
in `kgspin_interface.models` have `weight_hash` and signature fields), but it verifies nothing itself, and the KGSpin
engines built on these types do not yet check downloaded weights against a hash. Those engines describe the trust
boundary in their own SECURITY.md.

## Scope

In scope: the code in this repository at a supported tag. Out of scope: third-party models and data, the user's own
database installation, and vulnerabilities in dependencies that are already reported upstream (report those
upstream; tell us if our pinned version is affected).
