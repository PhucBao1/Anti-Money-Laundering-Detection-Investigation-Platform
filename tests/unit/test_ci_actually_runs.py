"""
The CI config, tested like code — because it is the thing that tests everything else.

The workflow this replaces triggered only on `services/**` and `libs/**`. Every change to
`ml/`, `pipelines/`, `tools/` or `tests/` — most of this repo, and where most of the
defects lived — ran no CI at all. When it did run it executed `tests/unit/` alone, skipping
42 integration and chaos tests, and lint carried `continue-on-error: true`, so 79 lint
errors accumulated, 18 of them undefined names sitting in dead files.

279 tests, and a pipeline that usually ran none of them. A calibrator that flattened every
score, a metric that inflated F1, and a GNN fed features of magnitude 5e11 all reached the
working tree unchallenged. So the config gets tests of its own.
"""
from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[2] / ".github" / "workflows"
CI = yaml.safe_load((WORKFLOWS / "ci.yml").read_text())

# `on:` is parsed by PyYAML as the boolean True — YAML 1.1 says so.
TRIGGERS = CI.get("on", CI.get(True))


def _all_run_steps() -> str:
    return "\n".join(
        step.get("run", "")
        for job in CI["jobs"].values()
        for step in job.get("steps", []))


def test_ci_is_not_scoped_to_a_corner_of_the_repo():
    """
    No `paths:` filter. The old one meant a change to ml/ or pipelines/ triggered nothing,
    which is how every defect this month walked in.
    """
    for event in ("push", "pull_request"):
        config = TRIGGERS.get(event) or {}
        assert "paths" not in config, (
            f"{event} is path-filtered: changes outside those paths would run no CI, "
            f"which is exactly the hole this workflow was written to close")


def test_ci_runs_more_than_the_unit_tests():
    runs = _all_run_steps()
    for suite in ("tests/unit", "tests/chaos", "tests/integration"):
        assert suite in runs, f"CI does not run {suite}"


def test_lint_is_a_gate_and_not_a_suggestion():
    """
    `continue-on-error: true` on lint let 79 errors pile up — including 18 undefined names,
    each a guaranteed NameError, in files nobody had noticed were dead.
    """
    lint = CI["jobs"]["lint"]
    for step in lint["steps"]:
        assert not step.get("continue-on-error"), \
            f"lint step '{step.get('name')}' cannot fail the build"


def test_lint_covers_every_source_tree():
    runs = _all_run_steps()
    ruff = next(line for line in runs.splitlines() if line.strip().startswith("ruff check"))
    for tree in ("services/", "libs/", "ml/", "pipelines/", "tools/", "tests/"):
        assert tree in ruff, f"ruff does not lint {tree}"


def test_the_images_are_built():
    """
    The scoring image once shipped code older than the model it served, and returned 500 on
    every request. A build that never runs cannot tell you that.
    """
    repo = WORKFLOWS.parents[1]
    built = set(CI["jobs"]["images"]["strategy"]["matrix"]["service"])
    if "make up-core" in _all_run_steps():
        for name in ("apps", "cases"):
            compose = yaml.safe_load(
                (repo / "platform" / "compose" / f"docker-compose.{name}.yml").read_text())
            built |= {Path(spec["build"]["dockerfile"]).parent.name
                      for spec in compose["services"].values()
                      if "dockerfile" in spec.get("build", {})}
    assert {path.parent.name for path in repo.glob("services/*/Dockerfile")} <= built


def test_the_superseded_workflows_are_gone():
    for stale in ("ci_apps.yml", "ci_libs.yml"):
        assert not (WORKFLOWS / stale).exists(), (
            f"{stale} still exists: two CI configs on the same repo means one of them is "
            f"the one nobody reads")


@pytest.mark.parametrize("suite", ["tests/unit", "tests/chaos", "tests/integration"])
def test_the_suites_ci_claims_to_run_actually_exist(suite):
    assert (Path(__file__).resolve().parents[2] / suite).is_dir()
