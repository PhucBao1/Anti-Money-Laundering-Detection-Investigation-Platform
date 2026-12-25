"""
No credential is allowed to live in a file that git tracks.

`mlflow123` sat in docker-compose.monitor.yml — twice, once as the Postgres init password
and once inside the MLflow backend-store URI. Grafana shipped `admin/admin`. Superset shipped
a fixed SUPERSET_SECRET_KEY, which is not a weak password but an authentication bypass: the
key signs the session cookies, so anyone holding it forges a valid admin session without ever
seeing a password.

All three were flagged in the roadmap and stayed for weeks, because nothing failed. A secret
in a repo does not break a build; it just quietly becomes everyone's.

The rule this file enforces is narrow and checkable: a credential in compose must be a
variable reference, and it must have NO DEFAULT. `${VAR:-mlflow123}` is the same secret with
extra steps — every deployment that forgets to set the variable falls back to the value in
the public history.
"""
import re
from pathlib import Path

import pytest

COMPOSE = Path(__file__).resolve().parents[2] / "platform" / "compose"

SECRET_KEY = re.compile(
    r"(PASSWORD|SECRET|_KEY|TOKEN|CREDENTIAL)", re.I)

# Not secrets, despite matching on the name.
EXEMPT = {"API_KEY_HEADER", "SCHEMA_REGISTRY_URL"}

# A value that is a bare variable reference with no fallback: ${FOO} or ${FOO:?msg}.
NO_DEFAULT = re.compile(r"^\$\{[A-Z_][A-Z0-9_]*(:\?[^}]*)?\}$")


def _env_pairs(text: str):
    """
    Every `KEY: value` / `- KEY=value` in a compose file, with the line it came from.

    Deliberately a regex over the raw text rather than a YAML walk: a credential can also
    hide inside a `command:` block (the MLflow backend-store URI did exactly that, and a
    YAML-level scan of `environment:` would have missed it).
    """
    for lineno, line in enumerate(text.splitlines(), 1):
        stripped = line.strip().lstrip("- ")
        m = re.match(r"([A-Za-z_][A-Za-z0-9_]*)\s*[:=]\s*(.+)$", stripped)
        if m:
            yield lineno, m.group(1), m.group(2).strip().strip('"\''), line


@pytest.mark.parametrize("path", sorted(COMPOSE.glob("docker-compose*.yml")),
                         ids=lambda p: p.name)
def test_no_literal_credential_in_compose(path):
    text = path.read_text()
    offences = []

    for lineno, key, value, line in _env_pairs(text):
        if key in EXEMPT or not SECRET_KEY.search(key):
            continue
        if not value or NO_DEFAULT.match(value):
            continue
        # `${VAR:-}` is an optional secret that is empty when unset.
        if value.startswith("${") and ":-" in value and not value.endswith(":-}"):
            offences.append(f"{path.name}:{lineno}  {key} falls back to a literal: {value}")
        elif not value.startswith("${"):
            offences.append(f"{path.name}:{lineno}  {key} is a literal: {value}")

    assert not offences, (
        "credentials must be ${VAR} or ${VAR:?msg} — never a literal, and never a "
        "${VAR:-default}, which is the same literal one level down:\n  "
        + "\n  ".join(offences))


def test_the_mlflow_connection_string_carries_no_password():
    """
    The one that hid. It was not in an `environment:` block at all — it was spliced into the
    `command:` that starts the server, so every scan of the obvious place came back clean.
    """
    text = (COMPOSE / "docker-compose.monitor.yml").read_text()
    for match in re.finditer(r"postgresql://([^\s]+)", text):
        uri = match.group(1)
        if "@" not in uri:
            continue
        userinfo = uri.split("@", 1)[0]
        if ":" in userinfo:
            _, password = userinfo.split(":", 1)
            assert password.startswith("${"), (
                f"the MLflow backend-store URI carries a literal password: {password}")


def test_the_template_ships_the_variable_names_but_no_values():
    """
    .env.example has to name every secret compose demands — a template that omits them turns
    a `${VAR:?}` into a startup crash the next person has to reverse-engineer — and it has to
    ship them EMPTY, or it is just the secret again under a friendlier filename.
    """
    example = Path(__file__).resolve().parents[2] / ".env.example"
    text = example.read_text()

    required = set()
    for path in COMPOSE.glob("docker-compose*.yml"):
        for var in re.findall(r"\$\{([A-Z_][A-Z0-9_]*):\?", path.read_text()):
            required.add(var)

    for var in sorted(required):
        match = re.search(rf"^{var}=(.*)$", text, re.M)
        assert match, f".env.example does not mention {var}, which compose requires"
        assert not match.group(1).strip(), (
            f".env.example ships a value for {var}; a template with a working credential in "
            f"it is a credential in the repo")


def test_services_have_no_built_in_credentials():
    """A service that starts with a known key or password will run in production with it."""
    repo = COMPOSE.parents[1]
    offences = [f"{path.relative_to(repo)}" for folder in ("services", "libs", "ml", "pipelines", "tools")
                for path in (repo / folder).rglob("*.py")
                if re.search(r"admin:password@|fraud-detection-secret-key", path.read_text())]
    assert not offences
