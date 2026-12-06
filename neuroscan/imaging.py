"""Image loading (PNG/JPEG/DICOM) and the single preprocessing function shared by
training and serving. Keeping one implementation avoids train/serve skew."""

from __future__ import annotations

import io
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

# Only non-identifying acquisition attributes are ever read from DICOM headers.
_SAFE_DICOM_TAGS = (
    "Modality", "ViewPosition", "PhotometricInterpretation", "BodyPartExamined",
    "Rows", "Columns", "PixelSpacing", "ImagerPixelSpacing", "BitsStored",
)


@dataclass
class LoadedImage:
    """Grayscale image as float32 in [0, 1], shape (H, W)."""

    array: np.ndarray
    source_format: str
    metadata: dict = field(default_factory=dict)


def _is_dicom(data: bytes) -> bool:
    return len(data) > 132 and data[128:132] == b"DICM"


def _load_dicom(data: bytes) -> LoadedImage:
    import pydicom

    ds = pydicom.dcmread(io.BytesIO(data))
    arr = ds.pixel_array.astype(np.float32)
    if arr.ndim == 3:  # multi-frame or colour: take first frame / luminance
        arr = arr[0] if arr.shape[0] < arr.shape[-1] else arr.mean(-1)

    slope = float(getattr(ds, "RescaleSlope", 1) or 1)
    intercept = float(getattr(ds, "RescaleIntercept", 0) or 0)
    arr = arr * slope + intercept

    # Apply VOI window if present, otherwise robust percentile window.
    wc, ww = getattr(ds, "WindowCenter", None), getattr(ds, "WindowWidth", None)
    if wc is not None and ww is not None:
        wc = float(wc[0] if isinstance(wc, pydicom.multival.MultiValue) else wc)
        ww = float(ww[0] if isinstance(ww, pydicom.multival.MultiValue) else ww)
        lo, hi = wc - ww / 2, wc + ww / 2
    else:
        lo, hi = np.percentile(arr, [0.5, 99.5])
    arr = np.clip((arr - lo) / max(hi - lo, 1e-6), 0, 1)

    if str(getattr(ds, "PhotometricInterpretation", "")).upper() == "MONOCHROME1":
        arr = 1.0 - arr

    meta = {}
    for tag in _SAFE_DICOM_TAGS:
        if hasattr(ds, tag):
            val = getattr(ds, tag)
            meta[tag] = [float(v) for v in val] if isinstance(val, pydicom.multival.MultiValue) else str(val)
    return LoadedImage(arr.astype(np.float32), "dicom", meta)


def load_image(data: bytes) -> LoadedImage:
    """Decode bytes from PNG/JPEG/BMP/TIFF or DICOM into a grayscale [0,1] array."""
    if _is_dicom(data):
        return _load_dicom(data)
    img = Image.open(io.BytesIO(data))
    fmt = (img.format or "unknown").lower()
    meta = {"mode": img.mode, "width": img.width, "height": img.height}
    if img.mode in ("I;16", "I;16B", "I", "F"):
        arr = np.asarray(img, dtype=np.float32)
        lo, hi = np.percentile(arr, [0.5, 99.5])
        arr = np.clip((arr - lo) / max(hi - lo, 1e-6), 0, 1)
        return LoadedImage(arr, fmt, meta)
    rgb = np.asarray(img.convert("RGB"), dtype=np.float32) / 255.0
    meta["colorfulness"] = float(np.abs(rgb - rgb.mean(-1, keepdims=True)).mean())
    gray = rgb @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    return LoadedImage(gray.astype(np.float32), fmt, meta)


def center_crop_square(arr: np.ndarray) -> tuple[np.ndarray, tuple[int, int, int]]:
    """Crop the central square. Returns crop and (y0, x0, side) for mapping back."""
    h, w = arr.shape[:2]
    side = min(h, w)
    y0, x0 = (h - side) // 2, (w - side) // 2
    return arr[y0:y0 + side, x0:x0 + side], (y0, x0, side)


def resize(arr: np.ndarray, size: int) -> np.ndarray:
    """Area-aware resize of a float [0,1] image to (size, size)."""
    img = Image.fromarray(np.clip(arr * 255.0, 0, 255).astype(np.uint8))
    img = img.resize((size, size), Image.BICUBIC if size > max(arr.shape) else Image.LANCZOS)
    return np.asarray(img, dtype=np.float32) / 255.0


def clahe(arr: np.ndarray, clip_limit: float = 2.0, grid: int = 8) -> np.ndarray:
    import cv2

    u8 = np.clip(arr * 255.0, 0, 255).astype(np.uint8)
    out = cv2.createCLAHE(clipLimit=clip_limit, tileGridSize=(grid, grid)).apply(u8)
    return out.astype(np.float32) / 255.0


def preprocess(arr: np.ndarray, size: int, use_clahe: bool = False) -> np.ndarray:
    """Canonical preprocessing: centre-square-crop -> (CLAHE) -> resize. Output [0,1]."""
    sq, _ = center_crop_square(arr)
    if use_clahe:
        sq = clahe(sq)
    return resize(sq, size)


def to_png_bytes(arr: np.ndarray) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(np.clip(arr * 255.0, 0, 255).astype(np.uint8)).save(buf, format="PNG", optimize=True)
    return buf.getvalue()
