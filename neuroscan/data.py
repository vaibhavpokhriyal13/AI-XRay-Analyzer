"""NIH ChestX-ray14 data pipeline with patient-level splits and a uint8 memmap cache.

Expected layout (this is how Kaggle mounts ``nih-chest-xrays/data``)::

    <root>/Data_Entry_2017.csv
    <root>/train_val_list.txt
    <root>/test_list.txt
    <root>/BBox_List_2017.csv              (optional, for localization eval)
    <root>/images_*/images/*.png  or  <root>/images/*.png
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from torch.utils.data import Dataset

from .imaging import preprocess
from .labels import NIH_LABELS


# ─────────────────────────────────────────── metadata ───────────────────────────────────────────

def index_images(root: Path) -> dict[str, Path]:
    """Map 'Image Index' filename -> full path, searching the known NIH layouts."""
    paths = {}
    for pattern in ("images_*/images/*.png", "images/*.png", "*/*.png"):
        for p in root.glob(pattern):
            paths.setdefault(p.name, p)
        if paths:
            break
    return paths


def load_nih_metadata(root: str | Path, labels: list[str] = NIH_LABELS) -> pd.DataFrame:
    root = Path(root)
    df = pd.read_csv(root / "Data_Entry_2017.csv")
    df = df.rename(columns={"Image Index": "image", "Patient ID": "patient_id",
                            "Finding Labels": "findings", "View Position": "view",
                            "Patient Age": "age", "Patient Gender": "sex"})
    for lbl in labels:
        df[lbl] = df["findings"].str.split("|").apply(lambda fs, l=lbl: int(l in fs))
    return df


def patient_level_split(df: pd.DataFrame, root: str | Path | None = None, val_frac: float = 0.125,
                        seed: int = 42) -> pd.DataFrame:
    """Assign a 'split' column (train/val/test) with **no patient in more than one split**.

    Uses the official NIH test list when available (it is patient-disjoint from
    train_val), then splits train_val by patient into train/val.
    """
    from sklearn.model_selection import GroupShuffleSplit

    df = df.copy()
    test_list = Path(root) / "test_list.txt" if root else None
    if test_list is not None and test_list.exists():
        test_images = set(test_list.read_text().split())
        df["split"] = np.where(df["image"].isin(test_images), "test", "trainval")
        # Defensive: if any patient straddles the official lists, move them to test.
        straddle = set(df.loc[df.split == "test", "patient_id"]) & set(df.loc[df.split == "trainval", "patient_id"])
        df.loc[df.patient_id.isin(straddle), "split"] = "test"
    else:
        gss = GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=seed)
        tv_idx, te_idx = next(gss.split(df, groups=df["patient_id"]))
        df["split"] = "trainval"
        df.iloc[te_idx, df.columns.get_loc("split")] = "test"

    tv = df[df.split == "trainval"]
    gss = GroupShuffleSplit(n_splits=1, test_size=val_frac, random_state=seed)
    tr_idx, va_idx = next(gss.split(tv, groups=tv["patient_id"]))
    df.loc[tv.index[tr_idx], "split"] = "train"
    df.loc[tv.index[va_idx], "split"] = "val"
    assert_patient_disjoint(df)
    return df


def assert_patient_disjoint(df: pd.DataFrame) -> None:
    groups = {s: set(df.loc[df.split == s, "patient_id"]) for s in df.split.unique()}
    names = sorted(groups)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            overlap = groups[a] & groups[b]
            if overlap:
                raise AssertionError(f"Patient leakage between {a} and {b}: {len(overlap)} patients")


def split_summary(df: pd.DataFrame, labels: list[str] = NIH_LABELS) -> dict:
    out = {}
    for s, g in df.groupby("split"):
        out[s] = {"images": int(len(g)), "patients": int(g.patient_id.nunique()),
                  "positives": {l: int(g[l].sum()) for l in labels}}
    return out


# ─────────────────────────────────────────── cache ───────────────────────────────────────────

def build_cache(df: pd.DataFrame, image_paths: dict[str, Path], out_dir: str | Path, size: int,
                use_clahe: bool = False, workers: int = 4) -> Path:
    """Preprocess every image once to a (N, size, size) uint8 memmap.

    Decoding 1024² PNGs is the bottleneck on cloud notebooks (4 vCPUs); caching makes an
    epoch GPU-bound. ~5.6 GB at 224 px, ~7.3 GB at 256 px for the full dataset.
    """
    from concurrent.futures import ThreadPoolExecutor

    from PIL import Image

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    mm_path = out_dir / f"images_{size}{'_clahe' if use_clahe else ''}.u8"
    done_flag = mm_path.with_suffix(".done")
    order = df["image"].tolist()
    order_file = out_dir / f"{mm_path.stem}.order.json"
    # A finished cache is only reusable if it was built for exactly this image order;
    # otherwise rows would silently pair images with another image's labels.
    # (v2.0 caches wrote order.json *before* checking the done flag, so it cannot vouch for
    # the cached rows; such caches are rebuilt once.)
    if done_flag.exists() and order_file.exists() and json.loads(order_file.read_text()) == order:
        return mm_path
    done_flag.unlink(missing_ok=True)
    order_file.write_text(json.dumps(order))

    mm = np.memmap(mm_path, dtype=np.uint8, mode="w+", shape=(len(order), size, size))

    def work(i_name):
        i, name = i_name
        arr = np.asarray(Image.open(image_paths[name]).convert("L"), dtype=np.float32) / 255.0
        mm[i] = (preprocess(arr, size, use_clahe) * 255).round().astype(np.uint8)

    from tqdm import tqdm

    with ThreadPoolExecutor(max(1, workers)) as ex:
        list(tqdm(ex.map(work, enumerate(order)), total=len(order), desc=f"cache {size}px"))
    mm.flush()
    done_flag.touch()
    return mm_path


# ─────────────────────────────────────────── datasets ───────────────────────────────────────────

@dataclass
class AugConfig:
    rrc_scale: tuple[float, float] = (0.8, 1.0)
    rotate_deg: float = 10.0
    translate: float = 0.06
    brightness: float = 0.15
    contrast: float = 0.15
    gamma: tuple[float, float] = (0.85, 1.15)
    hflip: bool = False  # off by default: horizontal flips destroy laterality


def build_train_transform(size: int, cfg: AugConfig = AugConfig()):
    from torchvision.transforms import v2

    ops = [
        v2.RandomResizedCrop(size, scale=cfg.rrc_scale, ratio=(0.9, 1.1), antialias=True),
        v2.RandomAffine(degrees=cfg.rotate_deg, translate=(cfg.translate, cfg.translate)),
        v2.ColorJitter(brightness=cfg.brightness, contrast=cfg.contrast),
    ]
    if cfg.hflip:
        ops.append(v2.RandomHorizontalFlip())
    tf = v2.Compose(ops)

    def apply(x: torch.Tensor) -> torch.Tensor:
        x = tf(x)
        g = float(torch.empty(1).uniform_(*cfg.gamma))  # torch RNG is seeded per DataLoader worker
        return x.clamp(0, 1) ** g

    return apply


class MemmapDataset(Dataset):
    """Reads pre-processed uint8 images from the cache; returns (x01[1,S,S], y[L], idx)."""

    def __init__(self, mm_path: str | Path, cache_size: int, rows: np.ndarray, targets: np.ndarray,
                 out_size: int, transform=None):
        self.mm_path, self.cache_size = str(mm_path), cache_size
        self.rows, self.targets = rows, targets.astype(np.float32)
        self.out_size, self.transform = out_size, transform
        self._mm = None

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, i):
        if self._mm is None:  # opened lazily per worker process
            n = Path(self.mm_path).stat().st_size // (self.cache_size ** 2)
            self._mm = np.memmap(self.mm_path, dtype=np.uint8, mode="r", shape=(n, self.cache_size, self.cache_size))
        x = torch.from_numpy(np.array(self._mm[self.rows[i]], dtype=np.float32) / 255.0)[None]
        if self.transform is not None:
            x = self.transform(x)
        elif self.cache_size != self.out_size:
            x = torch.nn.functional.interpolate(x[None], size=self.out_size, mode="bilinear",
                                                antialias=True, align_corners=False)[0]
        return x, torch.from_numpy(self.targets[i]), i


class SyntheticCXRDataset(Dataset):
    """Procedurally generated 'radiograph-like' images for **pipeline smoke tests only**.

    Labels are a deterministic function of drawn blobs so a model can learn something,
    which lets tests check that the training loop reduces loss. Never used for metrics.
    """

    def __init__(self, n: int = 64, size: int = 64, labels: list[str] = NIH_LABELS, seed: int = 0):
        rng = np.random.default_rng(seed)
        self.size, self.L = size, len(labels)
        self.y = (rng.random((n, self.L)) < 0.15).astype(np.float32)
        self.seeds = rng.integers(0, 2**31, n)
        self.patient_ids = np.arange(n) // 2

    def __len__(self):
        return len(self.y)

    def __getitem__(self, i):
        rng = np.random.default_rng(int(self.seeds[i]))
        s = self.size
        yy, xx = np.mgrid[0:s, 0:s] / s
        img = 0.25 + 0.05 * rng.standard_normal((s, s))
        for cx in (0.3, 0.7):  # two "lung fields"
            img += 0.35 * np.exp(-(((xx - cx) / 0.15) ** 2 + ((yy - 0.5) / 0.3) ** 2))
        for k in np.flatnonzero(self.y[i]):  # one blob per positive label, at label-specific spot
            cx, cy = 0.2 + 0.6 * ((k * 37) % 14) / 14, 0.2 + 0.6 * ((k * 11) % 14) / 14
            img -= 0.3 * np.exp(-(((xx - cx) / 0.06) ** 2 + ((yy - cy) / 0.06) ** 2))
        x = torch.from_numpy(np.clip(img, 0, 1).astype(np.float32))[None]
        return x, torch.from_numpy(self.y[i]), i
