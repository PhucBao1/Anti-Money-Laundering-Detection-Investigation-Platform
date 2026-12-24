"""Fetch the files git does not carry (model bundle, regulatory texts) and verify them.

Usage:
    python tools/bootstrap_artifacts.py --source /path/or/https-base-url
    python tools/bootstrap_artifacts.py --check

Every file is checked against tools/artifacts.json before it is put in place. The model
is a pickle, so loading one from an unverified source would execute its code.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
MANIFEST = Path(__file__).with_name("artifacts.json")


class ChecksumError(RuntimeError):
    """A file's content does not match the manifest."""


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _copy(source: str, name: str, target: Path) -> None:
    if source.startswith("https://"):
        with urllib.request.urlopen(f"{source.rstrip('/')}/{name}") as response, \
                open(target, "wb") as out:
            shutil.copyfileobj(response, out)
    else:
        shutil.copyfile(Path(source) / name, target)


def fetch(source: str, name: str, expected: str, root: Path = REPO) -> str:
    """Place one file, or leave the existing one if it already matches."""
    target = root / name
    if target.exists() and sha256(target) == expected:
        return "ok"

    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        candidate = Path(tmp) / target.name
        _copy(source, name, candidate)
        actual = sha256(candidate)
        if actual != expected:
            raise ChecksumError(f"{name}: expected {expected[:12]}, got {actual[:12]}")
        candidate.replace(target)
    return "fetched"


def check(manifest: dict, root: Path = REPO) -> list[str]:
    """Names that are missing or do not match."""
    return [name for name, spec in manifest.items()
            if not (root / name).exists() or sha256(root / name) != spec["sha256"]]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--source", help="directory or https base URL holding the same layout")
    parser.add_argument("--group", choices=["model", "regulatory"], help="only this group")
    parser.add_argument("--check", action="store_true", help="verify without fetching")
    args = parser.parse_args()

    manifest = {name: spec for name, spec in json.loads(MANIFEST.read_text()).items()
                if not args.group or spec["group"] == args.group}

    if args.check or not args.source:
        bad = check(manifest)
        for name in bad:
            print(f"missing or changed: {name}")
        if bad and not args.check:
            print("pass --source to fetch them, or run tools/make_dev_model.py for a stand-in model")
        return 1 if bad else 0

    for name, spec in manifest.items():
        print(f"{fetch(args.source, name, spec['sha256']):8} {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
