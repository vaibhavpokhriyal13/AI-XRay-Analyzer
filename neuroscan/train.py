"""Training CLI.

Full run on Kaggle (P100/T4)::

    python -m neuroscan.train --data-root /kaggle/input/data --cache-dir /kaggle/working/cache \
        --arch densenet121-xrv-chex --img-size 224 --epochs 12 --batch-size 64 --out runs/dn121_chex

Local CPU smoke test (synthetic data, proves the pipeline runs; produces no real metrics)::

    python -m neuroscan.train --synthetic --epochs 2 --img-size 64 --out runs/smoke
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import time
from pathlib import Path

import numpy as np
import torch
from torch.utils.data import DataLoader, Subset

from . import metrics as M
from .data import (MemmapDataset, SyntheticCXRDataset, build_cache, build_train_transform, index_images,
                   load_nih_metadata, patient_level_split, split_summary)
from .evaluate import calibrate_and_evaluate, predict_logits
from .labels import NIH_LABELS
from .losses import make_loss
from .models import NeuroScanNet, save_checkpoint


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="Train a NeuroScan multi-label CXR classifier")
    ap.add_argument("--data-root", type=str, help="NIH ChestX-ray14 root")
    ap.add_argument("--cache-dir", type=str, default="cache")
    ap.add_argument("--synthetic", action="store_true", help="synthetic smoke-test data (no real metrics)")
    ap.add_argument("--limit", type=int, default=0, help="use only N images (debug)")
    ap.add_argument("--arch", default="densenet121-xrv-chex")
    ap.add_argument("--img-size", type=int, default=224)
    ap.add_argument("--cache-size", type=int, default=256)
    ap.add_argument("--clahe", action="store_true")
    ap.add_argument("--loss", default="asl", choices=["asl", "bce", "wbce"])
    ap.add_argument("--calibration", default="platt", choices=["platt", "temperature"])
    ap.add_argument("--epochs", type=int, default=12)
    ap.add_argument("--freeze-epochs", type=int, default=1, help="epochs with frozen backbone")
    ap.add_argument("--batch-size", type=int, default=64)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--backbone-lr-mult", type=float, default=0.1)
    ap.add_argument("--weight-decay", type=float, default=1e-4)
    ap.add_argument("--warmup-frac", type=float, default=0.05)
    ap.add_argument("--dropout", type=float, default=0.2)
    ap.add_argument("--ema", type=float, default=0.999, help="EMA decay (0 disables)")
    ap.add_argument("--patience", type=int, default=4)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--n-boot", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--no-pretrained", action="store_true")
    ap.add_argument("--out", type=str, default="runs/exp")
    return ap.parse_args(argv)


class EMA:
    def __init__(self, model, decay):
        self.decay = decay
        self.shadow = copy.deepcopy(model).eval()
        for p in self.shadow.parameters():
            p.requires_grad_(False)

    @torch.no_grad()
    def update(self, model):
        msd = model.state_dict()
        for k, v in self.shadow.state_dict().items():
            if v.dtype.is_floating_point:
                v.mul_(self.decay).add_(msd[k].detach(), alpha=1 - self.decay)
            else:
                v.copy_(msd[k])


def build_datasets(args):
    """Returns train/val/test datasets, label list, per-split patient-id arrays, split summary."""
    labels = NIH_LABELS
    if args.synthetic:
        full = SyntheticCXRDataset(n=args.limit or 256, size=args.img_size, labels=labels, seed=args.seed)
        n = len(full)
        pid = full.patient_ids
        rng = np.random.default_rng(args.seed)
        upids = rng.permutation(np.unique(pid))
        cut1, cut2 = int(0.7 * len(upids)), int(0.85 * len(upids))
        sets = {"train": upids[:cut1], "val": upids[cut1:cut2], "test": upids[cut2:]}
        idx = {k: np.flatnonzero(np.isin(pid, v)) for k, v in sets.items()}
        ds = {k: Subset(full, v) for k, v in idx.items()}
        groups = {k: pid[v] for k, v in idx.items()}
        targets = {k: full.y[v] for k, v in idx.items()}
        summary = {k: {"images": int(len(v)), "patients": int(len(sets[k]))} for k, v in idx.items()}
        summary["note"] = "SYNTHETIC smoke-test data — metrics are meaningless"
        assert n == sum(len(v) for v in idx.values())
        return ds, labels, groups, targets, summary

    root = Path(args.data_root)
    df = load_nih_metadata(root, labels)
    paths = index_images(root)
    df = df[df.image.isin(paths)].reset_index(drop=True)
    if args.limit:
        keep = df.patient_id.drop_duplicates().sample(frac=1, random_state=args.seed)
        cum = df.groupby("patient_id").size().loc[keep].cumsum()
        df = df[df.patient_id.isin(cum[cum <= args.limit].index)].reset_index(drop=True)
    df = patient_level_split(df, root, seed=args.seed)
    mm = build_cache(df, paths, args.cache_dir, args.cache_size, args.clahe, args.workers)

    y = df[labels].to_numpy(np.float32)
    ds, groups, targets = {}, {}, {}
    for s in ("train", "val", "test"):
        rows = np.flatnonzero(df.split.values == s)
        tf = build_train_transform(args.img_size) if s == "train" else None
        ds[s] = MemmapDataset(mm, args.cache_size, rows, y[rows], args.img_size, tf)
        groups[s] = df.patient_id.values[rows]
        targets[s] = y[rows]
    df[["image", "patient_id", "split"]].to_csv(Path(args.out) / "split.csv", index=False)
    return ds, labels, groups, targets, split_summary(df, labels)


def cosine_with_warmup(step, total, warmup):
    if step < warmup:
        return (step + 1) / max(1, warmup)
    return 0.5 * (1 + math.cos(math.pi * (step - warmup) / max(1, total - warmup)))


def main(argv=None):
    args = parse_args(argv)
    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"[neuroscan] device={device} arch={args.arch} out={out}")

    ds, labels, groups, targets, summary = build_datasets(args)
    (out / "split_summary.json").write_text(json.dumps(summary, indent=2))
    print("[neuroscan] split:", {k: v for k, v in summary.items() if k in ("train", "val", "test")})

    pin = device == "cuda"
    dl_train = DataLoader(ds["train"], args.batch_size, shuffle=True, num_workers=args.workers,
                          pin_memory=pin, drop_last=len(ds["train"]) > args.batch_size,
                          persistent_workers=args.workers > 0)
    dl_val = DataLoader(ds["val"], args.batch_size * 2, num_workers=args.workers, pin_memory=pin)
    dl_test = DataLoader(ds["test"], args.batch_size * 2, num_workers=args.workers, pin_memory=pin)

    model = NeuroScanNet(args.arch, labels, args.img_size, args.dropout, pretrained=not args.no_pretrained).to(device)
    loss_fn = make_loss(args.loss, targets["train"]).to(device)
    opt = torch.optim.AdamW(model.param_groups(args.lr, args.backbone_lr_mult, args.weight_decay))
    base_lrs = [g["lr"] for g in opt.param_groups]
    total = args.epochs * len(dl_train)
    warm = int(args.warmup_frac * total)
    scaler = torch.amp.GradScaler(enabled=device == "cuda")
    ema = EMA(model, args.ema) if args.ema > 0 else None

    history, best, best_epoch, step = [], -1.0, -1, 0
    for epoch in range(args.epochs):
        frozen = epoch < args.freeze_epochs
        for p in model.backbone.parameters():
            p.requires_grad_(not frozen)
        model.train()
        if frozen:  # keep BatchNorm statistics fixed while the backbone is frozen
            model.backbone.eval()
        t0, run_loss, nb = time.time(), 0.0, 0
        for x, y, _ in dl_train:
            x, y = x.to(device, non_blocking=True), y.to(device, non_blocking=True)
            f = cosine_with_warmup(step, total, warm)
            for g, lr0 in zip(opt.param_groups, base_lrs):
                g["lr"] = lr0 * f
            with torch.autocast(device_type=device, dtype=torch.float16, enabled=device == "cuda"):
                loss = loss_fn(model(x), y)
            opt.zero_grad(set_to_none=True)
            scaler.scale(loss).backward()
            scaler.unscale_(opt)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 5.0)
            scaler.step(opt)
            scaler.update()
            if ema:
                ema.update(model)
            run_loss += float(loss)
            nb += 1
            step += 1

        eval_model = ema.shadow if ema else model
        logits_v, y_v = predict_logits(eval_model, dl_val, device)
        au = M.auroc(y_v, 1 / (1 + np.exp(-logits_v)))
        mean_au = M.mean_ignore_none(au) or 0.0
        rec = {"epoch": epoch + 1, "train_loss": run_loss / max(nb, 1), "val_macro_auroc": mean_au,
               "val_auroc": dict(zip(labels, au)), "frozen_backbone": frozen, "seconds": time.time() - t0}
        history.append(rec)
        print(f"[epoch {epoch + 1}/{args.epochs}] loss={rec['train_loss']:.4f} val_mAUROC={mean_au:.4f} "
              f"({rec['seconds']:.0f}s){' [frozen]' if frozen else ''}")
        (out / "history.json").write_text(json.dumps(history, indent=2))

        if mean_au > best:
            best, best_epoch = mean_au, epoch + 1
            save_checkpoint(eval_model, out / "best.pt", {"epoch": best_epoch, "val_macro_auroc": best,
                                                          "args": vars(args)})
        elif epoch + 1 - best_epoch >= args.patience:
            print(f"[neuroscan] early stopping (no val improvement for {args.patience} epochs)")
            break

    print(f"[neuroscan] best epoch {best_epoch} val mAUROC={best:.4f}; calibrating + evaluating on test …")
    results = calibrate_and_evaluate(out / "best.pt", dl_val, dl_test, groups["val"], groups["test"], device,
                                     n_boot=args.n_boot, synthetic=args.synthetic, split_summary=summary,
                                     calibration=args.calibration)
    print(f"[neuroscan] TEST macro AUROC = {results['test']['macro_auroc']:.4f} "
          f"(95% CI {results['test']['macro_auroc_ci95']}) — written to {out / 'metrics.json'}")


if __name__ == "__main__":
    main()
