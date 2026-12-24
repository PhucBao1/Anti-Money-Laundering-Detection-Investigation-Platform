"""
Packaging consistency: pyproject is the source of truth for dependencies.

The Dockerfiles still install from per-service requirements.txt — a flat, pinnable
list is the right thing inside an image, and it keeps the pip layer cached. But two
places declaring dependencies drift, and today they had: `pybreaker` appeared in no
requirements file at all, so the chaos tests had never once been run.

So the rule enforced here is one-directional: everything a service's requirements.txt
asks for must also appear in that service's pyproject extra.
"""
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PYPROJECT = REPO / "pyproject.toml"

# service requirements file -> the pyproject extra it must agree with
SERVICE_EXTRAS = {
    "services/ingestion_api/requirements.txt": "ingestion",
    "services/model_serving/requirements.txt": "serving",
    "services/streaming_engine/requirements.txt": "streaming",
    "services/feature_materializer/requirements.txt": "materializer",
    "services/case_manager/requirements.txt": "case_manager",
    "tools/load_generator/requirements.txt": "tools",
    "tests/requirements.txt": "dev",
}

# Names that legitimately differ between the two files (import name vs distribution,
# or a transitive pin an image needs and a dev env gets for free).
ALIASES = {
    "confluent-kafka[schema-registry]": "confluent-kafka",
    "opentelemetry-instrumentation-fastapi": "opentelemetry-instrumentation-fastapi",
}


def normalise(line: str) -> str:
    """'confluent-kafka[schema-registry]>=2.3.0' -> 'confluent-kafka'"""
    name = re.split(r"[<>=!~\[]", line.strip(), maxsplit=1)[0]
    return name.strip().lower().replace("_", "-")


def read_requirements(path: Path) -> set[str]:
    if not path.exists():
        return set()
    return {normalise(line) for line in path.read_text().splitlines()
            if line.strip() and not line.strip().startswith(("#", "-"))}


def _group(header: str, name: str | None = None) -> set[str]:
    """Parse one dependency list without tomllib, which arrived in Python 3.11."""
    text = PYPROJECT.read_text()
    anchor = text.index(header)
    start = text.index(f"{name} = [", anchor) if name else text.index("dependencies = [", anchor)
    end = text.index("\n]", start)
    return {normalise(line.strip().strip('",'))
            for line in text[start:end].splitlines()[1:]
            if line.strip() and not line.strip().startswith("#")}


def read_extra(name: str) -> set[str]:
    """An extra plus the core dependencies every install already carries."""
    core = _group("[project]")
    return core | _group("[project.optional-dependencies]", name)


def test_every_extra_in_the_map_exists():
    text = PYPROJECT.read_text()
    for extra in set(SERVICE_EXTRAS.values()):
        assert f"{extra} = [" in text, f"pyproject has no `{extra}` extra"


@pytest.mark.parametrize("requirements_path,extra", sorted(SERVICE_EXTRAS.items()))
def test_requirements_are_covered_by_the_pyproject_extra(requirements_path, extra):
    required = read_requirements(REPO / requirements_path)
    declared = read_extra(extra)

    missing = {r for r in required if r not in declared and ALIASES.get(r, r) not in declared}
    assert not missing, (
        f"{requirements_path} installs {sorted(missing)}, absent from pyproject's "
        f"`{extra}` extra — the two will drift")


# Third-party modules a service imports but need not declare: they arrive as a
# dependency of something it does declare.
TRANSITIVE = {"starlette"}  # pulled in by fastapi

# import name -> distribution name, where they differ.
DISTRIBUTION = {
    "confluent_kafka": "confluent-kafka",
    "prometheus_client": "prometheus-client",
    "pydantic_settings": "pydantic-settings",
    "sklearn": "scikit-learn",
    "jwt": "pyjwt",
    "yaml": "pyyaml",
    "psycopg2": "psycopg2-binary",
    "azure": "azure-monitor-opentelemetry-exporter",
    "opentelemetry": "opentelemetry-api",
}

SERVICE_DIRS = ["services/ingestion_api", "services/model_serving",
                "services/feature_materializer", "services/case_manager"]

LIBS_PYPROJECT = REPO / "libs" / "fincrime_core" / "pyproject.toml"
CORE_SOURCE = REPO / "libs" / "fincrime_core" / "src" / "fincrime_core"


