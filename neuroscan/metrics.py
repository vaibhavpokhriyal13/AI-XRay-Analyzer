"""Medical-imaging evaluation metrics for multi-label classification.

All functions take ``y`` (N, L) in {0,1} and ``p`` (N, L) probabilities. Labels with no
positives or no negatives in a split are reported as ``None`` rather than silently
dropped or set to 0.5.
"""

from __future__ import annotations

import numpy as np
from sklearn.metrics import average_precision_score, roc_auc_score, roc_curve


def _safe(fn, y, p):
    if y.min() == y.max():
        return None
    return float(fn(y, p))


def auroc(y: np.ndarray, p: np.ndarray) -> list[float | None]:
    return [_safe(roc_auc_score, y[:, j], p[:, j]) for j in range(y.shape[1])]


def auprc(y: np.ndarray, p: np.ndarray) -> list[float | None]:
    return [_safe(average_precision_score, y[:, j], p[:, j]) for j in range(y.shape[1])]


def mean_ignore_none(vals) -> float | None:
    v = [x for x in vals if x is not None]
    return float(np.mean(v)) if v else None


def bootstrap_ci(y: np.ndarray, p: np.ndarray, groups: np.ndarray | None = None, n_boot: int = 1000,
                 alpha: float = 0.05, seed: int = 0, metric=auroc) -> dict:
    """Percentile bootstrap CIs for a per-label metric and its macro mean.

    If ``groups`` (patient IDs) is given, resamples **patients** rather than images
    (cluster bootstrap), which is the correct unit when patients contribute several
    images; image-level resampling understates the variance.
    """
    rng = np.random.default_rng(seed)
    if groups is not None:
        uniq, inv = np.unique(groups, return_inverse=True)
        members = [np.flatnonzero(inv == g) for g in range(len(uniq))]
    L = y.shape[1]
    per_label = np.full((n_boot, L), np.nan)
    macro = np.full(n_boot, np.nan)
    for b in range(n_boot):
        if groups is not None:
            pick = rng.integers(0, len(members), len(members))
            idx = np.concatenate([members[g] for g in pick])
        else:
            idx = rng.integers(0, len(y), len(y))
        vals = metric(y[idx], p[idx])
        per_label[b] = [np.nan if v is None else v for v in vals]
        macro[b] = np.nanmean(per_label[b]) if not np.all(np.isnan(per_label[b])) else np.nan
    lo, hi = 100 * alpha / 2, 100 * (1 - alpha / 2)

    def ci(col):
        col = col[~np.isnan(col)]
        return [float(np.percentile(col, lo)), float(np.percentile(col, hi))] if len(col) > 10 else None

    return {"per_label": [ci(per_label[:, j]) for j in range(L)], "macro": ci(macro), "n_boot": n_boot,
            "unit": "patient" if groups is not None else "image"}


def youden_thresholds(y: np.ndarray, p: np.ndarray) -> np.ndarray:
    """Per-label threshold maximising Youden's J = sens + spec - 1 (choose on validation only)."""
    th = np.full(y.shape[1], 0.5)
    for j in range(y.shape[1]):
        if y[:, j].min() == y[:, j].max():
            continue
        fpr, tpr, t = roc_curve(y[:, j], p[:, j])
        k = int(np.argmax(tpr - fpr))
        th[j] = float(np.clip(t[k], 1e-4, 1 - 1e-4))
    return th


def operating_point_metrics(y: np.ndarray, p: np.ndarray, thresholds: np.ndarray) -> list[dict]:
    out = []
    for j in range(y.shape[1]):
        pred = p[:, j] >= thresholds[j]
        t = y[:, j].astype(bool)
        tp, fp = int((pred & t).sum()), int((pred & ~t).sum())
        fn, tn = int((~pred & t).sum()), int((~pred & ~t).sum())

        def div(a, b):
            return float(a / b) if b else None

        sens, ppv = div(tp, tp + fn), div(tp, tp + fp)
        out.append({
            "threshold": float(thresholds[j]), "tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "sensitivity": sens, "specificity": div(tn, tn + fp), "ppv": ppv, "npv": div(tn, tn + fn),
            "f1": div(2 * sens * ppv, sens + ppv) if sens is not None and ppv is not None and (sens + ppv) else None,
        })
    return out


def expected_calibration_error(y: np.ndarray, p: np.ndarray, n_bins: int = 15) -> list[float | None]:
    """Per-label ECE with equal-width bins."""
    out = []
    edges = np.linspace(0, 1, n_bins + 1)
    for j in range(y.shape[1]):
        if y[:, j].min() == y[:, j].max():
            out.append(None)
            continue
        b = np.clip(np.digitize(p[:, j], edges[1:-1]), 0, n_bins - 1)
        ece = 0.0
        for k in range(n_bins):
            m = b == k
            if m.any():
                ece += m.mean() * abs(p[m, j].mean() - y[m, j].mean())
        out.append(float(ece))
    return out


