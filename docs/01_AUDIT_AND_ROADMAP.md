# NeuroScan AI — Technical Audit & Research Roadmap

*Audit date: 2026-12-06 · Scope: every tracked file in the repository at commit `943bded`.*

This document records what was wrong with the original binary MobileNetV2 system, why it
performed poorly, and the design of the replacement. It is written to be reused in the
project report (Chapter 1–3: problem, literature, methodology).

---

## 1. Audit of the original system

### 1.1 Integrity problems (highest severity)

| # | Location | Problem | Consequence |
|---|----------|---------|-------------|
| A1 | `frontend/pages/api/analyze.js` (built-in "Edge analyzer") | When the Python backend was unreachable, the API **generated a diagnosis from a checksum of base64 characters** (`charSum % 100`) and returned it with a "confidence" of 87–98 %. | The UI showed fabricated medical results indistinguishable from real ones. This alone disqualifies the system from any evaluation. |
| A2 | `analyze.js`, `ai-report.js` | Findings ("bilateral lower lobes consolidation", "CTR < 0.50", "costophrenic blunting") were **hard-coded strings** chosen only by the binary label. | No statement in the report was derived from the image. Cardiac size was asserted without any measurement. |
| A3 | `analyze.js` demo mode | Demo returned fixed 97.8 % / 98.4 % confidences. | Fabricated metrics surfaced in the UI. |
| A4 | `ai-report.js` | LLM (Gemini) was asked to produce "definitive" impressions, ICD-10 billing codes and treatment advice with no grounding check; fallback text said "Great news: your chest X-ray looks completely normal". | Ungrounded generative output presented as clinical fact. |
| A5 | `README.md`, `model_info` | Claimed "clinical-grade", ">95–98 % accuracy", "NIH ChestX-Ray" (the model was trained on the Kermany pediatric dataset, not NIH). | Unsupported claims; dataset mislabelled. |

### 1.2 Root causes of poor model performance

| # | Location | Problem | Effect on performance |
|---|----------|---------|-----------------------|
| M1 | `training/train_colab.py` L170–180 | **Syntax error**: `metrics=[ ... ]` is closed with `]` instead of `)`. The script cannot run as committed. | The shipped `model.h5` cannot have come from this script version — provenance unknown. |
| M2 | `train_colab.py` L118 | `val_generator = test_generator`: the **test set is used for early stopping, LR scheduling and checkpoint selection**. | Reported test numbers are optimistically biased; there is no untouched hold-out. |
| M3 | Dataset choice | Kermany/Mooney "chest-xray-pneumonia" (5,856 images): pediatric (1–5 y), single centre, official `val/` has 16 images, **no patient IDs exposed → no patient-level split**; known shortcut cues (image size/borders/text markers differ between classes). | High in-distribution accuracy that does not transfer to adult PA/AP films; models learn acquisition artefacts. |
| M4 | Task definition | Binary *Normal vs Pneumonia* forces every abnormality (effusion, cardiomegaly, mass, pneumothorax…) into one of two buckets. | Clinically meaningless output on real adult radiographs. |
| M5 | Architecture/init | MobileNetV2 with ImageNet weights at 224 px; only top 40 layers fine-tuned at lr 1e-5. | Low capacity for subtle radiographic texture; no domain (CXR) pre-training. |
| M6 | Preprocessing | 3-channel RGB resize of grayscale films (aspect ratio not preserved), no CLAHE/centre-crop, horizontal flips (destroys laterality/situs information). | Distortion, wasted capacity, and incorrect left/right semantics. |
| M7 | Metrics | Accuracy at a fixed 0.5 threshold; no AUROC CIs, no calibration, no threshold selection on validation. | Numbers not comparable to literature; no notion of reliability. |
| M8 | `verify_model.py` | "Sanity test" feeds `[0,1]` arrays to a model expecting `[-1,1]`, and checks blank images. | Does not measure anything clinically relevant. |

### 1.3 Engineering problems

* Backend: a `BaseHTTPRequestHandler` with base64-in-JSON, no validation, no schema, no
  health/readiness endpoint, model and weights committed to git (24 MB `model.h5`).
