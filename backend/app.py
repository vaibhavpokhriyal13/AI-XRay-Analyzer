"""NeuroScan AI inference service (FastAPI).

Run locally:   uvicorn backend.app:app --port 8000      (from the repository root)
Docs:          http://127.0.0.1:8000/docs
"""

from __future__ import annotations

import gzip
import json
import os
import sqlite3
import sys
import threading
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PYTHONIOENCODING", "utf-8")

from neuroscan import DISCLAIMER, __version__  # noqa: E402

MAX_UPLOAD = 25 * 1024 * 1024
DB_PATH = Path(os.environ.get("NEUROSCAN_DB", ROOT / "backend" / "data" / "neuroscan.db"))
STATE: dict = {"engine": None, "error": None}
LOCK = threading.Lock()


# ─────────────────────────────────────────── storage ───────────────────────────────────────────

def db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("""CREATE TABLE IF NOT EXISTS studies (
        id TEXT PRIMARY KEY, created_utc TEXT, reference TEXT, status TEXT, triage TEXT, triage_rank INTEGER,
        summary TEXT, result BLOB)""")
    con.execute("""CREATE TABLE IF NOT EXISTS reviews (
        id INTEGER PRIMARY KEY AUTOINCREMENT, study_id TEXT, created_utc TEXT, reviewer TEXT, payload TEXT)""")
    return con


def save_study(result: dict, reference: str | None) -> str:
    sid = result["report"]["report_id"] if result.get("report") else uuid.uuid4().hex[:12]
    flagged = [{"label": f["label"], "display": f["display"], "score": round(f["score"], 3), "status": f["status"]}
               for f in result.get("findings", []) if f["status"] != "negative"]
    tri = result.get("triage") or {"level": "rejected", "rank": 9}
    with db() as con:
        con.execute("INSERT OR REPLACE INTO studies VALUES (?,?,?,?,?,?,?,?)", (
            sid, datetime.now(timezone.utc).isoformat(timespec="seconds"), reference, result["status"],
            tri["level"], tri["rank"], json.dumps(flagged), gzip.compress(json.dumps(result).encode())))
    return sid


# ─────────────────────────────────────────── app ───────────────────────────────────────────

def _load_engine():
    try:
        from neuroscan.engine import Engine

        STATE["engine"] = Engine()
        print(f"[neuroscan] engine ready in {STATE['engine'].load_seconds:.1f}s:",
              [m.name for m in STATE["engine"].members])
    except Exception as e:  # report through /health instead of crashing
        STATE["error"] = f"{type(e).__name__}: {e}"
        print("[neuroscan] engine failed to load:", STATE["error"])


@asynccontextmanager
async def lifespan(_app: FastAPI):
    threading.Thread(target=_load_engine, daemon=True).start()  # serve /health while models load
    yield


app = FastAPI(title="NeuroScan AI", version=__version__, lifespan=lifespan,
              description="Multi-label chest radiograph analysis — research prototype. " + DISCLAIMER)
app.add_middleware(CORSMiddleware, allow_origins=os.environ.get("NEUROSCAN_CORS", "*").split(","),
                   allow_methods=["*"], allow_headers=["*"])


def engine():
    if STATE["engine"] is None:
        raise HTTPException(503, STATE["error"] or "Models are still loading — retry in a few seconds.")
    return STATE["engine"]


@app.get("/", include_in_schema=False)
def root():
    from fastapi.responses import RedirectResponse

    return RedirectResponse("/docs")


@app.get("/api/v1/health")
def health():
    eng = STATE["engine"]
    return {"status": "ready" if eng else "error" if STATE["error"] else "loading", "error": STATE["error"],
            "version": __version__, "members": [m.name for m in eng.members] if eng else [],
            "load_seconds": round(eng.load_seconds, 1) if eng else None, "disclaimer": DISCLAIMER}


@app.get("/api/v1/model-card")
def model_card():
    eng = engine()
    card = eng.info()
    evaluations = []
    wdir = Path(eng.cfg.weights_dir)
    for mfile in sorted(wdir.glob("**/metrics.json")):
        m = json.loads(mfile.read_text())
        if m.get("synthetic_smoke_test"):
            continue  # never surface smoke-test numbers
        loc = mfile.parent / "localization.json"
        evaluations.append({"run": mfile.parent.name, "metrics": m, "in_use": mfile.parent.name == eng.selected_run,
                            "localization": json.loads(loc.read_text()) if loc.exists() else None})
    evaluations.sort(key=lambda e: (not e["in_use"], e["run"]))  # the deployed run first
    card["evaluations"] = evaluations
    card["evaluation_note"] = (None if evaluations else
                               "No held-out evaluation produced by this project is available yet. Train with the "
                               "Kaggle notebook and place the run folder (best.pt + metrics.json) in weights/. "
                               "Pretrained third-party weights are not evaluated here.")
    card["intended_use"] = ("Research and education: demonstrating multi-label CXR classification, explainability, "
                            "uncertainty estimation and grounded reporting. Not for diagnosis or patient care.")
    return card


