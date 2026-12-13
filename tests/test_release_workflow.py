"""The release workflow: trusted publishing, TestPyPI first, then PyPI behind a reviewer.

These checks read ``.github/workflows/*.yml`` as data. They pin the properties a careless edit
could silently lose: SHA-pinned actions, the tag-only trigger, the order TestPyPI -> PyPI, the
OIDC permission confined to the two upload jobs, and the environment names the indexes' trusted
publisher entries name.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

yaml = pytest.importorskip("yaml")

REPO = Path(__file__).resolve().parents[1]
WORKFLOWS = REPO / ".github" / "workflows"
RELEASE = WORKFLOWS / "release.yml"

if not RELEASE.is_file():  # an sdist carries tests/ but not .github/
    pytest.skip("no .github/workflows in this tree", allow_module_level=True)

_SHA_PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")


def _load(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    # PyYAML reads the bare key `on` as the boolean True.
    if True in data:
        data["on"] = data.pop(True)
    return data


def _uses(workflow: dict) -> list[str]:
    return [
        step["uses"]
        for job in workflow["jobs"].values()
        for step in job.get("steps", [])
        if "uses" in step
    ]


@pytest.mark.parametrize("path", sorted(WORKFLOWS.glob("*.yml")), ids=lambda p: p.name)
def test_every_action_is_pinned_to_a_commit_sha(path: Path) -> None:
    uses = _uses(_load(path))
    assert uses, path
    unpinned = [u for u in uses if not _SHA_PINNED.match(u)]
    assert not unpinned, f"{path.name}: actions not pinned to a 40-hex commit SHA: {unpinned}"


def test_release_runs_on_version_tags_only() -> None:
    on = _load(RELEASE)["on"]
    assert set(on) == {"push"}
    assert on["push"] == {"tags": ["v*"]}


def test_release_job_order_and_environments() -> None:
    jobs = _load(RELEASE)["jobs"]
    assert set(jobs) == {"build", "publish-testpypi", "publish-pypi"}
    assert jobs["publish-testpypi"]["needs"] == "build"
    assert jobs["publish-pypi"]["needs"] == "publish-testpypi"
    assert jobs["publish-testpypi"]["environment"]["name"] == "testpypi"
    assert jobs["publish-pypi"]["environment"]["name"] == "pypi"


def test_oidc_token_only_in_the_upload_jobs() -> None:
    wf = _load(RELEASE)
    assert wf["permissions"] == {"contents": "read"}
    jobs = wf["jobs"]
    assert "permissions" not in jobs["build"]
    for name in ("publish-testpypi", "publish-pypi"):
        assert jobs[name]["permissions"] == {"id-token": "write"}, name


def test_uploads_use_trusted_publishing_and_the_right_index() -> None:
    jobs = _load(RELEASE)["jobs"]

    def publish_step(job: str) -> dict:
        steps = [s for s in jobs[job]["steps"] if "gh-action-pypi-publish" in s.get("uses", "")]
        assert len(steps) == 1, job
        return steps[0]

    test_with = publish_step("publish-testpypi").get("with", {})
    prod_with = publish_step("publish-pypi").get("with", {})
    assert test_with.get("repository-url") == "https://test.pypi.org/legacy/"
    assert "repository-url" not in prod_with  # the default index, pypi.org
    for with_ in (test_with, prod_with):  # no stored token: OIDC only
        assert "password" not in with_ and "user" not in with_


def test_build_checks_the_tag_and_the_distributions() -> None:
    runs = "\n".join(s.get("run", "") for s in _load(RELEASE)["jobs"]["build"]["steps"])
    assert "uv build" in runs
    assert "twine check --strict dist/*" in runs
    assert "uv run pytest" in runs
    assert 'v${version}' in runs  # tag must equal v<package version>


def test_package_version_matches_the_import_version() -> None:
    import kgspin_interface

    project = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["version"] == kgspin_interface.__version__
