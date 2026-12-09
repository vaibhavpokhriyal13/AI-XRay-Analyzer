# NeuroScan AI: Project Summary

**What it is:** a research prototype for multi-label chest X-ray analysis. It covers 14 NIH ChestX-ray14 findings and shows uncertainty, heatmaps, grounded reports and radiologist review alongside each result.

> **Not a medical device.** This is not a clinically validated diagnostic tool and must not be used for patient care. Every metric below comes from the scripts' own output files (`weights/<run>/metrics.json` and related files). None were typed by hand. The full tables are in [04_RESULTS.md](04_RESULTS.md).

## Live deployment

| Part | Where | Notes |
|---|---|---|
| Frontend | https://ai-xray-analyser.vercel.app/ | Next.js on Vercel. The backend URL is set in `frontend/.env.production`. |
| Backend | https://ai-xray-analyzer-1.onrender.com | FastAPI on Render's free plan. Uses slim mode: our trained model only (`NEUROSCAN_XRV_MEMBERS=none`). |
| Model weights | GitHub Release `model-run2` | Downloaded at build time by `neuroscan/fetch_weights.py` and checked against a SHA-256 hash. |
| Source | github.com/vaibhavpokhriyal13/AI-XRay-Analyzer | Branch `main` |

## System overview

- **Model:** DenseNet-121 at 224 px, started from TorchXRayVision weights trained on CheXpert only. Those weights never saw NIH images, so testing on NIH is fair. Fine-tuned on NIH ChestX-ray14 with Kaggle GPUs.
- **Data split:** grouped by patient, so no patient appears in two sets. The test set is the official NIH test list.

  | Set | Images | Patients |
  |---|---:|---:|
  | Train | 75,828 | 24,507 |
  | Validation | 10,696 | 3,501 |
  | Test | 25,596 | 2,797 |
- **Calibration and thresholds:** fitted on the validation set only. The test set is used once, for the final report.
- **Uncertainty:** test-time augmentation and MC-dropout. Results with high uncertainty are marked "indeterminate" or "refer to radiologist".
- **Explainability:** Grad-CAM++ heatmaps, with the share of attention falling in each lung region.
- **Reports:** every sentence links back to the finding it came from. No clinical claim is made beyond the model's output.
- **Human-in-the-loop:** radiologists agree, disagree or mark unsure on each finding. The model card summarises those votes.
- **Run selection:** `select_trained_run` picks the run with the highest validation macro AUROC. It is never picked by test score.

## Results (held-out test set, 25,596 images)

| | Run 1 `dn121_chex_asl_224` | Run 2 `dn121_chex_bce_224_ft` (deployed) |
|---|---|---|
| Loss | Asymmetric loss | Binary cross-entropy |
| Training | 12 epochs, 1 epoch frozen, backbone lr 3e-5 | 20 epochs, lr 1e-4 for the whole network |
| Calibration | Temperature scaling | Platt scaling |
| Validation macro AUROC | 0.772 | 0.803 |
| **Test macro AUROC (95% CI)** | **0.730 (0.721–0.739)** | **0.764 (0.756–0.772)** |
| Test macro ECE (calibrated) | 0.304 | 0.012 |
| Grad-CAM++ pointing game (984 NIH boxes) | 0.236 | 0.306 |

- **Run 2 is better.** Every finding improved, and the macro confidence intervals do not overlap.
- **Selective prediction:** the model defers its least confident images to a human, and accuracy goes up on the images it keeps. The table is in `selective_prediction.json`.
- **Bootstrap:** 1,000 resamples, drawn by patient.

## Frontend redesign (December 2026)

The frontend was redesigned with the Hallmark design skill.

- **Look:** a light, soft "paper" theme with rounded panels and readable type; the X-ray sits on its own dark rounded plate so it stays easy to read.
- **Colour meaning:** cool tones mark model output; amber marks anything from the radiologist.
- **Fonts:** Host Grotesk for text, Atkinson Hyperlegible Mono for numbers.
- **Signature element:** a panel showing the selected finding's model score and interval next to the radiologist's latest verdict.
- **Layout and printing:** the worklist is a table of studies, the model card puts its key numbers in one row, it adapts to narrow screens, and printed reports come out black on white.
- **Accessibility:** proper buttons, tabs, labels and status announcements for screen readers.
- **Hallmark slop check:**
  - Before: 70 fails, 34 pattern warnings.
  - After: 1 fail, 0 warnings. The remaining fail is a false positive, because the check doesn't see Next.js's `<Html>` tag. In the browser, the page doesn't scroll sideways.

## Engineering

- **Tests:** 34 tests pass (`pytest`). They cover run selection, selective prediction and weight download/verification, among others.
- **Weight download:** the SHA-256 hash is required. The zip is checked before extraction, and paths that try to escape the target folder are rejected.
- **Deployment fixes:**
  - Render's Root Directory must be empty, not `backend`.
  - Vercel's `NEXT_PUBLIC_` variables are set at build time, through `.env.production`.

## Known limitations

- Performance is research-grade (macro AUROC 0.76). Weak findings include Nodule, Pneumonia and Infiltration.
- NIH labels were mined from radiology reports by text processing, so some labels are wrong.
- Heatmap localization is weak for small findings. Nodule's pointing game score is close to 0.
- Run 1's test predictions were not saved, so per-finding run comparisons use confidence intervals, not a paired bootstrap.
- Render's free plan runs only the slim setup (one model, no segmentation), and the first request after it sleeps is slow.
- The model was evaluated only on NIH test images. There has been no external-dataset, prospective or clinical validation.

## Commit history

| Commit | Change |
|---|---|
| `17dde6f` | NeuroScan v2: multi-label CXR analysis with XAI, uncertainty and grounded reports |
| `91d3434` | Run 1 results; calibration fix; evaluate-only CLI |
| `8019a44` | Run 2 results; run selection by validation AUROC; selective-prediction analysis |
| `396d008` | Model hosted on GitHub Releases, downloaded and verified at Render build |
| `ef359c3` | Frontend production backend URL |
| `3f85b9a` | Model card wording: single-model uncertainty is not an ensemble |
| `90f8830` | Frontend redesign (console theme) |
