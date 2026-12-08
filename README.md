# NeuroScan AI v2 — Explainable, Uncertainty-Aware Chest Radiograph Intelligence

> **Research prototype — not a medical device.** Not cleared or validated for clinical use. All outputs are model
> estimates that must be reviewed by a qualified radiologist.

NeuroScan AI detects **14–18 thoracic findings** on frontal chest X-rays (multi-label), explains each prediction
with **Grad-CAM++ mapped onto segmented anatomy**, quantifies **uncertainty** with a cross-institution model
ensemble, **measures the cardiothoracic ratio**, refuses inputs that are not chest radiographs, and renders a
**structured report in which every sentence links to its evidence**. A radiologist-feedback loop records
agreement per finding. Training runs on a free Kaggle GPU with a **leak-free, patient-level** NIH ChestX-ray14
protocol and produces bootstrap-CI metrics that the UI displays verbatim.

Why v2 exists — the v1 audit (syntax-broken training script, test set used for model selection, a backend that
*fabricated diagnoses from a checksum of the image bytes* when offline) is documented in
[docs/01_AUDIT_AND_ROADMAP.md](docs/01_AUDIT_AND_ROADMAP.md).

---

## Pipeline

```
DICOM / PNG / JPEG
  │  neuroscan.imaging      decode (MONOCHROME1, VOI window), centre crop, resize — one function for train & serve
  ▼
  │  neuroscan.quality      resolution, grayscale, contrast, saturation, DICOM modality / view position
  │  neuroscan.anatomy      ChestX-Det PSPNet → lungs, heart, mediastinum → anatomy-plausibility OOD gate,
  │                         6 lung zones, cardiothoracic ratio, laterality check
  ▼                         (fails → analysis withheld)
  │  neuroscan.engine       ensemble of DenseNet-121 members × test-time augmentation (× MC-dropout)
  │                         → operating-point-normalised score, σ, interval, entropy, status
  │  neuroscan.xai          Grad-CAM++ (hook-free, head-only backward) → heatmap, boxes, zone attribution
  ▼
  │  neuroscan.report       deterministic structured report + triage (urgent / abnormal / review / none)
  ▼
FastAPI (backend/app.py) ── SQLite worklist + radiologist reviews ── Next.js workstation (frontend/)
```

| Feature | Where | Notes |
|---------|-------|-------|
| Multi-label classification (NIH-14 + 4) | `neuroscan/models.py`, `engine.py` | uniform adapter API for pretrained and project-trained models |
| Uncertainty | `engine.py` | spread across 5 institution-specific models × 4 TTA views; "indeterminate" when the interval straddles the operating point |
| Explainability | `xai.py` | Grad-CAM / Grad-CAM++ for every label in ~0.3 s on CPU |
| Anatomical localisation | `anatomy.py` | heatmap mass per lung zone / cardiac silhouette; CTR calipers in the viewer |
| Classifier ↔ measurement cross-check | `report.py` | flags cardiomegaly score vs. measured CTR discordance |
| OOD / quality gate | `quality.py` | colour photos and non-chest images are rejected before classification |
| Grounded report | `report.py` | template-rendered; each statement carries `evidence` (scores, interval, regions, measurement) |
| LLM plain-language summary (optional) | `frontend/pages/api/narrative.js`, `lib/grounding.js` | LLM sees only structured facts; output is machine-checked for unsupported findings / treatment advice |
| Human-in-the-loop | `backend/app.py` `/review`, `/feedback/summary` | per-label radiologist agreement |
| DICOM | `imaging.py` | non-identifying tags only |
| Training | `train.py`, `data.py`, `losses.py` | patient-level split, memmap cache, ASL, AMP, EMA, warm-up+cosine, early stop on val |
| Evaluation | `evaluate.py`, `metrics.py`, `localization.py` | AUROC/AUPRC with patient-clustered bootstrap CIs, Youden thresholds, temperature scaling, ECE, pointing game / IoU |

---

## Quick start (Windows, CPU only)

Requirements: Python 3.11, Node 18+. About 1.5 GB disk for PyTorch + ~250 MB pretrained weights (downloaded on
first start into `%USERPROFILE%\.torchxrayvision`).

```powershell
py -3.11 -m venv .venv   # or: uv venv .venv --python 3.11
.venv\Scripts\pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
.venv\Scripts\pip install -r requirements-train.txt
```

```powershell
$env:PYTHONIOENCODING="utf-8"; .venv\Scripts\python -m uvicorn backend.app:app --port 8000
```

```powershell
cd frontend; npm install; npm run dev
```