* No explainability (the "heatmap" toggle in `Viewer.jsx` was decorative), no uncertainty,
  no DICOM support, no tests, no reproducible environment, Python version mismatch
  (`.python-version` 3.11 vs. system 3.15, TensorFlow unavailable).
* README references directories that do not exist (`web/`, `cloud_inference/`).

---

## 2. Research: choosing data, architecture and methods

### 2.1 Dataset

| Dataset | Size | Labels | Patient IDs | Boxes | Access | Verdict |
|---------|------|--------|-------------|-------|--------|---------|
| **NIH ChestX-ray14** (Wang et al., CVPR 2017) | 112,120 frontal CXRs, 30,805 patients | 14 thoracic findings (NLP-mined) | ✅ | ✅ 984 boxes / 8 classes | Free; mounted directly in Kaggle notebooks | **Primary training/eval set** |
| CheXpert (Irvin et al., AAAI 2019) | 224k, 65k patients | 14 obs. with uncertainty labels | ✅ | ✗ | Registration | External validation (optional) |
| MIMIC-CXR-JPG | 377k | 14 (CheXpert labeler) | ✅ | ✗ | PhysioNet credentialing | Out of reach for a student timeline |
| VinDr-CXR | 18k, radiologist boxes | 22 local + 6 global | partial | ✅ | PhysioNet | Optional localization benchmark |
| Kermany pediatric | 5.8k | binary | ✗ | ✗ | Free | **Dropped** (see M3) |

NIH ChestX-ray14 is the only dataset that simultaneously offers (a) multi-label targets,
(b) patient IDs for a leak-free split, (c) expert bounding boxes to *quantitatively*
evaluate Grad-CAM localization, and (d) zero-download access on a free cloud GPU (Kaggle
mounts the 42 GB dataset read-only). Its labels are NLP-mined and noisy (reported
label accuracy ≈ 90 %, Oakden-Rayner 2019) — this is stated as a limitation and partly
mitigated with label-noise-robust loss choices.

### 2.2 Architecture

| Candidate | Why considered | Decision |
|-----------|----------------|----------|
| DenseNet-121 | CheXNet (Rajpurkar 2017) and most CXR literature; dense connectivity suits fine texture; **CXR-domain-pretrained weights exist** (TorchXRayVision, Cohen et al. 2022) | **Primary** (`densenet121-xrv`) |
| ConvNeXt-Tiny | Modern CNN, strong transfer, LayerNorm/GELU, 28 M params | Comparison arm (`convnext_tiny`) |
| EfficientNetV2-S | Good accuracy/FLOP at higher resolution | Comparison arm (`efficientnetv2_s`) |
| ViT/Swin | Need far more data/compute to beat CNNs on 100 k images | Not chosen (justified in report) |

**Key methodological choice — domain-adaptive initialisation without leakage.** For
training on NIH we initialise DenseNet-121 from TorchXRayVision weights trained on
*CheXpert only* (`densenet121-res224-chex`). The commonly used `-all` weights include
NIH images and would contaminate the NIH test set. The ablation "ImageNet init vs.
CheXpert init" is a ready-made experiment for the report.

### 2.3 Methods adopted

