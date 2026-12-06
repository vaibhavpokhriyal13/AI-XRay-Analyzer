"""Integration tests: training loop on synthetic data and the full engine/API.

The engine tests need the pretrained weights (~200 MB, downloaded once by
TorchXRayVision). Set NEUROSCAN_SKIP_SLOW=1 to skip them.
"""

import io
import json
import os

import numpy as np
import pytest

slow = pytest.mark.skipif(os.environ.get("NEUROSCAN_SKIP_SLOW") == "1", reason="slow test")


def test_training_smoke_produces_flagged_metrics(tmp_path):
    from neuroscan.train import main

    main(["--synthetic", "--limit", "64", "--epochs", "1", "--img-size", "32", "--batch-size", "16",
          "--workers", "0", "--arch", "densenet121-imagenet", "--no-pretrained", "--n-boot", "20",
          "--ema", "0", "--out", str(tmp_path)])
    m = json.loads((tmp_path / "metrics.json").read_text())
    assert m["synthetic_smoke_test"] is True and "SYNTHETIC" in m["warning"]
    assert set(m["calibration"]["thresholds"]) == set(m["model"]["labels"])
    from neuroscan.models import load_checkpoint

    model = load_checkpoint(tmp_path / "best.pt")
    assert model.temperature.shape[0] == len(model.labels)
    assert np.allclose(model.temperature.numpy(), list(m['calibration']['temperature'].values()), atol=1e-5)
    assert model.thresholds.shape[0] == len(model.labels)


def _synthetic_chest_png():
    from PIL import Image

    from neuroscan.data import SyntheticCXRDataset

    x, _, _ = SyntheticCXRDataset(n=1, size=512)[0]
    buf = io.BytesIO()
    Image.fromarray((x[0].numpy() * 255).astype(np.uint8)).save(buf, format="PNG")
    return buf.getvalue()


@slow
def test_engine_rejects_non_radiograph():
    from neuroscan.engine import Engine, EngineConfig

    eng = Engine(EngineConfig(xrv_members=["all"], tta=1, weights_dir="__none__"))
    rgb = np.random.default_rng(0).integers(0, 255, (400, 400, 3), dtype=np.uint8)
    from PIL import Image

    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, format="PNG")
    r = eng.analyze(buf.getvalue())
    assert r["status"] == "rejected" and r["findings"] == [] and r["report"] is None


@slow
def test_api_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("NEUROSCAN_DB", str(tmp_path / "t.db"))
    import importlib

    import backend.app as appmod

    importlib.reload(appmod)
    from fastapi.testclient import TestClient

    from neuroscan.engine import Engine, EngineConfig

    appmod.STATE["engine"] = Engine(EngineConfig(xrv_members=["all"], tta=2, weights_dir="__none__"))
    c = TestClient(appmod.app)
    assert c.get("/api/v1/health").json()["status"] == "ready"
    card = c.get("/api/v1/model-card").json()
    assert card["evaluations"] == [] and card["evaluation_note"]

    r = c.post("/api/v1/analyze", files={"file": ("x.png", _synthetic_chest_png(), "image/png")},
               data={"force": "true", "reference": "TEST-1"}).json()
    assert r["status"] in ("ok", "forced") and r["findings"]
    sid = r["study_id"]
    assert c.get("/api/v1/studies").json()[0]["id"] == sid
    assert c.post(f"/api/v1/studies/{sid}/review",
                  json={"verdicts": {r['findings'][0]['label']: "disagree"}}).json()["saved"]
    assert c.get("/api/v1/feedback/summary").json()["n_reviews_labels"] == 1
    assert "Not a medical device" in c.get(f"/api/v1/studies/{sid}/report.txt").text
    assert c.delete(f"/api/v1/studies/{sid}").status_code == 200
