# NeuroScan AI — inference service

FastAPI wrapper around `neuroscan.engine.Engine`. Interactive API docs at `http://127.0.0.1:8000/docs`.

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/api/v1/health` | `loading` / `ready` / `error`, loaded ensemble members |
| GET | `/api/v1/model-card` | members, provenance, methods, held-out metrics from `weights/*/metrics.json` |
| POST | `/api/v1/analyze` | multipart `file` (DICOM/PNG/JPEG), `force`, `reference`, `store` → full result |
| GET | `/api/v1/studies` | worklist sorted by AI triage (urgent → abnormal → review → no finding) |
| GET / DELETE | `/api/v1/studies/{id}` | stored result incl. reviews / delete |
| GET | `/api/v1/studies/{id}/report.txt` | plain-text report |
| POST | `/api/v1/studies/{id}/review` | radiologist feedback: `{verdicts: {label: agree|disagree|unsure}, missed_findings, note}` |
| GET | `/api/v1/feedback/summary` | per-label agreement across all reviews |

Configuration (environment variables):

| Variable | Default | Meaning |
|----------|---------|---------|
| `NEUROSCAN_WEIGHTS_DIR` | `weights/` | where trained runs are discovered |
| `NEUROSCAN_XRV_MEMBERS` | `all,nih,chex,pc,mimic_ch` | pretrained ensemble members (`none` or empty = none) |
| `NEUROSCAN_RUN` | best validation AUROC | trained run folder in `weights/` to load (one run only) |
| `NEUROSCAN_WEIGHTS_URL` / `NEUROSCAN_WEIGHTS_SHA256` | unset | release zip downloaded and verified by `python -m neuroscan.fetch_weights` at build time |
| `NEUROSCAN_TTA` | `4` | test-time augmentations per member (1–6) |
| `NEUROSCAN_MC_SAMPLES` | `8` | MC-dropout samples for project-trained models |
| `NEUROSCAN_Z` / `NEUROSCAN_MARGIN` | `1.0` / `0.08` | uncertainty interval width / borderline margin |
| `NEUROSCAN_SEGMENTATION` | `1` | anatomy segmentation (needed for CTR, regions, anatomy gate) |
| `NEUROSCAN_DB` | `backend/data/neuroscan.db` | SQLite worklist |
| `NEUROSCAN_CORS` | `*` | allowed origins (comma-separated) |

Privacy: uploaded files are not written to disk; the stored study contains the 512 px processed image, model
outputs and the report. DICOM headers are read only for non-identifying acquisition tags (modality, view
position, pixel spacing); patient tags are parsed by pydicom in memory but never extracted, returned or stored.
