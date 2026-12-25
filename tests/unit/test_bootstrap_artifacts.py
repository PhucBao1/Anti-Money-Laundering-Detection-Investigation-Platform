"""Artifacts are only installed when their checksum matches the manifest."""
import hashlib

import pytest

from tools.bootstrap_artifacts import ChecksumError, check, fetch


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def test_a_matching_file_is_installed(tmp_path):
    source, root = tmp_path / "src", tmp_path / "repo"
    (source / "a").mkdir(parents=True)
    (source / "a" / "m.pkl").write_bytes(b"model")
    assert fetch(str(source), "a/m.pkl", _digest(b"model"), root) == "fetched"
    assert fetch(str(source), "a/m.pkl", _digest(b"model"), root) == "ok"
    assert check({"a/m.pkl": {"sha256": _digest(b"model")}}, root) == []


def test_a_tampered_file_is_refused_and_the_old_one_kept(tmp_path):
    source, root = tmp_path / "src", tmp_path / "repo"
    source.mkdir()
    root.mkdir()
    (source / "m.pkl").write_bytes(b"tampered")
    (root / "m.pkl").write_bytes(b"old")
    with pytest.raises(ChecksumError):
        fetch(str(source), "m.pkl", _digest(b"model"), root)
    assert (root / "m.pkl").read_bytes() == b"old"
    assert [p.name for p in root.iterdir()] == ["m.pkl"]


def test_the_stand_in_model_passes_the_serving_contract(tmp_path):
    import joblib

    from services.model_serving.src.services.model_registry import load_from_file
    from tools.make_dev_model import build_bundle

    path = tmp_path / "dev.pkl"
    joblib.dump(build_bundle(rows=4000), path)
    assert load_from_file(str(path))["dev_model"] is True
