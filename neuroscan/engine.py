"""Inference engine: QC → anatomy → ensemble+TTA(+MC-dropout) → Grad-CAM → report.

Scores: each member's probabilities are mapped to a common *operating-point-normalised*
scale where 0.5 equals that member's operating threshold (the same convention as
TorchXRayVision's ``op_norm``). This makes members with different thresholds averageable
and gives the UI one consistent decision boundary.

Uncertainty: the spread of scores across ensemble members × test-time augmentations
(× MC-dropout samples for our own model). A finding is *indeterminate* when the
interval ``mean ± z·σ`` contains the operating point.
"""

from __future__ import annotations

import base64
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F

from . import DISCLAIMER, __version__
from .anatomy import AnatomySegmenter, analyse_anatomy, attribute_regions, mask_contours
from .imaging import load_image, preprocess, to_png_bytes
from .labels import display_name, system_of
from .models import ClassifierAdapter, NeuroScanNet, XRVDenseNetAdapter, load_checkpoint
from .quality import anatomy_checks, image_checks, summarise
from .report import build_report
from .xai import cam_to_boxes, cam_to_rgba_png, class_activation_maps


@dataclass
class EngineConfig:
    weights_dir: str = os.environ.get("NEUROSCAN_WEIGHTS_DIR", str(Path(__file__).resolve().parents[1] / "weights"))
    xrv_members: list[str] = field(default_factory=lambda: [
        m for m in os.environ.get("NEUROSCAN_XRV_MEMBERS", "all,nih,chex,pc,mimic_ch").split(",")
        if m and m.strip().lower() != "none"])  # "none" = no pretrained members (hosts can't always set "")
    tta: int = int(os.environ.get("NEUROSCAN_TTA", "4"))
    mc_samples: int = int(os.environ.get("NEUROSCAN_MC_SAMPLES", "8"))
    z: float = float(os.environ.get("NEUROSCAN_Z", "1.0"))
    # Interval straddling 0.5 makes a finding "indeterminate" only if its mean score is
    # within this margin of the operating point; lower means are negative + "disagreement".
    borderline_margin: float = float(os.environ.get("NEUROSCAN_MARGIN", "0.08"))
    cam_method: str = os.environ.get("NEUROSCAN_CAM", "gradcam++")
    segmentation: bool = os.environ.get("NEUROSCAN_SEGMENTATION", "1") == "1"
    display_size: int = 512
    # A trained model's probability is shown as "calibrated" only for labels whose held-out
    # expected calibration error (from the run's metrics.json) is at most this.
    max_ece: float = float(os.environ.get("NEUROSCAN_MAX_ECE", "0.10"))
    # ECE is near zero for very rare labels whatever the model does, so it only certifies
    # calibration when the test set has at least this many positives for the label.
    min_ece_positives: int = int(os.environ.get("NEUROSCAN_MIN_ECE_POS", "100"))
    threads: int = int(os.environ.get("NEUROSCAN_THREADS", "0"))
    # Which trained run in weights/ to load (folder name). Empty = the run with the highest
    # *validation* macro AUROC, so the choice never looks at test results.
    run: str = os.environ.get("NEUROSCAN_RUN", "")


def select_trained_run(weights_dir: str | Path, requested: str = "") -> tuple[str | None, str]:
    """Pick one trained run folder (``<run>/best.pt``) and say why.

    Only one trained run is loaded: older runs are superseded experiments, and averaging a
    weaker, differently-calibrated model into the ensemble would blur the uncertainty signal.
    """
    wdir = Path(weights_dir)
    runs = sorted(p.parent.name for p in wdir.glob("*/best.pt"))
    if not runs:
        return None, "no trained run in weights/"
    if requested:
        if requested not in runs:
            raise RuntimeError(f"NEUROSCAN_RUN={requested!r} not found; available: {runs}")
        return requested, "set by NEUROSCAN_RUN"
    scored = []
    for r in runs:
        try:
            m = json.loads((wdir / r / "metrics.json").read_text())
            v = None if m.get("synthetic_smoke_test") else m.get("validation", {}).get("macro_auroc")
        except (OSError, ValueError, AttributeError):
            v = None
        scored.append((v if v is not None else -1.0, r))
    best_val, best = max(scored)
    if best_val < 0:
        return runs[-1], "no validation metrics found; using the last run alphabetically"
    return best, f"highest validation macro AUROC ({best_val:.3f}) among {len(runs)} run(s)"


