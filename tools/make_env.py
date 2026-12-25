"""Create .env from .env.example, generating a random value for every empty secret.

An existing .env is only extended with variables it lacks; no value in it is changed.
"""
from __future__ import annotations

import os
import re
import secrets
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
ASSIGNMENT = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


def render(template: str, root: Path, existing: str = "") -> str:
    known = {m[1] for line in existing.splitlines() if (m := ASSIGNMENT.match(line))}
    lines = []
    for line in template.splitlines():
        match = ASSIGNMENT.match(line)
        if not match:
            lines.append(line)
            continue
        name, value = match[1], match[2].strip()
        if name in known:
            continue
        if name == "PLATFORM_HOST_ROOT":
            value = str(root)
        elif not value:
            value = secrets.token_hex(24)
        lines.append(f"{name}={value}")
    if existing:
        lines = [line for line in lines if ASSIGNMENT.match(line)]
        return existing.rstrip("\n") + "\n" + "".join(f"{line}\n" for line in lines)
    return "\n".join(lines) + "\n"


def main() -> None:
    target = REPO / ".env"
    existing = target.read_text() if target.exists() else ""
    content = render((REPO / ".env.example").read_text(), REPO, existing)
    # Created private: it holds every credential of the local platform.
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(content)
    os.chmod(target, 0o600)
    print(f"{'extended' if existing else 'created'} {target}")


if __name__ == "__main__":
    main()
