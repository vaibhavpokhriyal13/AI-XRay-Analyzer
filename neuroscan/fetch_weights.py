"""Download a trained run (zip from a GitHub Release) into ``weights/`` at deploy time.

    NEUROSCAN_WEIGHTS_URL=https://github.com/<user>/<repo>/releases/download/<tag>/<file>.zip
    NEUROSCAN_WEIGHTS_SHA256=<hex digest>
    python -m neuroscan.fetch_weights

The checkpoint is loaded with ``torch.load`` (pickle), so the archive's SHA-256 is
**required** and checked before anything is extracted: a corrupted or substituted file
fails the build instead of being executed. Does nothing if ``NEUROSCAN_WEIGHTS_URL`` is
unset, so local development is unaffected. Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

DEFAULT_DIR = Path(__file__).resolve().parents[1] / "weights"


def _safe_members(z: zipfile.ZipFile, dest: Path) -> list[zipfile.ZipInfo]:
    dest = dest.resolve()
    out = []
    for info in z.infolist():
        target = (dest / info.filename).resolve()
        if dest not in target.parents and target != dest:
            raise ValueError(f"unsafe path in archive: {info.filename}")
        out.append(info)
    return out


def fetch(url: str, sha256: str, dest: str | Path = DEFAULT_DIR, timeout: int = 300) -> list[str]:
    """Download ``url``, verify ``sha256``, extract into ``dest``. Returns run folder names."""
    if not sha256:
        raise ValueError("NEUROSCAN_WEIGHTS_SHA256 is required when NEUROSCAN_WEIGHTS_URL is set")
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "weights.zip"
        req = urllib.request.Request(url, headers={"User-Agent": "neuroscan-fetch-weights"})
        with urllib.request.urlopen(req, timeout=timeout) as r, open(archive, "wb") as f:
            shutil.copyfileobj(r, f)
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        if digest.lower() != sha256.strip().lower():
            raise ValueError(f"SHA-256 mismatch: expected {sha256}, got {digest}")
        with zipfile.ZipFile(archive) as z:
            members = _safe_members(z, dest)
            z.extractall(dest, members)
            runs = sorted({Path(m.filename).parts[0] for m in members if len(Path(m.filename).parts) > 1})
    missing = [r for r in runs if not (dest / r / "best.pt").exists()]
    if not runs or missing:
        raise ValueError(f"archive has no <run>/best.pt (runs={runs}, missing={missing})")
    return runs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--url", default=os.environ.get("NEUROSCAN_WEIGHTS_URL", ""))
    ap.add_argument("--sha256", default=os.environ.get("NEUROSCAN_WEIGHTS_SHA256", ""))
    ap.add_argument("--dest", default=os.environ.get("NEUROSCAN_WEIGHTS_DIR", str(DEFAULT_DIR)))
    args = ap.parse_args(argv)
    if not args.url:
        print("[fetch_weights] NEUROSCAN_WEIGHTS_URL not set; skipping")
        return 0
    runs = fetch(args.url, args.sha256, args.dest)
    print(f"[fetch_weights] verified and extracted {runs} into {args.dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
