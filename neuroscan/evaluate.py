"""Calibration, threshold selection and held-out evaluation.

Protocol (fixed *before* looking at the test set):
  1. Fit per-label temperatures on validation logits.
  2. Choose per-label thresholds on calibrated validation probabilities (Youden's J).
  3. Freeze both into the checkpoint, then evaluate exactly once on test.
"""

from __future__ import annotations

import json
import platform
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import torch

from . import __version__
from . import metrics as M
from .models import load_checkpoint, save_checkpoint


@torch.no_grad()
def predict_logits(model, loader, device) -> tuple[np.ndarray, np.ndarray]:
    model.eval()
    zs, ys = [], []
    for x, y, _ in loader:
        with torch.autocast(device_type=device, dtype=torch.float16, enabled=device == "cuda"):
            z = model(x.to(device))
        zs.append(z.float().cpu().numpy())
        ys.append(y.numpy())
    return np.concatenate(zs), np.concatenate(ys)


def _sigmoid(z):
    return 1 / (1 + np.exp(-z))


def calibrate_and_evaluate(ckpt_path, dl_val, dl_test, groups_val, groups_test, device, n_boot=1000,
                           synthetic=False, split_summary=None) -> dict:
    ckpt_path = Path(ckpt_path)
    out = ckpt_path.parent
    model = load_checkpoint(ckpt_path).to(device)
    labels = model.labels

    zv, yv = predict_logits(model, dl_val, device)
    T = M.fit_temperature(zv, yv)
    pv = _sigmoid(zv / T)
    th = M.youden_thresholds(yv, pv)
    model.set_calibration(T, th)
    extra = torch.load(ckpt_path, map_location="cpu", weights_only=False).get("extra", {})
    extra["calibration"] = {"method": "per-label temperature scaling + Youden thresholds", "fit_on": "validation"}
    save_checkpoint(model, ckpt_path, extra)

    zt, yt = predict_logits(model, dl_test, device)
    pt_raw, pt = _sigmoid(zt), _sigmoid(zt / T)

    results = {
        "schema": "neuroscan-metrics-v1",
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "synthetic_smoke_test": bool(synthetic),
        "warning": ("SYNTHETIC DATA — these numbers are meaningless and must not be reported"
                    if synthetic else None),
        "model": {"arch": model.arch, "input_size": model.input_size, "labels": labels,
                  "checkpoint": ckpt_path.name, "epoch": extra.get("epoch")},
        "environment": {"neuroscan": __version__, "torch": torch.__version__, "python": platform.python_version(),
                        "device": device},
        "split_summary": split_summary,
        "calibration": {"temperature": dict(zip(labels, map(float, T))),
                        "thresholds": dict(zip(labels, map(float, th)))},
        "validation": M.full_report(yv, pv, labels, th, groups_val, n_boot=0),
        "test": M.full_report(yt, pt, labels, th, groups_test, n_boot=n_boot),
        "test_uncalibrated_macro_ece": M.mean_ignore_none(M.expected_calibration_error(yt, pt_raw)),
    }
    (out / "metrics.json").write_text(json.dumps(results, indent=2))
    np.savez_compressed(out / "test_predictions.npz", y=yt, p=pt, logits=zt, groups=np.asarray(groups_test))
    try:
        make_figures(yt, pt, pt_raw, labels, out, synthetic)
    except Exception as e:  # plotting must never lose a finished run
        print("[neuroscan] figure generation skipped:", e)
    return results


def make_figures(y, p, p_raw, labels, out: Path, synthetic=False):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from sklearn.metrics import roc_curve

    tag = " (SYNTHETIC — not a result)" if synthetic else ""
    n = len(labels)
    cols = 5
    rows = int(np.ceil(n / cols))
    fig, axes = plt.subplots(rows, cols, figsize=(3.2 * cols, 3.0 * rows))
    for j, ax in enumerate(axes.ravel()):
        if j >= n:
            ax.axis("off")
            continue
        if y[:, j].min() != y[:, j].max():
            fpr, tpr, _ = roc_curve(y[:, j], p[:, j])
            au = M.auroc(y[:, [j]], p[:, [j]])[0]
            ax.plot(fpr, tpr, lw=1.5)
            ax.set_title(f"{labels[j]}  AUC={au:.3f}", fontsize=9)
        else:
            ax.set_title(f"{labels[j]} (no positives)", fontsize=9)
        ax.plot([0, 1], [0, 1], "k--", lw=0.6)
        ax.set_xlim(0, 1), ax.set_ylim(0, 1)
        ax.tick_params(labelsize=7)
    fig.suptitle("Test ROC curves" + tag)
    fig.tight_layout()
    fig.savefig(out / "roc_curves.png", dpi=130)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(4.5, 4.5))
    for name, pp in (("uncalibrated", p_raw), ("temperature-scaled", p)):
        rc = M.reliability_curve(y, pp)
        xs = [c for c, f in zip(rc["bin_confidence"], rc["bin_frequency"]) if c is not None]
        ys = [f for c, f in zip(rc["bin_confidence"], rc["bin_frequency"]) if c is not None]
        ax.plot(xs, ys, "o-", label=name)
    ax.plot([0, 1], [0, 1], "k--", lw=0.8)
    ax.set_xlabel("Predicted probability"), ax.set_ylabel("Observed frequency")
    ax.set_title("Reliability (all labels pooled)" + tag, fontsize=9)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out / "reliability.png", dpi=130)
    plt.close(fig)
