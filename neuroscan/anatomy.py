"""Chest anatomy: segmentation, lung zones, cardiothoracic ratio, heatmap→region attribution.

Uses the ChestX-Det PSPNet distributed with TorchXRayVision (14 structures). Image
convention: standard PA/AP display, patient's right on the image left.
"""

from __future__ import annotations

import numpy as np
import torch

ZONE_NAMES = {
    "right_upper": "right upper zone", "right_middle": "right mid zone", "right_lower": "right lower zone",
    "left_upper": "left upper zone", "left_middle": "left mid zone", "left_lower": "left lower zone",
    "heart": "cardiac silhouette / retrocardiac region", "mediastinum": "mediastinum", "outside": "outside the lung fields",
}


class AnatomySegmenter:
    SIZE = 512

    def __init__(self):
        import torchxrayvision as xrv

        self.model = xrv.baseline_models.chestx_det.PSPNet()
        self.model.eval()
        self.targets = list(self.model.targets)

    @torch.no_grad()
    def segment(self, img01_512: np.ndarray) -> dict[str, np.ndarray]:
        x = torch.from_numpy(img01_512.astype(np.float32))[None, None] * 2048.0 - 1024.0
        out = torch.sigmoid(self.model(x))[0].numpy()
        return {t: out[i] > 0.5 for i, t in enumerate(self.targets)}


def _extent(mask: np.ndarray, axis: int):
    idx = np.flatnonzero(mask.any(axis=axis))
    return (int(idx[0]), int(idx[-1])) if len(idx) else None


def analyse_anatomy(masks: dict[str, np.ndarray]) -> dict:
    """Derive measurements and lung zones from segmentation masks."""
    H, W = next(iter(masks.values())).shape
    rl, ll = masks.get("Right Lung"), masks.get("Left Lung")
    heart, medi = masks.get("Heart"), masks.get("Mediastinum")
    res: dict = {"available": True, "checks": {}, "measurements": {}}

    lung_frac = {k: float(m.mean()) for k, m in (("right", rl), ("left", ll)) if m is not None}
    heart_frac = float(heart.mean()) if heart is not None else 0.0
    res["checks"]["lung_area_fraction"] = lung_frac
    res["checks"]["heart_area_fraction"] = heart_frac
    plausible = (all(0.03 <= v <= 0.40 for v in lung_frac.values()) and len(lung_frac) == 2
                 and heart_frac >= 0.01)
    res["checks"]["anatomy_plausible"] = bool(plausible)

    # Laterality: patient's right lung should appear on the image left in standard display.
    if rl is not None and ll is not None and rl.any() and ll.any():
        rx, lx = np.argwhere(rl)[:, 1].mean() / W, np.argwhere(ll)[:, 1].mean() / W
        res["checks"]["standard_orientation"] = bool(rx < lx)

    # Cardiothoracic ratio (approximation): max transverse cardiac width / max transverse
    # thoracic width measured across the outer lung margins.
    if heart is not None and heart.any() and rl is not None and ll is not None and (rl | ll).any():
        hx, tx = _extent(heart, 0), _extent(rl | ll, 0)
        heart_w, thorax_w = hx[1] - hx[0] + 1, tx[1] - tx[0] + 1
        res["measurements"]["ctr"] = {
            "value": float(heart_w / thorax_w), "heart_width_px": int(heart_w), "thoracic_width_px": int(thorax_w),
            # normalised geometry for drawing calipers: x-extents and a representative row
            "heart_x": [hx[0] / W, (hx[1] + 1) / W], "thorax_x": [tx[0] / W, (tx[1] + 1) / W],
            "heart_y": float(np.argwhere(heart)[:, 0].mean() / H),
            "thorax_y": float(np.argwhere(rl | ll)[:, 0].max() * 0.85 / H),
            "method": "segmentation-derived transverse widths (approximation of the radiographic CTR)",
            "reference": "> 0.50 on a PA film is conventionally considered enlarged; AP films overestimate",
        }

    # Zone priority: heart (incl. retrocardiac overlap) > lung zones > mediastinum.
    zones = np.zeros((H, W), dtype=np.int16)  # 0 = outside
    zone_ids = {"outside": 0}
    nid = 1
    if heart is not None and heart.any():
        zones[heart] = nid
        zone_ids["heart"] = nid
        nid += 1
    for side, m in (("right", rl), ("left", ll)):
        if m is None or not m.any():
            continue
        y0, y1 = _extent(m, 1)
        cuts = np.linspace(y0, y1 + 1, 4).astype(int)
        for zi, zname in enumerate(("upper", "middle", "lower")):
            band = np.zeros_like(m)
            band[cuts[zi]:cuts[zi + 1]] = True
            zones[(zones == 0) & m & band] = nid
            zone_ids[f"{side}_{zname}"] = nid
            nid += 1
    if medi is not None and medi.any():
        zones[(zones == 0) & medi] = nid
        zone_ids["mediastinum"] = nid
        nid += 1
    res["zone_map"] = zones
    res["zone_ids"] = zone_ids
    return res


def attribute_regions(cam: np.ndarray, anatomy: dict, top_k: int = 3) -> list[dict]:
    """Fraction of heatmap mass in each anatomical zone (cam resized to zone-map size)."""
    zones = anatomy.get("zone_map")
    if zones is None:
        return []
    if cam.shape != zones.shape:
        from PIL import Image

        cam = np.asarray(Image.fromarray(cam.astype(np.float32)).resize(zones.shape[::-1], Image.BILINEAR))
    # Fractions are of the heatmap mass that falls on segmented thoracic structures:
    # attention on borders, labels or abdomen is not a location worth reporting.
    w = np.clip(cam, 0, None)
    inside = zones > 0
    total = w[inside].sum()
    if total <= 0:
        return []
    out = []
    for key, zid in anatomy["zone_ids"].items():
        if key == "outside":
            continue
        frac = float(w[zones == zid].sum() / total)
        if frac > 0.01:
            out.append({"zone": key, "name": ZONE_NAMES.get(key, key), "fraction": frac})
    out.sort(key=lambda r: -r["fraction"])
    return out[:top_k]


def mask_contours(masks: dict[str, np.ndarray], keys=("Right Lung", "Left Lung", "Heart"),
                  epsilon_frac: float = 0.004) -> dict[str, list[list[list[float]]]]:
    """Simplified polygon outlines in normalised coordinates for front-end overlays."""
    import cv2

    out = {}
    for k in keys:
        m = masks.get(k)
        if m is None or not m.any():
            continue
        H, W = m.shape
        cs, _ = cv2.findContours(m.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        polys = []
        for c in sorted(cs, key=cv2.contourArea, reverse=True)[:2]:
            if cv2.contourArea(c) < 0.002 * H * W:
                continue
            c = cv2.approxPolyDP(c, epsilon_frac * (H + W), True)
            polys.append([[round(float(p[0][0]) / W, 4), round(float(p[0][1]) / H, 4)] for p in c])
        out[k] = polys
    return out
