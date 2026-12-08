"""Selective prediction: does the model know when it is likely to be wrong?

For each finding, every test image gets a *confidence margin*: the distance of its
calibrated probability from the validation-chosen threshold, on the operating-point-
normalised scale the app uses (threshold → 0.5), so ``margin = |s − 0.5|`` ∈ [0, 0.5].

Two questions, both answered on the held-out test set:

1. **Error detection** — AUROC of ``−margin`` for predicting a misclassification at the
   operating threshold (0.5 = margin carries no information about errors).
2. **Risk–coverage** — if the lowest-margin images are deferred to a human reader, how do
   balanced accuracy and error rate change on the images the model keeps?

This uses the trained model's own scores only (``test_predictions.npz``). It is *not* the
ensemble-σ analysis, which needs all ensemble members run over the test images.

    python -m neuroscan.selective --run weights/dn121_chex_bce_224_ft
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from sklearn.metrics import roc_auc_score

COVERAGES = (1.0, 0.9, 0.8, 0.7, 0.5)


def op_norm(p: np.ndarray, thr: np.ndarray) -> np.ndarray:
    thr = np.clip(thr, 1e-4, 1 - 1e-4)
    return np.where(p < thr, p / (2 * thr), 1 - (1 - p) / (2 * (1 - thr)))


def _balanced_acc(y: np.ndarray, pred: np.ndarray) -> float | None:
    pos, neg = y == 1, y == 0
    if not pos.any() or not neg.any():
        return None
    return float((pred[pos].mean() + (~pred[neg]).mean()) / 2)


def analyse(y: np.ndarray, p: np.ndarray, thr: np.ndarray, labels: list[str],
            coverages=COVERAGES) -> dict:
    s = op_norm(p, thr)
    margin = np.abs(s - 0.5)
    pred = s >= 0.5
    per_label = {}
    for j, lbl in enumerate(labels):
        yj, mj, pj = y[:, j].astype(int), margin[:, j], pred[:, j]
        err = (pj != (yj == 1)).astype(int)
        order = np.argsort(-mj, kind="stable")  # most confident first
        rc = []
        for c in coverages:
            keep = order[: max(1, int(round(c * len(order))))]
            rc.append({"coverage": c, "n_kept": int(len(keep)), "n_pos_kept": int(yj[keep].sum()),
                       "error_rate": float(err[keep].mean()), "balanced_accuracy": _balanced_acc(yj[keep], pj[keep])})
        per_label[lbl] = {
            "n": int(len(yj)), "n_pos": int(yj.sum()), "error_rate": float(err.mean()),
            "error_detection_auroc": float(roc_auc_score(err, -mj)) if 0 < err.sum() < len(err) else None,
            "risk_coverage": rc,
        }
    ed = [v["error_detection_auroc"] for v in per_label.values() if v["error_detection_auroc"] is not None]
    macro_rc = []
    for k, c in enumerate(coverages):
        ba = [v["risk_coverage"][k]["balanced_accuracy"] for v in per_label.values()]
        ba = [b for b in ba if b is not None]
        macro_rc.append({"coverage": c,
                         "error_rate": float(np.mean([v["risk_coverage"][k]["error_rate"] for v in per_label.values()])),
                         "balanced_accuracy": float(np.mean(ba)) if ba else None})
    return {"macro_error_detection_auroc": float(np.mean(ed)) if ed else None,
            "macro_risk_coverage": macro_rc, "per_label": per_label}


def plot(result: dict, path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    cov = [r["coverage"] for r in result["macro_risk_coverage"]]
    fig, ax = plt.subplots(figsize=(5.5, 4))
    ax.plot(cov, [r["balanced_accuracy"] for r in result["macro_risk_coverage"]], "o-", color="#2a6fdb", lw=2,
            label="macro")
    for lbl, v in result["per_label"].items():
        ax.plot(cov, [r["balanced_accuracy"] for r in v["risk_coverage"]], "-", color="#999", lw=0.8, alpha=0.6)
    ax.invert_xaxis()
    ax.set_xlabel("coverage (fraction of images the model decides; rest deferred)")
    ax.set_ylabel("balanced accuracy on kept images")
    ax.set_title("Selective prediction by confidence margin (test set)")
    ax.grid(alpha=0.3)
    ax.legend(["macro", "individual findings"])
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def main(argv=None) -> dict:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--run", required=True, help="run folder containing metrics.json and test_predictions.npz")
    args = ap.parse_args(argv)
    run = Path(args.run)
    m = json.loads((run / "metrics.json").read_text())
    d = np.load(run / "test_predictions.npz")
    labels = m["model"]["labels"]
    thr = np.array([m["calibration"]["thresholds"][l] for l in labels])
    result = {"created_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "run": run.name,
              "source": "test_predictions.npz (trained model only; not the ensemble)",
              "thresholds": "validation-fitted (from metrics.json)", **analyse(d["y"], d["p"], thr, labels)}
    (run / "selective_prediction.json").write_text(json.dumps(result, indent=2))
    plot(result, run / "selective_prediction.png")
    print(f"[selective] macro error-detection AUROC {result['macro_error_detection_auroc']:.3f}")
    for r in result["macro_risk_coverage"]:
        print(f"  coverage {r['coverage']:.0%}: error {r['error_rate']:.3f}  balanced acc {r['balanced_accuracy']:.3f}")
    return result


if __name__ == "__main__":
    main()
