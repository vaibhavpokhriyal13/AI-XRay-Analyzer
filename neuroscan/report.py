"""Deterministic, evidence-grounded structured radiology report.

Design rule: the report is *rendered* from model outputs; it never adds a finding,
location or measurement that is not present in the structured result. Every statement
carries an ``evidence`` object so the UI (and examiners) can trace each sentence.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from . import DISCLAIMER
from .labels import SYSTEM_TITLES, display_name, system_of

URGENT_LABELS = {"Pneumothorax"}
SYSTEM_ORDER = ["lungs", "pleura", "cardiomediastinal", "bones", "other"]


def _regions_phrase(regions: list[dict]) -> str:
    names = [r["name"] for r in regions if r["fraction"] >= 0.15][:2]
    if not names:
        return ""
    return " Model attention is concentrated over the " + " and ".join(names) + "."


def _fmt_interval(f: dict) -> str:
    lo, hi = f["interval"]
    return f"{lo:.2f}–{hi:.2f}"


def _finding_statement(f: dict) -> dict:
    name = display_name(f["label"])
    ev = {"label": f["label"], "score": round(f["score"], 3), "interval": [round(v, 3) for v in f["interval"]],
          "operating_point": 0.5, "status": f["status"], "regions": f.get("regions", [])}
    if f.get("calibrated_probability") is not None:
        ev["calibrated_probability"] = round(f["calibrated_probability"], 3)
    if f["status"] == "positive":
        text = (f"{name}: detected (score {f['score']:.2f}, uncertainty interval {_fmt_interval(f)}, "
                f"above the 0.50 operating point).{_regions_phrase(f.get('regions', []))}")
    else:
        text = (f"{name}: indeterminate (score {f['score']:.2f}; uncertainty interval {_fmt_interval(f)} "
                f"spans the operating point).{_regions_phrase(f.get('regions', []))}")
    return {"text": text, "evidence": ev, "label": f["label"], "status": f["status"]}


def _ctr_statements(findings: list[dict], anatomy: dict | None) -> list[dict]:
    ctr = (anatomy or {}).get("measurements", {}).get("ctr")
    if not ctr:
        return []
    v = ctr["value"]
    out = [{"text": (f"Segmentation-derived cardiothoracic ratio ≈ {v:.2f} "
                     f"({'above' if v > 0.5 else 'within'} the conventional 0.50 PA reference)."),
            "evidence": {"measurement": "ctr", **{k: ctr[k] for k in ('value', 'heart_width_px', 'thoracic_width_px')}},
            "label": "Cardiomegaly", "status": "measurement"}]
    card = next((f for f in findings if f["label"] == "Cardiomegaly"), None)
    if card:
        if card["status"] == "positive" and v < 0.48:
            out.append({"text": "Discordance: classifier suggests cardiomegaly but the measured CTR is within normal "
                                "limits — review recommended.",
                        "evidence": {"cross_check": "classifier_vs_ctr", "ctr": v, "score": card["score"]},
                        "label": "Cardiomegaly", "status": "discordant"})
        elif card["status"] == "negative" and v > 0.55:
            out.append({"text": "Discordance: measured CTR is enlarged but the classifier does not flag cardiomegaly "
                                "(consider AP projection or segmentation error) — review recommended.",
                        "evidence": {"cross_check": "classifier_vs_ctr", "ctr": v, "score": card["score"]},
                        "label": "Cardiomegaly", "status": "discordant"})
    return out


def triage(findings: list[dict], qc: dict) -> dict:
    pos = [f for f in findings if f["status"] == "positive"]
    ind = [f for f in findings if f["status"] == "indeterminate"]
    if any(f["label"] in URGENT_LABELS for f in pos):
        return {"level": "urgent", "rank": 0,
                "reason": "Model flags a finding that is often time-critical (pneumothorax)."}
    if pos:
        return {"level": "abnormal", "rank": 1, "reason": f"{len(pos)} finding(s) above operating point."}
    if ind or qc.get("overall") == "warn":
        return {"level": "review", "rank": 2, "reason": "Indeterminate model output or image-quality warnings."}
    return {"level": "no_finding_detected", "rank": 3,
            "reason": "No finding above operating point; does not exclude disease."}


def build_report(findings: list[dict], qc: dict, anatomy: dict | None, model_info: dict,
                 image_meta: dict | None = None, study_id: str | None = None) -> dict:
    """Render a structured report from engine outputs (see ``engine.Engine.analyze``)."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    flagged = [f for f in findings if f["status"] in ("positive", "indeterminate")]
    flagged.sort(key=lambda f: (f["status"] != "positive", -f["score"]))
    negatives = [f for f in findings if f["status"] == "negative"]

    view = (image_meta or {}).get("ViewPosition")
    technique = ("Single frontal chest radiograph" + (f" ({view} projection, from DICOM header)." if view
                                                      else "; projection (PA/AP) not determined by the system."))
    qc_text = {"pass": "Image quality checks passed.",
               "warn": "Image quality warnings: " + "; ".join(c["detail"] for c in qc["checks"] if c["status"] == "warn") + ".",
               "fail": "Image failed quality checks: " + "; ".join(c["detail"] for c in qc["checks"] if c["status"] == "fail") + "."}[qc["overall"]]

    sections = []
    for system in SYSTEM_ORDER:
        sys_flagged = [f for f in flagged if system_of(f["label"]) == system]
        sys_neg = [f for f in negatives if system_of(f["label"]) == system]
        statements = [_finding_statement(f) for f in sys_flagged]
        if system == "cardiomediastinal":
            statements += _ctr_statements(findings, anatomy)
        if sys_neg:
            names = ", ".join(display_name(f["label"]).lower() for f in sys_neg)
            statements.append({"text": f"Not detected by the model: {names}.",
                               "evidence": {"labels": [f["label"] for f in sys_neg],
                                            "max_score": round(max(f["score"] for f in sys_neg), 3)},
                               "label": None, "status": "negative"})
            dis = [f for f in sys_neg if f.get("disagreement")]
            if dis:
                statements.append({
                    "text": "Ensemble members disagree (low mean score, wide spread) for: "
                            + ", ".join(display_name(f["label"]).lower() for f in dis) + ".",
                    "evidence": {f["label"]: {"score": round(f["score"], 3),
                                              "interval": [round(v, 3) for v in f["interval"]],
                                              "member_scores": {k: round(v, 3) for k, v in f["member_scores"].items()}}
                                 for f in dis},
                    "label": None, "status": "disagreement"})
        if statements:
            sections.append({"system": system, "title": SYSTEM_TITLES[system], "statements": statements})

    tri = triage(findings, qc)
    impression = []
    for i, f in enumerate([f for f in flagged if f["status"] == "positive"], 1):
        loc = f.get("regions") or []
        where = f" ({loc[0]['name']})" if loc and loc[0]["fraction"] >= 0.25 else ""
        impression.append({"text": f"{display_name(f['label'])}{where} — model score {f['score']:.2f}.",
                           "label": f["label"], "priority": "urgent" if f["label"] in URGENT_LABELS else "routine"})
    ind = [f for f in flagged if f["status"] == "indeterminate"]
    if ind:
        impression.append({"text": "Indeterminate model output for: " + ", ".join(display_name(f["label"]) for f in ind)
                                   + ". Radiologist review advised.", "label": None, "priority": "review"})
    if not impression:
        impression.append({"text": f"No abnormality detected by the model among the {len(findings)} findings it "
                                   f"evaluates. This does not exclude disease outside the model's scope or below "
                                   f"its detection threshold.", "label": None, "priority": "routine"})

    recs = ["Final interpretation must be made by a qualified radiologist with access to clinical history."]
    if ind:
        recs.append("Indeterminate outputs: correlate clinically and compare with prior imaging if available.")
    if qc["overall"] != "pass":
        recs.append("Image-quality warnings present; consider repeat acquisition if diagnostically limiting.")
    if any(s["status"] == "discordant" for sec in sections for s in sec["statements"]):
        recs.append("Automated cross-checks disagree (classifier vs. measurement); weigh both with caution.")

    limitations = [
        "Labels the model was trained on were NLP-mined from reports and are noisy.",
        "The model sees a single frontal image without prior studies, lateral view or clinical context.",
        "Heatmaps show regions that influenced the model, not lesion boundaries.",
        "Cardiothoracic ratio is an automated approximation from segmentation masks.",
    ]

    report = {
        "report_id": study_id or uuid.uuid4().hex[:12],
        "generated_utc": now,
        "exam": "Chest radiograph",
        "technique": technique,
        "image_quality": qc_text,
        "sections": sections,
        "impression": impression,
        "triage": tri,
        "recommendations": recs,
        "limitations": limitations,
        "model": model_info,
        "disclaimer": DISCLAIMER,
        "generator": "neuroscan.report (deterministic template renderer; no generative model)",
    }
    report["text"] = render_text(report)
    return report


def render_text(r: dict) -> str:
    lines = [f"EXAMINATION: {r['exam']}", f"TECHNIQUE: {r['technique']}", f"IMAGE QUALITY: {r['image_quality']}", "",
             "FINDINGS:"]
    for sec in r["sections"]:
        lines.append(f"  {sec['title']}:")
        lines += [f"    - {s['text']}" for s in sec["statements"]]
    lines += ["", "IMPRESSION:"]
    lines += [f"  {i}. {imp['text']}" for i, imp in enumerate(r["impression"], 1)]
    lines += ["", "RECOMMENDATIONS:"] + [f"  - {x}" for x in r["recommendations"]]
    lines += ["", "LIMITATIONS:"] + [f"  - {x}" for x in r["limitations"]]
    lines += ["", f"MODEL: {r['model'].get('summary', '')}", "", r["disclaimer"]]
    return "\n".join(lines)
