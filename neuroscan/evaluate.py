"""Calibration, threshold selection and held-out evaluation.

Protocol (fixed *before* looking at the test set):
  1. Fit per-label calibration on validation logits — Platt scaling (scale + offset,
     default) or temperature scaling (scale only).
  2. Choose per-label thresholds on calibrated validation probabilities (Youden's J).
  3. Freeze both into the checkpoint, then evaluate on test.

Re-evaluate an existing checkpoint (no training) on Kaggle::

    python -m neuroscan.evaluate --data-root /kaggle/input/... --cache-dir /kaggle/working/cache \
        --checkpoint runs/dn121_chex_asl_224/best.pt --calibration platt --note "why this re-run"

A previous ``metrics.json`` is never overwritten silently: it is archived as
``metrics.<created_utc>.json`` so every evaluation of a run stays on record.
"""

from __future__ import annotations

import argparse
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


def fit_calibration(zv: np.ndarray, yv: np.ndarray, method: str) -> tuple[np.ndarray, np.ndarray]:
    """Returns (temperature, bias) such that p = sigmoid(z / temperature + bias)."""
    if method == "temperature":
        return M.fit_temperature(zv, yv), np.zeros(zv.shape[1])
    if method == "platt":
        a, b = M.fit_platt(zv, yv)
        return 1.0 / a, b
    raise ValueError(method)


def calibrate_and_evaluate(ckpt_path, dl_val, dl_test, groups_val, groups_test, device, n_boot=1000,
                           synthetic=False, split_summary=None, calibration="platt", note=None) -> dict:
    ckpt_path = Path(ckpt_path)
    out = ckpt_path.parent
    model = load_checkpoint(ckpt_path).to(device)
    model.set_calibration(np.ones(len(model.labels)), np.full(len(model.labels), 0.5))  # raw logits below
    labels = model.labels

    zv, yv = predict_logits(model, dl_val, device)
    T, B = fit_calibration(zv, yv, calibration)
    pv = _sigmoid(zv / T + B)
    th = M.youden_thresholds(yv, pv)
    model.set_calibration(T, th, B)
    extra = torch.load(ckpt_path, map_location="cpu", weights_only=False).get("extra", {})
    extra["calibration"] = {"method": f"per-label {calibration} scaling + Youden thresholds", "fit_on": "validation"}
    save_checkpoint(model, ckpt_path, extra)

    zt, yt = predict_logits(model, dl_test, device)
    pt_raw, pt = _sigmoid(zt), _sigmoid(zt / T + B)

    results = {
        "schema": "neuroscan-metrics-v1",
        "created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "synthetic_smoke_test": bool(synthetic),
        "warning": ("SYNTHETIC DATA — these numbers are meaningless and must not be reported"
                    if synthetic else None),
        "note": note,
        "model": {"arch": model.arch, "input_size": model.input_size, "labels": labels,
                  "checkpoint": ckpt_path.name, "epoch": extra.get("epoch")},
        "environment": {"neuroscan": __version__, "torch": torch.__version__, "python": platform.python_version(),
                        "device": device},
        "split_summary": split_summary,
        "calibration": {"method": calibration,
                        "temperature": dict(zip(labels, map(float, T))),
                        "bias": dict(zip(labels, map(float, B))),
                        "thresholds": dict(zip(labels, map(float, th)))},
        "validation": M.full_report(yv, pv, labels, th, groups_val, n_boot=0),
        "test": M.full_report(yt, pt, labels, th, groups_test, n_boot=n_boot),
        "test_uncalibrated_macro_ece": M.mean_ignore_none(M.expected_calibration_error(yt, pt_raw)),
    }
    prev = out / "metrics.json"
    if prev.exists():
        old = json.loads(prev.read_text())
        prev.rename(out / f"metrics.{old.get('created_utc', 'previous').replace(':', '')}.json")
    prev.write_text(json.dumps(results, indent=2))
    np.savez_compressed(out / "val_predictions.npz", y=yv, logits=zv, groups=np.asarray(groups_val))
    np.savez_compressed(out / "test_predictions.npz", y=yt, p=pt, logits=zt, groups=np.asarray(groups_test))
    try:
        make_figures(yt, pt, pt_raw, labels, out, synthetic, calibration)
    except Exception as e:  # plotting must never lose a finished run
        print("[neuroscan] figure generation skipped:", e)
    return results


def main(argv=None):
    """Evaluate an existing checkpoint: rebuild the identical patient-level split, re-fit
    calibration on validation, score test. No training."""
    from torch.utils.data import DataLoader

    from .train import build_datasets, parse_args as train_args

    ap = argparse.ArgumentParser(description="Re-calibrate and evaluate a NeuroScan checkpoint")
    ap.add_argument("--checkpoint", required=True)
    ap.add_argument("--data-root", required=True)
    ap.add_argument("--cache-dir", default="cache")
    ap.add_argument("--calibration", default="platt", choices=["platt", "temperature"])
    ap.add_argument("--batch-size", type=int, default=128)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--n-boot", type=int, default=1000)
    ap.add_argument("--note", default=None, help="why this evaluation was run (stored in metrics.json)")
    a = ap.parse_args(argv)

    ckpt = Path(a.checkpoint)
    saved = torch.load(ckpt, map_location="cpu", weights_only=False)
    targs = saved.get("extra", {}).get("args", {})
    # Re-create the training run's data configuration so the split is identical.
    args = train_args(["--data-root", a.data_root, "--cache-dir", a.cache_dir, "--out", str(ckpt.parent),
                       "--img-size", str(targs.get("img_size", saved["input_size"])),
                       "--cache-size", str(targs.get("cache_size", 256)), "--seed", str(targs.get("seed", 42)),
                       "--limit", str(targs.get("limit", 0)), "--workers", str(a.workers)]
                      + (["--clahe"] if targs.get("clahe") else []))
    ds, _, groups, _, summary = build_datasets(args)
    old_summary = ckpt.parent / "split_summary.json"
    if old_summary.exists():
        old = json.loads(old_summary.read_text())
        for s in ("train", "val", "test"):
            if old[s]["images"] != summary[s]["images"] or old[s]["patients"] != summary[s]["patients"]:
                raise SystemExit(f"Re-created {s} split differs from the training run ({old[s]} vs {summary[s]}) — aborting.")
        print("[neuroscan] split re-created identically to the training run")
    device = "cuda" if torch.cuda.is_available() else "cpu"
    dl = {s: DataLoader(ds[s], a.batch_size, num_workers=a.workers, pin_memory=device == "cuda") for s in ("val", "test")}
    r = calibrate_and_evaluate(ckpt, dl["val"], dl["test"], groups["val"], groups["test"], device, n_boot=a.n_boot,
                               split_summary=summary, calibration=a.calibration, note=a.note)
    t = r["test"]
    print(f"[neuroscan] TEST macro AUROC {t['macro_auroc']:.4f} CI {t['macro_auroc_ci95']} | "
          f"macro ECE {t['macro_ece']:.4f} (uncalibrated {r['test_uncalibrated_macro_ece']:.4f})")


def make_figures(y, p, p_raw, labels, out: Path, synthetic=False, calibration="platt"):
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
    for name, pp in (("uncalibrated", p_raw), (f"{calibration}-scaled", p)):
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


if __name__ == "__main__":
    main()
