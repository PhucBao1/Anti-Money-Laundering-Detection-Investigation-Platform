"""Run a command with the variables of .env, for tools that run on the host.

    python tools/with_env.py pytest tests/e2e

.env is read as data. Sourcing it in a shell would run a mistyped line as a command and print the
secret on it.
"""
from __future__ import annotations

import os
import sys

from make_env import REPO, read


def main() -> None:
    env = {**read((REPO / ".env").read_text()), **os.environ}
    # On the host Redis is reached through its published port.
    env.update(REDIS_HOST="localhost", REDIS_PORT=env["REDIS_HOST_PORT"])
    os.execvpe(sys.argv[1], sys.argv[1:], env)


if __name__ == "__main__":
    main()
