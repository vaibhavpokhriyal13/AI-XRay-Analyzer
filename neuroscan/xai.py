"""Explainability: Grad-CAM / Grad-CAM++ without hooks, heatmap→box extraction, rendering.

Because adapters expose ``forward_features`` and ``forward_head`` separately, the
feature map is computed once, detached, and gradients are taken only through the head.
One backward pass per label costs microseconds, so every label gets a map.
"""

from __future__ import annotations

import base64
import io

import numpy as np
import torch
import torch.nn.functional as F


def class_activation_maps(adapter, x01: torch.Tensor, label_idx: list[int], method: str = "gradcam++",
                          out_size: int | None = None) -> dict[int, dict]:
    """Return {label_index: {"map": HxW float [0,1], "peak": raw peak, "logit": float}}.

    ``x01``: (1, 1, S, S) tensor in [0,1].
    """
    adapter.eval()
    with torch.no_grad():
        fmap = adapter.forward_features(adapter.normalize(x01))
    A = fmap.detach().float().requires_grad_(True)
    logits = adapter.forward_head(A)
    act = F.relu(A)  # the head consumes ReLU(A); weight what it actually sees
    out_size = out_size or x01.shape[-1]
    result = {}
    for k, c in enumerate(label_idx):
        g = torch.autograd.grad(logits[0, c], A, retain_graph=k < len(label_idx) - 1)[0]
        if method == "gradcam":
            w = g.mean(dim=(2, 3), keepdim=True)
        elif method == "gradcam++":
            g2, g3 = g.pow(2), g.pow(3)
            denom = 2 * g2 + (A * g3).sum(dim=(2, 3), keepdim=True)
            alpha = g2 / torch.where(denom != 0, denom, torch.ones_like(denom))
            w = (alpha * F.relu(g)).sum(dim=(2, 3), keepdim=True)
        else:
            raise ValueError(method)
        cam = F.relu((w * act).sum(1, keepdim=True))
        if float(cam.max()) <= 0 and method == "gradcam++":  # fall back to plain Grad-CAM weights
            cam = F.relu((g.mean(dim=(2, 3), keepdim=True) * act).sum(1, keepdim=True))
        peak = float(cam.max())
        cam = F.interpolate(cam, size=(out_size, out_size), mode="bilinear", align_corners=False)[0, 0]
        cam = cam / cam.max() if peak > 0 else cam
        result[c] = {"map": cam.detach().cpu().numpy().astype(np.float32), "peak": peak,
                     "logit": float(logits[0, c])}
    return result


def cam_to_boxes(cam: np.ndarray, rel_threshold: float = 0.5, min_area_frac: float = 0.005,
                 max_boxes: int = 3) -> list[dict]:
    """Connected components of ``cam >= rel_threshold`` → boxes in normalised [0,1] xywh.

    Same heatmap-thresholding protocol as Wang et al. (2017) for ChestX-ray14 localisation.
    """
    from scipy import ndimage

    mask = cam >= rel_threshold
    lab, n = ndimage.label(mask)
    H, W = cam.shape
    boxes = []
    for i, sl in enumerate(ndimage.find_objects(lab), start=1):
        if sl is None:
            continue
        region = lab[sl] == i
        area = region.sum() / (H * W)
        if area < min_area_frac:
            continue
        ys, xs = sl
        mass = float(cam[sl][region].sum())
        boxes.append({"x": xs.start / W, "y": ys.start / H, "w": (xs.stop - xs.start) / W,
                      "h": (ys.stop - ys.start) / H, "area": float(area), "mass": mass,
                      "peak": float(cam[sl][region].max())})
    boxes.sort(key=lambda b: -b["mass"])
    total = sum(b["mass"] for b in boxes) or 1.0
    for b in boxes:
        b["mass_frac"] = b["mass"] / total
        del b["mass"]
    return boxes[:max_boxes]


def _turbo(v: np.ndarray) -> np.ndarray:
    """Polynomial approximation of Google's Turbo colormap (perceptually smoother than jet)."""
    v = np.clip(v, 0, 1)[..., None]
    kr = np.array([0.13572138, 4.61539260, -42.66032258, 132.13108234, -152.94239396, 59.28637943])
    kg = np.array([0.09140261, 2.19418839, 4.84296658, -14.18503333, 4.27729857, 2.82956604])
    kb = np.array([0.10667330, 12.64194608, -60.58204836, 110.36276771, -89.90310912, 27.34824973])
    powers = v ** np.arange(6)
    rgb = np.stack([(powers * k).sum(-1) for k in (kr, kg, kb)], -1)
    return np.clip(rgb, 0, 1)


def cam_to_rgba_png(cam: np.ndarray, size: int = 256, floor: float = 0.15, max_alpha: float = 0.75) -> str:
    """Render a heatmap as a transparent PNG (base64) to overlay on the radiograph."""
    from PIL import Image

    img = Image.fromarray((np.clip(cam, 0, 1) * 255).astype(np.uint8)).resize((size, size), Image.BILINEAR)
    v = np.asarray(img, dtype=np.float32) / 255.0
    rgb = _turbo(v)
    alpha = np.clip((v - floor) / (1 - floor), 0, 1) ** 0.8 * max_alpha
    rgba = np.concatenate([rgb, alpha[..., None]], -1)
    buf = io.BytesIO()
    Image.fromarray((rgba * 255).astype(np.uint8), "RGBA").save(buf, format="PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode()


def pointing_game_hit(cam: np.ndarray, box_xywh: tuple[float, float, float, float]) -> bool:
    """True if the heatmap maximum falls inside the (normalised) ground-truth box."""
    y, x = np.unravel_index(int(np.argmax(cam)), cam.shape)
    H, W = cam.shape
    bx, by, bw, bh = box_xywh
    return bx <= x / W <= bx + bw and by <= y / H <= by + bh


def iou(a: dict, b: tuple[float, float, float, float]) -> float:
    ax0, ay0, ax1, ay1 = a["x"], a["y"], a["x"] + a["w"], a["y"] + a["h"]
    bx0, by0, bx1, by1 = b[0], b[1], b[0] + b[2], b[1] + b[3]
    iw, ih = max(0.0, min(ax1, bx1) - max(ax0, bx0)), max(0.0, min(ay1, by1) - max(ay0, by0))
    inter = iw * ih
    union = (ax1 - ax0) * (ay1 - ay0) + (bx1 - bx0) * (by1 - by0) - inter
    return inter / union if union > 0 else 0.0