def brier(y: np.ndarray, p: np.ndarray) -> list[float]:
    return [float(np.mean((p[:, j] - y[:, j]) ** 2)) for j in range(y.shape[1])]


def reliability_curve(y: np.ndarray, p: np.ndarray, n_bins: int = 10) -> dict:
    """Pooled (all labels) reliability diagram data."""
    yf, pf = y.ravel(), p.ravel()
    edges = np.linspace(0, 1, n_bins + 1)
    b = np.clip(np.digitize(pf, edges[1:-1]), 0, n_bins - 1)
    conf, acc, cnt = [], [], []
    for k in range(n_bins):
        m = b == k
        conf.append(float(pf[m].mean()) if m.any() else None)
        acc.append(float(yf[m].mean()) if m.any() else None)
        cnt.append(int(m.sum()))
    return {"bin_confidence": conf, "bin_frequency": acc, "bin_count": cnt}


def fit_temperature(logits: np.ndarray, y: np.ndarray, iters: int = 200) -> np.ndarray:
    """Per-label temperature scaling (Guo et al., 2017) by minimising validation NLL."""
    import torch

    z = torch.as_tensor(logits, dtype=torch.float64)
    t = torch.as_tensor(y, dtype=torch.float64)
    log_T = torch.zeros(z.shape[1], dtype=torch.float64, requires_grad=True)
    opt = torch.optim.LBFGS([log_T], lr=0.1, max_iter=iters, line_search_fn="strong_wolfe")

    def closure():
        opt.zero_grad()
        loss = torch.nn.functional.binary_cross_entropy_with_logits(z / log_T.exp(), t)
        loss.backward()
        return loss

    opt.step(closure)
    return log_T.detach().exp().clamp(0.05, 20).numpy()


def fit_platt(logits: np.ndarray, y: np.ndarray, iters: int = 300, l2: float = 1e-4) -> tuple[np.ndarray, np.ndarray]:
    """Per-label Platt scaling p = sigmoid(a·z + b) by minimising validation NLL.

    Unlike temperature scaling (b = 0) this can correct a systematic *shift* of the
    logits — e.g. the upward bias that Asymmetric Loss introduces by discounting easy
    negatives. Returns (a, b); a is constrained positive so ranking (AUROC) is unchanged.
    """
    import torch

    z = torch.as_tensor(logits, dtype=torch.float64)
    t = torch.as_tensor(y, dtype=torch.float64)
    log_a = torch.zeros(z.shape[1], dtype=torch.float64, requires_grad=True)
    b = torch.zeros(z.shape[1], dtype=torch.float64, requires_grad=True)
    opt = torch.optim.LBFGS([log_a, b], lr=0.1, max_iter=iters, line_search_fn="strong_wolfe")

    def closure():
        opt.zero_grad()
        loss = torch.nn.functional.binary_cross_entropy_with_logits(z * log_a.exp() + b, t)
        loss = loss + l2 * (log_a.pow(2).sum() + b.pow(2).sum())
        loss.backward()
        return loss

    opt.step(closure)
    return log_a.detach().exp().clamp(1e-3, 1e3).numpy(), b.detach().numpy()


def full_report(y: np.ndarray, p: np.ndarray, labels: list[str], thresholds: np.ndarray,
                groups: np.ndarray | None = None, n_boot: int = 1000) -> dict:
    """Everything the project report needs for one split, as a JSON-serialisable dict."""
    au, ap = auroc(y, p), auprc(y, p)
    ci = bootstrap_ci(y, p, groups, n_boot=n_boot) if n_boot else None
    ops = operating_point_metrics(y, p, thresholds)
    ece, br = expected_calibration_error(y, p), brier(y, p)
    per_label = {}
    for j, lbl in enumerate(labels):
        per_label[lbl] = {"n_pos": int(y[:, j].sum()), "n": int(len(y)), "auroc": au[j],
                          "auroc_ci95": ci["per_label"][j] if ci else None, "auprc": ap[j],
                          "prevalence": float(y[:, j].mean()), "ece": ece[j], "brier": br[j], **ops[j]}
    return {
        "n_images": int(len(y)),
        "n_patients": int(len(np.unique(groups))) if groups is not None else None,
        "macro_auroc": mean_ignore_none(au),
        "macro_auroc_ci95": ci["macro"] if ci else None,
        "macro_auprc": mean_ignore_none(ap),
        "macro_ece": mean_ignore_none(ece),
        "bootstrap": {"n_boot": n_boot, "unit": ci["unit"]} if ci else None,
        "per_label": per_label,
        "reliability": reliability_curve(y, p),
    }