@app.post("/api/v1/analyze")
def analyze(file: UploadFile = File(...), force: bool = Form(False), reference: str | None = Form(None),
            store: bool = Form(True)):
    data = file.file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "File larger than 25 MB")
    if not data:
        raise HTTPException(400, "Empty file")
    eng = engine()
    try:
        with LOCK:
            result = eng.analyze(data, force=force)
    except Exception as e:
        raise HTTPException(422, f"Could not read image: {type(e).__name__}: {e}") from e
    if reference:
        reference = reference.strip()[:64]
    result["study_id"] = save_study(result, reference) if store else None
    result["reference"] = reference
    return result


@app.get("/api/v1/studies")
def list_studies(limit: int = 100):
    with db() as con:
        rows = con.execute("SELECT id, created_utc, reference, status, triage, triage_rank, summary, "
                           "(SELECT COUNT(*) FROM reviews r WHERE r.study_id = studies.id) AS n_reviews "
                           "FROM studies ORDER BY triage_rank ASC, created_utc DESC LIMIT ?", (limit,)).fetchall()
    return [{**dict(r), "summary": json.loads(r["summary"])} for r in rows]


@app.get("/api/v1/studies/{sid}")
def get_study(sid: str):
    with db() as con:
        row = con.execute("SELECT result, reference FROM studies WHERE id = ?", (sid,)).fetchone()
        reviews = con.execute("SELECT created_utc, reviewer, payload FROM reviews WHERE study_id = ? ORDER BY id",
                              (sid,)).fetchall()
    if not row:
        raise HTTPException(404, "Study not found")
    res = json.loads(gzip.decompress(row["result"]))
    res["study_id"], res["reference"] = sid, row["reference"]
    res["reviews"] = [{"created_utc": r["created_utc"], "reviewer": r["reviewer"], **json.loads(r["payload"])}
                      for r in reviews]
    return res


@app.delete("/api/v1/studies/{sid}")
def delete_study(sid: str):
    with db() as con:
        n = con.execute("DELETE FROM studies WHERE id = ?", (sid,)).rowcount
        con.execute("DELETE FROM reviews WHERE study_id = ?", (sid,))
    if not n:
        raise HTTPException(404, "Study not found")
    return {"deleted": sid}


@app.get("/api/v1/studies/{sid}/report.txt", response_class=PlainTextResponse)
def study_report_text(sid: str):
    res = get_study(sid)
    if not res.get("report"):
        raise HTTPException(409, "Study has no report (rejected by quality checks)")
    return res["report"]["text"]


class Review(BaseModel):
    reviewer: str = Field("anonymous", max_length=64)
    verdicts: dict[str, str] = Field(default_factory=dict,
                                     description="label -> agree | disagree | unsure (human-in-the-loop feedback)")
    missed_findings: list[str] = Field(default_factory=list)
    note: str = Field("", max_length=2000)


@app.post("/api/v1/studies/{sid}/review")
def review_study(sid: str, review: Review):
    for v in review.verdicts.values():
        if v not in ("agree", "disagree", "unsure"):
            raise HTTPException(422, "verdict must be agree | disagree | unsure")
    with db() as con:
        if not con.execute("SELECT 1 FROM studies WHERE id = ?", (sid,)).fetchone():
            raise HTTPException(404, "Study not found")
        con.execute("INSERT INTO reviews (study_id, created_utc, reviewer, payload) VALUES (?,?,?,?)", (
            sid, datetime.now(timezone.utc).isoformat(timespec="seconds"), review.reviewer,
            json.dumps({"verdicts": review.verdicts, "missed_findings": review.missed_findings, "note": review.note})))
    return {"saved": True}


@app.get("/api/v1/feedback/summary")
def feedback_summary():
    """Aggregate radiologist agreement per label — a live, human-labelled audit of the model."""
    agg: dict[str, dict[str, int]] = {}
    with db() as con:
        for (payload,) in con.execute("SELECT payload FROM reviews"):
            for lbl, v in json.loads(payload).get("verdicts", {}).items():
                agg.setdefault(lbl, {"agree": 0, "disagree": 0, "unsure": 0})[v] += 1
    return {"per_label": agg, "n_reviews_labels": sum(sum(v.values()) for v in agg.values())}