def op_normalize(p: torch.Tensor, thr: torch.Tensor) -> torch.Tensor:
    """Piecewise-linear map with thr → 0.5, monotone, keeps [0,1]."""
    thr = thr.to(p.device).clamp(1e-4, 1 - 1e-4)
    return torch.where(p < thr, p / (2 * thr), 1 - (1 - p) / (2 * (1 - thr)))


def _tta_batch(x: torch.Tensor, n: int) -> torch.Tensor:
    """Deterministic, label-preserving test-time augmentations of a (1,1,S,S) image."""
    S = x.shape[-1]
    variants = [x]
    if n > 1:  # slight zoom-in
        c = int(S * 0.94)
        o = (S - c) // 2
        variants.append(F.interpolate(x[..., o:o + c, o:o + c], size=S, mode="bilinear", align_corners=False))
    for deg in (4.0, -4.0)[: max(0, n - 2)]:
        th = torch.tensor(np.deg2rad(deg), dtype=torch.float32)
        rot = torch.tensor([[torch.cos(th), -torch.sin(th), 0], [torch.sin(th), torch.cos(th), 0]])[None]
        grid = F.affine_grid(rot, x.shape, align_corners=False)
        variants.append(F.grid_sample(x, grid, padding_mode="border", align_corners=False))
    if n > 4:
        variants.append(x.clamp(0, 1) ** 0.9)
    if n > 5:
        variants.append(x.clamp(0, 1) ** 1.1)
    return torch.cat(variants[:n], 0)


