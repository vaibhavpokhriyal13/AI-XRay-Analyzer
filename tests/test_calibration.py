"""Calibration fixes introduced after run 1 (dn121_chex_asl_224)."""

import json

import numpy as np
import pandas as pd
import torch

from neuroscan import metrics as M


def _shifted_logits(n=20000, shift=3.0, seed=0):
    """Labels drawn from sigmoid(z); the model reports z + shift (upward bias, as ASL produces)."""
    rng = np.random.default_rng(seed)
    z = rng.normal(-2.5, 1.5, (n, 1))
    y = (rng.random((n, 1)) < 1 / (1 + np.exp(-z))).astype(float)
    return z + shift, y


def test_platt_fixes_shift_that_temperature_cannot():
    z, y = _shifted_logits()
    T = M.fit_temperature(z, y)
    a, b = M.fit_platt(z, y)
    p_t = 1 / (1 + np.exp(-z / T))
    p_p = 1 / (1 + np.exp(-(a * z + b)))
    ece_t, ece_p = M.expected_calibration_error(y, p_t)[0], M.expected_calibration_error(y, p_p)[0]
    assert ece_p < 0.02 < ece_t
    assert abs(a[0] - 1.0) < 0.1 and abs(b[0] + 3.0) < 0.3
    assert M.auroc(y, p_p)[0] == M.auroc(y, z)[0]  # monotone: ranking unchanged


def test_old_checkpoint_without_calib_bias_loads(tmp_path):
    from neuroscan.models import NeuroScanNet, load_checkpoint, save_checkpoint

    m = NeuroScanNet("densenet121-imagenet", pretrained=False, input_size=32)
    m.set_calibration(np.full(14, 2.0), np.full(14, 0.3))
    save_checkpoint(m, tmp_path / "new.pt")
    ck = torch.load(tmp_path / "new.pt", weights_only=False)
    del ck["state_dict"]["calib_bias"]  # emulate a v2.0 checkpoint (e.g. run 1)
    torch.save(ck, tmp_path / "old.pt")
    old = load_checkpoint(tmp_path / "old.pt")
    assert torch.all(old.calib_bias == 0) and torch.allclose(old.temperature, torch.full((14,), 2.0))
    z = torch.tensor([[1.0] * 14])
    assert torch.allclose(old.logits_to_probs(z), torch.sigmoid(z / 2.0))


def test_platt_bias_round_trips_through_checkpoint(tmp_path):
    from neuroscan.models import NeuroScanNet, load_checkpoint, save_checkpoint

    m = NeuroScanNet("densenet121-imagenet", pretrained=False, input_size=32)
    m.set_calibration(np.full(14, 0.5), np.full(14, 0.2), np.full(14, -3.0))
    save_checkpoint(m, tmp_path / "c.pt")
    r = load_checkpoint(tmp_path / "c.pt")
    z = torch.zeros(1, 14)
    assert torch.allclose(r.logits_to_probs(z), torch.sigmoid(torch.full((1, 14), -3.0)))


def test_stale_cache_is_rebuilt_when_order_changes(tmp_path):
    from PIL import Image

    from neuroscan.data import build_cache

    imgs = {}
    for i, v in enumerate((10, 200)):
        p = tmp_path / f"{i}.png"
        Image.fromarray(np.full((20, 20), v, np.uint8)).save(p)
        imgs[p.name] = p
    df = pd.DataFrame({"image": ["0.png", "1.png"]})
    mm = build_cache(df, imgs, tmp_path / "c", 8, workers=1)
    first = np.memmap(mm, dtype=np.uint8, mode="r", shape=(2, 8, 8))[:, 0, 0].copy()
    mm = build_cache(df.iloc[::-1].reset_index(drop=True), imgs, tmp_path / "c", 8, workers=1)
    second = np.memmap(mm, dtype=np.uint8, mode="r", shape=(2, 8, 8))[:, 0, 0].copy()
    assert first[0] < first[1] and second[0] > second[1]  # rows follow the new order


def test_engine_hides_probabilities_of_poorly_calibrated_labels(tmp_path):
    from neuroscan.engine import Engine, EngineConfig
    from neuroscan.models import NeuroScanNet

    eng = Engine.__new__(Engine)
    eng.cfg = EngineConfig(max_ece=0.10)
    m = NeuroScanNet("densenet121-imagenet", pretrained=False, input_size=32)
    labels = m.labels
    metrics = {"synthetic_smoke_test": False, "calibration": {"method": "platt"},
               "test": {"macro_ece": 0.2, "per_label": {
                   l: {"ece": 0.05 if l in ("Cardiomegaly", "Hernia") else 0.3, "n_pos": 86 if l == "Hernia" else 1000}
                   for l in labels}}}
    (tmp_path / "metrics.json").write_text(json.dumps(metrics))
    eng._attach_calibration_quality(m, tmp_path / "metrics.json")
    assert m.calibration_summary["labels_within_max_ece"] == ["Cardiomegaly"]
    assert m.calibration_quality["Effusion"] == 0.3
    assert "Hernia" not in m.calibration_quality  # too few positives for ECE to mean anything