Open http://localhost:3000. Typical CPU latency is ~8–10 s per study (segmentation ≈ 4–5 s, 5-model × 4-view
ensemble ≈ 2.5–3.5 s, Grad-CAM++ for all labels ≈ 0.3 s). Set `NEUROSCAN_XRV_MEMBERS=all` and `NEUROSCAN_TTA=1`
for a fast single-model mode.

Tests: `.venv\Scripts\python -m pytest -q tests` (34 tests: leakage, metrics, calibration, DICOM, QC, Grad-CAM,
report grounding, training smoke run, NIH-layout end-to-end run, API round-trip).

## Deploying the backend (Render)

`render.yaml` and the root `requirements.txt` (CPU-only PyTorch) configure a Render web service: start command
`uvicorn backend.app:app --host 0.0.0.0 --port $PORT` run from the **repository root** (Root Directory empty),
health check `/api/v1/health`.

**Model hosting.** Trained weights are not in git. They are published as a zip on a GitHub Release, and the build
step `python -m neuroscan.fetch_weights` downloads it, verifies its SHA-256 (the build fails on a mismatch) and
extracts it into `weights/`. It reads `NEUROSCAN_WEIGHTS_URL` and `NEUROSCAN_WEIGHTS_SHA256`. To deploy a new run,
zip `<run>/best.pt`, `metrics.json` and `localization.json`, attach it to a new release, and update both variables.

The free plan (512 MB) runs a slim mode: the trained model only (`NEUROSCAN_XRV_MEMBERS=none`), no anatomy
segmentation, TTA 2 (≈ 400 MB and ≈ 3 s per study, measured locally). Uncertainty then comes from TTA × MC-dropout
rather than an ensemble, and there is no CTR, lung-zone attribution or anatomy out-of-distribution gate. The full
system needs ≈ 1 GB (a 2 GB plan, or any host with more memory). Point the frontend at the service with
`NEXT_PUBLIC_BACKEND_URL`.

## Training your own model (free cloud GPU)

See [docs/02_TRAINING_AND_EVALUATION.md](docs/02_TRAINING_AND_EVALUATION.md) and
[notebooks/neuroscan_kaggle_train.ipynb](notebooks/neuroscan_kaggle_train.ipynb). Copy the exported run folder
into `weights/` and restart the backend: your model becomes the primary model and its held-out metrics appear on
the Model card page.

## Repository layout

```
neuroscan/            core library (data, models, training, evaluation, XAI, anatomy, QC, report, engine)
backend/              FastAPI service, Dockerfile
frontend/             Next.js radiology workstation (worklist, viewer, findings, report, review, model card)
notebooks/            Kaggle training/evaluation notebook
tests/                pytest suite
weights/              drop-in folder for trained runs
docs/                 audit & roadmap, training/evaluation protocol, research notes
```

## Results

Full tables, training curves, localization, selective prediction and analysis: [docs/04_RESULTS.md](docs/04_RESULTS.md).
Generated from `weights/<run>/metrics.json` (patient-disjoint official NIH test split: 25,596 images, 2,797 patients;
patient-level bootstrap CIs).

| Run | Test macro AUROC (95% CI) | Best finding | Macro ECE | Pointing game |
|---|---|---|---|---|
| 1 · DenseNet-121, CheXpert init, ASL, 12 ep | 0.730 (0.721–0.739) | Cardiomegaly 0.855 (0.834–0.873) | 0.304 — not calibrated | 0.236 |
| **2 · same, BCE, full-network lr 1e-4, 20 ep — in the app** | **0.764 (0.756–0.772)** | Cardiomegaly 0.884 (0.868–0.898) | **0.012** (Platt) | 0.306 (Cardiomegaly 0.966) |

Run 2 improves on run 1 with non-overlapping confidence intervals and has calibrated probabilities for 13 of 14
findings. It is still below published baselines on this split (~0.80–0.82), and localization is poor for small or thin
findings (Nodule, Pneumothorax). The app loads the run with the best *validation* AUROC. The TorchXRayVision ensemble
members are third-party models; their published performance belongs to Cohen et al. (2022) and is not re-reported here.
These are research results on one public dataset, not evidence of clinical performance.

## Credits

TorchXRayVision (Cohen et al., MIDL 2022) — pretrained DenseNet-121 members and the ChestX-Det PSPNet segmenter.
NIH ChestX-ray14 (Wang et al., CVPR 2017). Asymmetric Loss (Ridnik et al., ICCV 2021). Grad-CAM (Selvaraju et al.,
ICCV 2017), Grad-CAM++ (Chattopadhay et al., WACV 2018). Temperature scaling (Guo et al., ICML 2017). Platt scaling (Platt, 1999).