class Engine:
    def __init__(self, cfg: EngineConfig | None = None):
        self.cfg = cfg or EngineConfig()
        if self.cfg.threads:
            torch.set_num_threads(self.cfg.threads)
        t0 = time.time()
        self.members: list[ClassifierAdapter] = []
        wdir = Path(self.cfg.weights_dir)
        self.selected_run, self.run_selection = select_trained_run(wdir, self.cfg.run)
        runs = [wdir / self.selected_run / "best.pt"] if self.selected_run else []
        for ckpt in runs + sorted(wdir.glob("*.pt")):
            try:
                model = load_checkpoint(ckpt)
                self._attach_calibration_quality(model, ckpt.parent / "metrics.json")
                self.members.append(model)
            except Exception as e:  # a bad file must not take the service down
                print(f"[engine] skipping {ckpt}: {e}")
        for key in self.cfg.xrv_members:
            self.members.append(XRVDenseNetAdapter(key))
        if not self.members:
            raise RuntimeError("No classifier members configured")
        self.primary = self.members[0]
        self.segmenter = AnatomySegmenter() if self.cfg.segmentation else None

        # Label universe: primary's valid labels first, then any extra labels other members cover.
        seen, self.labels = set(), []
        for m in self.members:
            for lbl, ok in zip(m.labels, m.valid_mask.tolist()):
                if ok and lbl and lbl not in seen:
                    seen.add(lbl)
                    self.labels.append(lbl)
        self.load_seconds = time.time() - t0

    def _attach_calibration_quality(self, model: NeuroScanNet, metrics_path: Path) -> None:
        """Read the run's own held-out ECE so the UI never presents an uncalibrated
        number as a probability."""
        model.calibration_quality, model.calibration_summary = {}, None
        if not metrics_path.exists():
            return
        m = json.loads(metrics_path.read_text(encoding="utf-8"))
        if m.get("synthetic_smoke_test"):
            return
        per = m.get("test", {}).get("per_label", {})
        model.calibration_quality = {k: v.get("ece") for k, v in per.items()
                                     if v.get("ece") is not None and v.get("n_pos", 0) >= self.cfg.min_ece_positives}
        ok = [k for k, v in model.calibration_quality.items() if v <= self.cfg.max_ece]
        model.calibration_summary = {
            "method": m.get("calibration", {}).get("method", "temperature"),
            "test_macro_ece": m.get("test", {}).get("macro_ece"),
            "labels_within_max_ece": ok, "max_ece": self.cfg.max_ece, "min_positives": self.cfg.min_ece_positives,
        }

    # ───────────────────────────────────── model card ─────────────────────────────────────
    def info(self) -> dict:
        members = []
        for m in self.members:
            members.append({"name": m.name, "description": m.description,
                            "labels": [l for l, ok in zip(m.labels, m.valid_mask.tolist()) if ok and l],
                            "input_size": m.input_size, "provenance": m.provenance,
                            "calibrated": isinstance(m, NeuroScanNet),
                            "calibration": getattr(m, "calibration_summary", None)})
        primary_is_ours = isinstance(self.primary, NeuroScanNet)
        return {
            "version": __version__,
            "primary": self.primary.name,
            "primary_trained_by_this_project": primary_is_ours,
            "trained_run": {"name": self.selected_run, "reason": self.run_selection},
            "members": members,
            "labels": self.labels,
            "uncertainty": {"method": " × ".join((["ensemble"] if len(self.members) > 1 else [])
                                                 + ["test-time augmentation"] + (["MC-dropout"] if primary_is_ours else [])),
                            "tta": self.cfg.tta, "mc_samples": self.cfg.mc_samples if primary_is_ours else 0,
                            "interval": f"mean ± {self.cfg.z}σ; indeterminate if it contains 0.5 and "
                                        f"|mean − 0.5| ≤ {self.cfg.borderline_margin}"},
            "explainability": {"method": self.cfg.cam_method, "computed_on": self.primary.name},
            "segmentation": "ChestX-Det PSPNet (TorchXRayVision)" if self.segmenter else None,
            "summary": (f"{self.primary.name} + {len(self.members) - 1} ensemble member(s)"),
            "disclaimer": DISCLAIMER,
        }

    # ───────────────────────────────────── inference ─────────────────────────────────────
    @torch.no_grad()
    def _member_scores(self, m: ClassifierAdapter, x512: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor | None]:
        x = F.interpolate(x512, size=m.input_size, mode="bilinear", antialias=True, align_corners=False)
        xb = _tta_batch(x, self.cfg.tta)
        thr = m.thresholds
        scores = op_normalize(m.logits_to_probs(m(xb)), thr)
        calibrated = None
        if isinstance(m, NeuroScanNet):
            calibrated = m.logits_to_probs(m(x))[0]
            if self.cfg.mc_samples > 0:
                mc = torch.cat([m.logits_to_probs(m(x, mc=True)) for _ in range(self.cfg.mc_samples)])
                scores = torch.cat([scores, op_normalize(mc, thr)])
        return scores, calibrated

    def analyze(self, data: bytes, force: bool = False, include_heatmaps: bool = True) -> dict:
        timings = {}
        t = time.time()
        img = load_image(data)
        disp = preprocess(img.array, self.cfg.display_size)
        timings["load_ms"] = (time.time() - t) * 1000

        t = time.time()
        anatomy, contours = None, {}
        if self.segmenter is not None:
            masks = self.segmenter.segment(disp)
            anatomy = analyse_anatomy(masks)
            contours = mask_contours(masks)
        timings["segmentation_ms"] = (time.time() - t) * 1000

        qc = summarise(image_checks(img) + anatomy_checks(anatomy))
        base = {
            "image": {"png_base64": base64.b64encode(to_png_bytes(disp)).decode(), "size": self.cfg.display_size,
                      "original_shape": list(img.array.shape), "format": img.source_format,
                      "dicom": {k: v for k, v in img.metadata.items() if k[0].isupper()}},
            "quality": qc,
            "anatomy": {"contours": contours,
                        "measurements": (anatomy or {}).get("measurements", {}),
                        "checks": {k: v for k, v in (anatomy or {}).get("checks", {}).items()}},
            "model": self.info(),
        }
        if qc["blocking"] and not force:
            base.update({"status": "rejected", "findings": [], "heatmaps": {}, "report": None, "timings_ms": timings,
                         "message": "Image failed quality/out-of-distribution checks: " + ", ".join(qc["blocking"])
                                    + ". Analysis withheld. Resubmit with force=true to override (research use)."})
            return base

        t = time.time()
        x512 = torch.from_numpy(disp)[None, None]
        per_label: dict[str, list[torch.Tensor]] = {l: [] for l in self.labels}
        member_means: dict[str, dict[str, float]] = {l: {} for l in self.labels}
        calibrated: dict[str, float] = {}
        for m in self.members:
            scores, cal = self._member_scores(m, x512)
            valid = m.valid_mask.tolist()
            for j, lbl in enumerate(m.labels):
                if lbl in per_label and valid[j]:
                    per_label[lbl].append(scores[:, j])
                    member_means[lbl][m.name] = float(scores[:, j].mean())
                    if cal is not None and m is self.primary:
                        ece = getattr(m, "calibration_quality", {}).get(lbl)
                        if ece is not None and ece <= self.cfg.max_ece:  # only show proven-calibrated p
                            calibrated[lbl] = float(cal[j])
        timings["classification_ms"] = (time.time() - t) * 1000

        t = time.time()
        p_labels = [l for l, ok in zip(self.primary.labels, self.primary.valid_mask.tolist()) if ok and l]
        idx = [self.primary.labels.index(l) for l in p_labels]
        xp = F.interpolate(x512, size=self.primary.input_size, mode="bilinear", antialias=True, align_corners=False)
        with torch.enable_grad():
            cams = class_activation_maps(self.primary, xp, idx, method=self.cfg.cam_method,
                                         out_size=self.cfg.display_size)
        timings["explainability_ms"] = (time.time() - t) * 1000

        findings, heatmaps = [], {}
        for lbl in self.labels:
            s = torch.cat(per_label[lbl]).float()
            mean, std = float(s.mean()), float(s.std(unbiased=False)) if len(s) > 1 else 0.0
            lo, hi = max(0.0, mean - self.cfg.z * std), min(1.0, mean + self.cfg.z * std)
            if lo > 0.5:
                status = "positive"
            elif hi < 0.5 or mean < 0.5 - self.cfg.borderline_margin:
                status = "negative"
            else:
                status = "indeterminate"
            disagreement = status == "negative" and hi >= 0.5
            p = min(max(mean, 1e-6), 1 - 1e-6)
            f = {"label": lbl, "display": display_name(lbl), "system": system_of(lbl), "score": mean, "std": std,
                 "interval": [lo, hi], "status": status, "n_samples": int(len(s)), "disagreement": disagreement,
                 "entropy": float(-(p * np.log2(p) + (1 - p) * np.log2(1 - p))),
                 "member_scores": member_means[lbl], "calibrated_probability": calibrated.get(lbl),
                 "regions": [], "boxes": [], "has_heatmap": False}
            if lbl in p_labels:
                cam = cams[self.primary.labels.index(lbl)]["map"]
                f["regions"] = attribute_regions(cam, anatomy) if anatomy else []
                f["boxes"] = cam_to_boxes(cam) if status != "negative" else []
                f["has_heatmap"] = True
                if include_heatmaps:
                    heatmaps[lbl] = cam_to_rgba_png(cam)
            findings.append(f)
        findings.sort(key=lambda f: -f["score"])

        t = time.time()
        report = build_report(findings, qc, anatomy, base["model"], img.metadata)
        timings["report_ms"] = (time.time() - t) * 1000

        n_ind = sum(f["status"] == "indeterminate" for f in findings)
        base.update({
            "status": "ok" if not qc["blocking"] else "forced",
            "findings": findings,
            "heatmaps": heatmaps,
            "uncertainty": {"indeterminate_count": n_ind,
                            "mean_std": float(np.mean([f["std"] for f in findings])),
                            "refer_to_radiologist": bool(n_ind or qc["overall"] != "pass"
                                                         or report["triage"]["level"] in ("urgent", "abnormal"))},
            "triage": report["triage"],
            "report": report,
            "timings_ms": {k: round(v, 1) for k, v in timings.items()},
        })
        return base