def third_party_imports(root: Path, skip: Path | None = None) -> set[str]:
    """Top-level modules a package imports that are neither stdlib nor first-party."""
    import ast
    import sys

    first_party = {"fincrime_core", "pipelines", "ml", "tools", "tests"} | {
        Path(d).name for d in SERVICE_DIRS}
    found: set[str] = set()

    for path in root.rglob("*.py"):
        if "__pycache__" in path.parts or (skip and skip in path.parents):
            continue
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                found |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                found.add(node.module.split(".")[0])

    return {m for m in found
            if m not in sys.stdlib_module_names and m not in first_party}


@pytest.mark.parametrize("service", SERVICE_DIRS, ids=lambda s: s.split("/")[-1])
def test_every_imported_package_is_declared(service):
    """
    The direction that matters at runtime, and the one the coverage test above does
    NOT check: a module the code imports must be installable in the image.

    `slowapi` was imported by ingestion_api/src/api/routes.py and declared nowhere.
    The container built fine and then died at import with ModuleNotFoundError — a
    failure no unit test could see, because the dev environment happened to have it.
    """
    root = REPO / service
    declared = read_requirements(root / "requirements.txt")
    # Evaluation suites run in CI and on a workstation, never inside the image.
    dev_only = root / "src" / root.name / "eval"

    missing = set()
    for module in third_party_imports(root, skip=dev_only):
        if module in TRANSITIVE:
            continue
        distribution = DISTRIBUTION.get(module, module.replace("_", "-"))
        if distribution not in declared:
            missing.add(distribution)

    assert not missing, (
        f"{service} imports {sorted(missing)} but its requirements.txt does not "
        f"declare them — the image will crash on startup")


def _core_dependencies(section: str) -> set[str]:
    text = LIBS_PYPROJECT.read_text()
    start = text.index(f"{section} = [")
    return {normalise(line.strip().strip('",'))
            for line in text[start:text.index("\n]", start)].splitlines()[1:]}


@pytest.mark.parametrize("package", ["contracts", "features", "observability", "scoring",
                                     "lakehouse"])
def test_core_declares_everything_it_imports(package):
    """Every image installs fincrime_core, so an undeclared import breaks the whole platform.

    `scoring` and `lakehouse` need heavier packages; those sit in the extra of the same name.
    """
    declared = _core_dependencies("dependencies")
    if package in ("scoring", "lakehouse"):
        declared |= _core_dependencies(package)

    needed = {DISTRIBUTION.get(m, m.replace("_", "-"))
              for m in third_party_imports(CORE_SOURCE / package)}
    # opentelemetry.* ships as several distributions; any of them satisfies the import.
    missing = {n for n in needed if not any(d.startswith(n) for d in declared)}
    assert not missing


@pytest.mark.parametrize("service,package", [
    ("model_serving", "scoring"), ("case_manager", "lakehouse")])
def test_a_service_installs_the_core_extra_it_uses(service, package):
    declared = read_requirements(REPO / "services" / service / "requirements.txt")
    assert _core_dependencies(package) <= declared


def test_libs_does_not_declare_what_it_never_imports():
    # It used to require confluent-kafka, pulling a C extension into every image
    # that installs libs, for code that does not exist.
    text = LIBS_PYPROJECT.read_text()
    assert "confluent-kafka" not in text


def test_no_requirements_file_has_a_concatenated_line():
    """
    `locust` + `pybreaker>=1.0` became `locustpybreaker>=1.0` when a dependency was
    appended to a file with no trailing newline. pip would have installed a package
    that does not exist.
    """
    offenders = []
    for path in REPO.rglob("requirements*.txt"):
        if any(part in path.parts for part in ("mlruns", "data", ".git")):
            continue
        for line in path.read_text().splitlines():
            name = normalise(line)
            # A distribution name never contains two of these back to back.
            if name and re.search(r"[a-z]{4,}(locust|pytest|numpy|pandas)", name):
                offenders.append((path.name, line))
    assert not offenders, f"concatenated requirement lines: {offenders}"


def test_the_retired_nigerian_stack_is_gone_from_the_root_requirements():
    # xgboost / streamlit / jupyter were there for the trainer we deleted.
    root = read_requirements(REPO / "requirements.txt")
    assert "xgboost" not in root
    assert "streamlit" not in root


def test_the_eval_suite_dependencies_are_in_the_dev_extra():
    declared = read_extra("dev") | read_extra("case_manager")
    modules = third_party_imports(REPO / "services" / "case_manager" / "src" / "case_manager" / "eval")
    missing = {DISTRIBUTION.get(m, m.replace("_", "-")) for m in modules} - declared
    assert not missing