| Concern | Method |
|---------|--------|
| Leakage | Official NIH `test_list.txt` (patient-disjoint) + `GroupShuffleSplit` on Patient ID for train/val; asserted in code and unit-tested |
| Preprocessing | Single-channel, aspect-preserving centre crop, resize, optional CLAHE; one shared function used by training *and* serving |
| Augmentation | Random-resized-crop (0.8–1.0), ±10° rotation, translation, brightness/contrast/gamma; **no horizontal flip** (laterality) |
| Imbalance | Asymmetric Loss (Ridnik et al., ICCV 2021) default; weighted BCE as ablation |
| Optimisation | AdamW, layer-wise LR (backbone 0.1×), linear warm-up + cosine decay, AMP, gradient clipping, EMA of weights, 1-epoch frozen-backbone warm-up |
| Model selection | Mean validation AUROC (never the test set) |
| Calibration | Per-class temperature scaling fitted on validation; ECE + reliability diagrams |
| Thresholds | Per-class operating points chosen on validation (Youden's J), frozen before test |
| Evaluation | Per-class AUROC & AUPRC with **patient-clustered bootstrap 95 % CIs**, sensitivity/specificity/PPV/NPV/F1 at frozen thresholds, ECE, Brier |
| Explainability | Grad-CAM and Grad-CAM++ per finding, implemented from scratch (no hooks), heatmap → boxes |
| Localization metric | IoU / pointing-game hit-rate against the 984 NIH expert boxes |
| Uncertainty | (i) cross-institution model ensemble disagreement, (ii) test-time augmentation, (iii) MC-dropout for our trained head; predictive entropy; "refer to radiologist" flag |
| Anatomy | Pretrained chest anatomy segmentation (14 structures, ChestX-Det PSPNet) → lung zones, **measured cardiothoracic ratio**, heatmap→anatomical-region attribution |
| Input safety | DICOM support (MONOCHROME1 inversion, windowing, PHI never stored), image QC, anatomy-plausibility out-of-distribution gate |
| Reporting | Deterministic, template-based structured report where **every sentence carries its evidence** (probability, threshold, uncertainty, region, measurement); optional LLM rephrasing guarded by an automatic grounding check |

---

## 3. Target architecture

```
                 ┌──────────────────────── neuroscan/ (Python package) ───────────────────────┐
 DICOM/PNG/JPG → │ io.load_image → preprocess → quality gate                                 │
                 │      │                                                                     │
                 │      ├─ classifier ensemble (DenseNet-121 members) ─ TTA ─► probs ± σ      │
                 │      ├─ Grad-CAM / Grad-CAM++ (primary member) ─► heatmaps ─► boxes        │
                 │      ├─ anatomy segmentation ─► lung zones, CTR, region attribution        │
                 │      └─ report.build_report(predictions, evidence) ─► structured report    │
                 └─────────────────────────────────────────────────────────────────────────────┘
                                │ FastAPI (backend/app.py): /api/v1/analyze, /health, /model-card,
                                │ /studies (SQLite worklist)
                                ▼
                 Next.js workstation: viewer with heatmap/box/anatomy overlays, findings table with
                 uncertainty, QC panel, structured report, model card, worklist.
```

Training happens on a free cloud GPU (Kaggle P100/T4, 30 h/week) via
`notebooks/neuroscan_kaggle_train.ipynb`; the resulting checkpoint (with calibration
temperatures, thresholds and `metrics.json`) is dropped into `weights/` and picked up
automatically by the backend. Until then the platform runs with published, peer-reviewed
TorchXRayVision weights and **says so in the UI and the model card**.

---

## 4. Roadmap

| Phase | Deliverable | Status |
|-------|-------------|--------|
| 0 | Audit + research (this document) | ✅ |
| 1 | `neuroscan` package: data, transforms, models, losses, training CLI with leak-free splits | ✅ |
| 2 | Evaluation suite: bootstrap CIs, calibration, thresholds, localization | ✅ |
| 3 | XAI (Grad-CAM/++), uncertainty, anatomy/CTR, QC/OOD, grounded report | ✅ |
| 4 | FastAPI service + SQLite worklist + DICOM | ✅ |
| 5 | Next.js radiology workstation rewrite; remove all fabricated paths | ✅ |
| 6 | Kaggle notebook; tests; documentation | ✅ |
| 7 | **You**: run the Kaggle notebook, commit `weights/<run>/metrics.json`, fill the results table in the report from that file only | ⏳ requires cloud GPU |
| 8 | Optional research extensions: external validation on CheXpert-small, ImageNet-vs-CXR init ablation, ASL-vs-BCE ablation, label-noise study | ⏳ |

---

## 5. Honesty policy used throughout

* No metric appears anywhere in code, UI or docs unless it was computed by
  `neuroscan.evaluate` from a held-out split; the UI reads `metrics.json` and shows
  "not evaluated" otherwise.
* Pretrained TorchXRayVision weights are attributed, and their training data
  (which includes NIH) is disclosed so nobody evaluates them on the NIH test split.
* Every screen and report carries: *Research prototype. Not a medical device. Not
  validated for clinical use.*
