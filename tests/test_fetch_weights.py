"""Deploy-time weight download: checksum enforcement and safe extraction."""

import hashlib
import zipfile

import pytest

from neuroscan.fetch_weights import fetch, main


def _zip(path, entries):
    with zipfile.ZipFile(path, "w") as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return path.as_uri(), hashlib.sha256(path.read_bytes()).hexdigest()


def test_fetch_verifies_and_extracts(tmp_path):
    url, sha = _zip(tmp_path / "m.zip", {"run_a/best.pt": b"x", "run_a/metrics.json": b"{}"})
    assert fetch(url, sha, tmp_path / "w") == ["run_a"]
    assert (tmp_path / "w" / "run_a" / "best.pt").read_bytes() == b"x"


def test_fetch_rejects_bad_checksum_and_extracts_nothing(tmp_path):
    url, _ = _zip(tmp_path / "m.zip", {"run_a/best.pt": b"x"})
    with pytest.raises(ValueError, match="SHA-256"):
        fetch(url, "0" * 64, tmp_path / "w")
    assert not (tmp_path / "w" / "run_a").exists()
    with pytest.raises(ValueError, match="required"):
        fetch(url, "", tmp_path / "w")


def test_fetch_rejects_path_traversal_and_missing_checkpoint(tmp_path):
    url, sha = _zip(tmp_path / "evil.zip", {"../escape.pt": b"x"})
    with pytest.raises(ValueError, match="unsafe"):
        fetch(url, sha, tmp_path / "w")
    assert not (tmp_path / "escape.pt").exists()
    url, sha = _zip(tmp_path / "empty.zip", {"run_a/metrics.json": b"{}"})
    with pytest.raises(ValueError, match="best.pt"):
        fetch(url, sha, tmp_path / "w2")


def test_main_skips_without_url(monkeypatch):
    monkeypatch.delenv("NEUROSCAN_WEIGHTS_URL", raising=False)
    assert main([]) == 0
