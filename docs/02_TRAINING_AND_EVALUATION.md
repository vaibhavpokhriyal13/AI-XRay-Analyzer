# Training & evaluation protocol

This is the experimental protocol for the project report. Run order matters for validity: everything in §3 is
fixed **before** the test split is scored.

## 1. Compute plan (your hardware: CPU-only laptop, 16 GB RAM)

| Task | Where | Why |
|------|-------|-----|
| Development, tests, inference, demo | Laptop (CPU) | Inference is ~8–10 s/study; the test suite runs in under a minute |
| Training / evaluation on 112k images | **Kaggle Notebooks** (free P100/T4, ~30 GPU-h/week, NIH dataset pre-mounted) | No 42 GB download; GPU needed |
| Alternative | Google Colab (T4) | Dataset must be downloaded each session; use Kaggle when possible |

Kaggle sessions are limited to 12 h. The pipeline caches pre-processed images once (`--cache-dir`), then training is
GPU-bound. Use *Save Version → Save & Run All (Commit)* so a run survives closing the browser.

## 2. Data

* NIH ChestX-ray14 — 112,120 frontal images, 30,805 patients, 14 NLP-mined labels.
* **Split:** official `test_list.txt` (patient-disjoint) → test. `train_val_list.txt` → `GroupShuffleSplit` by
  Patient ID, 87.5 % train / 12.5 % val. `assert_patient_disjoint` raises on any overlap; `split.csv` is saved with
  every run for auditability.
* **Preprocessing:** grayscale → centre-square crop → resize to 256 (cache) → random-resized-crop to 224.
* **Augmentation:** RRC (0.8–1.0), ±10° rotation, ±6 % translation, brightness/contrast ±15 %, gamma 0.85–1.15.
  **No horizontal flips** (they swap patient left/right and break laterality statements).

## 3. Model selection, calibration, thresholds (validation only)

1. Train with early stopping on **validation macro-AUROC** (patience 4). EMA weights are evaluated and saved.
2. Fit one temperature per label on validation logits (LBFGS on NLL).
3. Choose one threshold per label on calibrated validation probabilities (Youden's J).
4. Write both into the checkpoint. Only now is the test split scored, once.

## 4. Metrics reported

| Metric | Why |
|--------|-----|
| Per-label AUROC + **95 % CI (patient-clustered bootstrap, 1000×)** | Threshold-free discrimination; CI makes comparisons honest |
| Macro AUROC + CI | Literature-comparable headline |
| AUPRC | Informative under low prevalence (Hernia ≈ 0.2 %) |
| Sensitivity, specificity, PPV, NPV, F1 at frozen thresholds | Operating-point behaviour |
| ECE (15 bins), Brier, reliability diagram — before and after temperature scaling | Calibration |
| Pointing game, mean IoU, accuracy @ IoU ≥ 0.1/0.25/0.5 vs. 984 expert boxes | Localization quality of explanations |

Do **not** report accuracy as a headline: with 14 imbalanced labels it is dominated by negatives.

## 5. Suggested experiments (each = one Kaggle run)

| ID | Variable | Runs | Question |
|----|----------|------|----------|
| E1 | Initialisation | `densenet121-xrv-chex` vs `densenet121-imagenet` | Does CXR-domain pre-training help on NIH? |
| E2 | Loss | `asl` vs `bce` vs `wbce` | Does ASL help with imbalance / noisy negatives? |
| E3 | Architecture | DenseNet-121 vs ConvNeXt-T vs EfficientNetV2-S | Modern CNNs vs. the CheXNet baseline |
| E4 | Resolution | 224 vs 320 (`--img-size 320 --cache-size 352`) | Small findings (nodules) vs. compute |
| E5 | Calibration | ECE before/after temperature scaling (already in every run) | Are probabilities trustworthy? |
| E6 | Explanation method | Grad-CAM vs Grad-CAM++ (`--method`) in `neuroscan.localization` | Which localizes better? |
| E7 | Uncertainty | AUROC on cases split by ensemble σ (high vs low) using `test_predictions.npz` | Is uncertainty informative (error ↑ with σ)? |

A difference is only "better" if the bootstrap CIs (or a paired bootstrap on the same test images) support it.

## 6. External validation (optional, strongly recommended)

Score the trained model on a dataset it never saw (e.g. CheXpert-small validation set, or PadChest subset) on the
overlapping labels. A drop relative to NIH test is expected and is a genuine research finding about dataset shift.

## 7. Recording results

Copy numbers into the report **only** from `metrics.json` / `localization.json`. Keep the JSON files in git under
`weights/<run>/`. Write down: commit hash, Kaggle GPU type, run time, any deviation from this protocol.
