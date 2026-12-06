"""Quantitative weakly-supervised localization benchmark on NIH expert bounding boxes.

    python -m neuroscan.localization --data-root /kaggle/input/data --checkpoint runs/x/best.pt \
        --split-csv runs/x/split.csv --out runs/x/localization.json

Metrics per class (Wang et al. 2017; Zhang et al. 2018 "pointing game"):
  * pointing-game hit rate — heatmap maximum lies inside the expert box
  * IoU of the best heatmap-derived box with the expert box, and accuracy at IoU ≥ 0.1/0.25/0.5

Only images in the **test** split are scored when ``--split-csv`` is given. Evaluating a
model on images it was trained on (e.g. TorchXRayVision ``all``/``nih`` weights on NIH)
is flagged as contaminated in the output.
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from PIL import Image

from .imaging import preprocess
from .labels import BBOX_NAME_TO_LABEL
from .models import XRVDenseNetAdapter, load_checkpoint
from .xai import cam_to_boxes, class_activation_maps, iou, pointing_game_hit


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-root", required=True)
    ap.add_argument("--checkpoint", help="NeuroScan checkpoint; omit to use --xrv weights")
    ap.add_argument("--xrv", default=None, help="TorchXRayVision weights key, e.g. chex")
    ap.add_argument("--split-csv", help="split.csv from training; restricts to test images")
    ap.add_argument("--method", default="gradcam++")
    ap.add_argument("--out", default="localization.json")
    args = ap.parse_args(argv)

    root = Path(args.data_root)
    model = load_checkpoint(args.checkpoint) if args.checkpoint else XRVDenseNetAdapter(args.xrv or "chex")
    contaminated = (not args.checkpoint) and (args.xrv or "chex") in ("all", "nih")

    bb = pd.read_csv(root / "BBox_List_2017.csv")
    bb = bb.rename(columns={"Image Index": "image", "Finding Label": "label", "Bbox [x": "x", "h]": "h"})
    bb["label"] = bb["label"].replace(BBOX_NAME_TO_LABEL)
    if args.split_csv:
        split = pd.read_csv(args.split_csv)
        bb = bb[bb.image.isin(set(split.loc[split.split == "test", "image"]))]
    paths = {p.name: p for p in root.glob("images*/**/*.png")}

    per = defaultdict(lambda: {"n": 0, "hits": 0, "ious": []})
    for _, r in bb.iterrows():
        if r.label not in model.labels or r.image not in paths:
            continue
        arr = np.asarray(Image.open(paths[r.image]).convert("L"), dtype=np.float32) / 255.0
        H, W = arr.shape  # NIH images are square 1024², so centre-crop is the identity
        x = torch.from_numpy(preprocess(arr, model.input_size))[None, None]
        c = model.labels.index(r.label)
        with torch.enable_grad():
            cam = class_activation_maps(model, x, [c], method=args.method, out_size=256)[c]["map"]
        gt = (r.x / W, r.y / H, r.w / W, r.h / H)
        boxes = cam_to_boxes(cam, max_boxes=5)
        d = per[r.label]
        d["n"] += 1
        d["hits"] += int(pointing_game_hit(cam, gt))
        d["ious"].append(max((iou(b, gt) for b in boxes), default=0.0))

    res = {"method": args.method, "model": model.name, "contaminated_with_nih_training": contaminated,
           "n_boxes": sum(d["n"] for d in per.values()), "per_class": {}}
    for lbl, d in sorted(per.items()):
        ious = np.array(d["ious"])
        res["per_class"][lbl] = {"n": d["n"], "pointing_game": d["hits"] / d["n"], "mean_iou": float(ious.mean()),
                                 **{f"acc_iou@{t}": float((ious >= t).mean()) for t in (0.1, 0.25, 0.5)}}
    if per:
        res["macro_pointing_game"] = float(np.mean([v["pointing_game"] for v in res["per_class"].values()]))
    Path(args.out).write_text(json.dumps(res, indent=2))
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
