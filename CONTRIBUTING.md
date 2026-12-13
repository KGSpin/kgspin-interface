# Contributing

Thank you for your interest. Bug reports, documentation fixes and pull requests are welcome. For general questions,
write to **info@kgspin.pro**.

## Code of conduct

This project follows the Contributor Covenant 2.1; see [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md). Report
unacceptable behaviour to **info@kgspin.pro**.

## Licence of contributions

This project is licensed under the Apache License, Version 2.0. By contributing, you agree that your contribution is
licensed under the same licence (Apache-2.0 section 5). There is **no contributor licence agreement (CLA)**.

## Developer Certificate of Origin (DCO)

Every commit must be signed off to certify the Developer Certificate of Origin 1.1
(https://developercertificate.org/). Sign off with:

```bash
git commit -s
```

which adds this line to the commit message, using your real name and an e-mail address you control:

```
Signed-off-by: Your Name <your.email@example.org>
```

Pull requests with unsigned commits cannot be merged. To sign off commits you already made:
`git rebase --signoff <base>`, then force-push your branch.

## Setting up

Users install the package from PyPI (`pip install kgspin-interface`). To contribute, install from a clone:

```bash
git clone https://github.com/kgspin/kgspin-interface.git && cd kgspin-interface
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

No model download is needed: this package loads no model.

## Running the tests

```bash
pytest
```

The suite downloads nothing and needs no network. A few tests compare this contract against `kgspin-core` or
`kgspin-blueprint` checkouts placed next to this one (`../kgspin-core`, `../kgspin-blueprint`); without them those
tests skip.

All tests must pass before a pull request is merged. If you change behaviour, add or update a test.

## Pull requests

- Keep each pull request to one change, with a short description of what and why.
- Do not commit credentials, personal data, model weights, or data you do not have the right to redistribute.

## Reporting security issues

Do not open a public issue. Follow [SECURITY.md](SECURITY.md).
