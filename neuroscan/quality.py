"""Input quality control and out-of-distribution gating.

The classifier will output *something* for any image; this module decides whether that
output should be shown at all. Checks are deliberately simple and explainable.
"""

from __future__ import annotations

import numpy as np

from .imaging import LoadedImage


def _check(name, status, detail, value=None):
    return {"check": name, "status": status, "detail": detail, "value": value}


def image_checks(img: LoadedImage) -> list[dict]:
    a = img.array
    h, w = a.shape
    out = []
    side = min(h, w)
    out.append(_check("resolution", "pass" if side >= 512 else "warn" if side >= 224 else "fail",
                      f"{w}×{h} px" + ("" if side >= 512 else " — low resolution reduces sensitivity to small findings"),
                      side))
    ar = max(h, w) / max(1, side)
    out.append(_check("aspect_ratio", "pass" if ar <= 1.5 else "warn",
                      f"{ar:.2f}" + ("" if ar <= 1.5 else " — unusual for a chest radiograph; centre crop may cut anatomy"),
                      float(ar)))
    colour = img.metadata.get("colorfulness")
    if colour is not None:
        out.append(_check("grayscale", "pass" if colour < 0.02 else "fail",
                          "grayscale image" if colour < 0.02 else "colour image — not a radiograph",
                          float(colour)))
    std = float(a.std())
    out.append(_check("contrast", "pass" if std >= 0.08 else "warn" if std >= 0.03 else "fail",
                      f"pixel std {std:.3f}" + ("" if std >= 0.08 else " — very low contrast / blank image"), std))
    clipped = float(((a <= 0.002) | (a >= 0.998)).mean())
    out.append(_check("saturation", "pass" if clipped < 0.25 else "warn",
                      f"{clipped * 100:.1f}% clipped pixels", clipped))
    if img.source_format == "dicom":
        mod = img.metadata.get("Modality", "?")
        out.append(_check("modality", "pass" if mod in ("CR", "DX", "DR") else "warn", f"DICOM modality {mod}", mod))
        view = img.metadata.get("ViewPosition")
        if view:
            out.append(_check("view_position", "pass" if view == "PA" else "warn",
                              f"{view} view" + (" — AP projection magnifies the heart; CTR overestimated"
                                                if view == "AP" else ""), view))
    return out


def anatomy_checks(anatomy: dict | None) -> list[dict]:
    if not anatomy or not anatomy.get("available"):
        return [_check("anatomy", "warn", "anatomy segmentation unavailable")]
    c = anatomy["checks"]
    out = [_check("chest_anatomy", "pass" if c["anatomy_plausible"] else "fail",
                  "two lung fields and cardiac silhouette detected" if c["anatomy_plausible"]
                  else "could not identify two lungs and a heart — likely not a frontal chest radiograph",
                  {"lungs": c["lung_area_fraction"], "heart": c["heart_area_fraction"]})]
    if "standard_orientation" in c:
        out.append(_check("orientation", "pass" if c["standard_orientation"] else "warn",
                          "standard orientation (patient right on image left)" if c["standard_orientation"]
                          else "image appears horizontally flipped or situs anomaly — laterality statements unreliable"))
    return out


def summarise(checks: list[dict]) -> dict:
    statuses = [c["status"] for c in checks]
    overall = "fail" if "fail" in statuses else "warn" if "warn" in statuses else "pass"
    return {"overall": overall, "checks": checks,
            "blocking": [c["check"] for c in checks if c["status"] == "fail"]}
