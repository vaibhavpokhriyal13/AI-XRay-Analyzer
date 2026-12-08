"""Model adapters with a uniform interface used by training, Grad-CAM and serving.

Every adapter takes a single-channel image tensor in [0, 1] of shape (B, 1, S, S) and
exposes the network as two halves so Grad-CAM needs no forward/backward hooks:

    fmap   = adapter.forward_features(adapter.normalize(x01))   # (B, C, h, w)
    logits = adapter.forward_head(fmap)                          # (B, L)
    probs  = adapter.logits_to_probs(logits)                     # calibrated, (B, L)

``thresholds`` gives the per-label operating point on the probability scale.
"""

from __future__ import annotations

import math
from pathlib import Path

import torch
import torch.nn as nn
import torch.nn.functional as F

from .labels import NIH_LABELS

IMAGENET_GRAY_MEAN, IMAGENET_GRAY_STD = 0.449, 0.226


class ClassifierAdapter(nn.Module):
    name: str = "model"
    labels: list[str]
    input_size: int = 224
    mc_dropout_p: float = 0.0
    description: str = ""
    provenance: dict = {}

    def normalize(self, x01: torch.Tensor) -> torch.Tensor:  # pragma: no cover - abstract
        raise NotImplementedError

    def forward_features(self, x: torch.Tensor) -> torch.Tensor:  # pragma: no cover
        raise NotImplementedError

    def forward_head(self, fmap: torch.Tensor, mc: bool = False) -> torch.Tensor:  # pragma: no cover
        raise NotImplementedError

    def logits_to_probs(self, logits: torch.Tensor) -> torch.Tensor:  # pragma: no cover
        raise NotImplementedError

    @property
    def thresholds(self) -> torch.Tensor:  # pragma: no cover
        raise NotImplementedError

    @property
    def valid_mask(self) -> torch.Tensor:
        """Which outputs are meaningful (some pretrained models leave labels untrained)."""
        return torch.ones(len(self.labels), dtype=torch.bool)

    def forward(self, x01: torch.Tensor, mc: bool = False) -> torch.Tensor:
        return self.forward_head(self.forward_features(self.normalize(x01)), mc=mc)


# ─────────────────────────────── TorchXRayVision (pretrained) ───────────────────────────────

XRV_PROVENANCE = {
    "all": "NIH, CheXpert, MIMIC-CXR, PadChest, RSNA, Google, OpenI, Kaggle (8 datasets)",
    "nih": "NIH ChestX-ray14",
    "chex": "CheXpert (Stanford)",
    "mimic_ch": "MIMIC-CXR (CheXpert labeler)",
    "mimic_nb": "MIMIC-CXR (NegBio labeler)",
    "pc": "PadChest (Spain)",
    "rsna": "RSNA Pneumonia Challenge",
}


class XRVDenseNetAdapter(ClassifierAdapter):
    """Wraps a TorchXRayVision DenseNet-121 (Cohen et al., MIDL 2022).

    These outputs are *operating-point normalised* by the library (op_norm) so that 0.5
    corresponds to each label's published operating threshold. They are not
    temperature-calibrated on our data.
    """

    def __init__(self, weights: str = "all"):
        super().__init__()
        import torchxrayvision as xrv

        key = weights.replace("densenet121-res224-", "")
        self.m = xrv.models.DenseNet(weights=f"densenet121-res224-{key}")
        self.m.eval()
        self.name = f"xrv-densenet121-{key}"
        self.labels = list(self.m.pathologies)
        self.input_size = 224
        self.description = "DenseNet-121, TorchXRayVision pretrained weights"
        self.provenance = {
            "source": "TorchXRayVision (Cohen et al., 2022) — https://github.com/mlmed/torchxrayvision",
            "training_data": XRV_PROVENANCE.get(key, key),
            "trained_by": "third party (not this project)",
        }
        op = getattr(self.m, "op_threshs", None)
        self._op = op.detach().clone() if op is not None else None

    def normalize(self, x01):
        return x01 * 2048.0 - 1024.0

    def forward_features(self, x):
        return self.m.features(x)

    def forward_head(self, fmap, mc: bool = False):
        out = F.relu(fmap)
        out = F.adaptive_avg_pool2d(out, 1).flatten(1)
        if mc and self.mc_dropout_p > 0:
            out = F.dropout(out, p=self.mc_dropout_p, training=True)
        return self.m.classifier(out)

    def logits_to_probs(self, logits):
        p = torch.sigmoid(logits)
        if self._op is not None:
            from torchxrayvision.models import op_norm

            p = op_norm(p, self._op.to(p.device))
        return p

    @property
    def thresholds(self):
        return torch.full((len(self.labels),), 0.5)

    @property
    def valid_mask(self):
        mask = torch.tensor([bool(lbl) for lbl in self.labels])
        if self._op is not None:
            mask &= ~torch.isnan(self._op.flatten())
        return mask


# ─────────────────────────────── Trainable NeuroScan network ───────────────────────────────

ARCHS = {
    "densenet121-xrv-chex": "DenseNet-121 initialised from CheXpert-only TorchXRayVision weights",
    "densenet121-imagenet": "DenseNet-121 initialised from ImageNet (torchvision)",
    "convnext_tiny": "ConvNeXt-Tiny initialised from ImageNet-1k (timm)",
    "efficientnetv2_s": "EfficientNetV2-S initialised from ImageNet-21k→1k (timm)",
}


class NeuroScanNet(ClassifierAdapter):
    """Multi-label classifier trained by ``neuroscan.train``.

    Carries its own per-label temperature and threshold buffers so a checkpoint is
    self-describing: calibration fitted on validation travels with the weights.
    """

    def __init__(self, arch: str = "densenet121-xrv-chex", labels: list[str] | None = None,
                 input_size: int = 224, dropout: float = 0.2, pretrained: bool = True):
        super().__init__()
        if arch not in ARCHS:
            raise ValueError(f"Unknown arch {arch!r}; choose from {list(ARCHS)}")
        self.arch = arch
        self.name = f"neuroscan-{arch}"
        self.labels = list(labels or NIH_LABELS)
        self.input_size = input_size
        self.mc_dropout_p = dropout
        self.description = ARCHS[arch]
        self.provenance = {"source": "this project (neuroscan.train)", "trained_by": "this project"}
        L = len(self.labels)

        if arch == "densenet121-xrv-chex":
            import torchxrayvision as xrv

            base = xrv.models.DenseNet(weights="densenet121-res224-chex" if pretrained else None)
            self.backbone = base.features
            feat_dim = 1024
            self._norm = "xrv"
        elif arch == "densenet121-imagenet":
            import torchvision

            w = torchvision.models.DenseNet121_Weights.IMAGENET1K_V1 if pretrained else None
            self.backbone = torchvision.models.densenet121(weights=w).features
            feat_dim = 1024
            self._norm = "imagenet3"
        else:
            import timm

            timm_name = {"convnext_tiny": "convnext_tiny.fb_in1k",
                         "efficientnetv2_s": "tf_efficientnetv2_s.in21k_ft_in1k"}[arch]
            self.backbone = timm.create_model(timm_name, pretrained=pretrained, in_chans=1,
                                              num_classes=0, global_pool="")
            feat_dim = self.backbone.num_features
            self._norm = "imagenet1"

        self.dropout = nn.Dropout(dropout)
        self.classifier = nn.Linear(feat_dim, L)
        # Prior-probability bias init (~5% prevalence) stabilises early multi-label training.
        nn.init.constant_(self.classifier.bias, -math.log((1 - 0.05) / 0.05))
        # Calibration p = sigmoid(logit / temperature + calib_bias), fitted on validation.
        # Temperature-only calibration leaves calib_bias at 0.
        self.register_buffer("temperature", torch.ones(L))
        self.register_buffer("calib_bias", torch.zeros(L))
        self.register_buffer("_thresholds", torch.full((L,), 0.5))
        self.calibration_quality: dict[str, float] = {}  # per-label test ECE, filled by the engine

    def normalize(self, x01):
        if self._norm == "xrv":
            return x01 * 2048.0 - 1024.0
        x = (x01 - IMAGENET_GRAY_MEAN) / IMAGENET_GRAY_STD
        return x.repeat(1, 3, 1, 1) if self._norm == "imagenet3" else x

    def forward_features(self, x):
        if self._norm == "imagenet1":  # timm model: spatial feature map before pooling
            return self.backbone.forward_features(x)
        return self.backbone(x)

    def forward_head(self, fmap, mc: bool = False):
        out = F.adaptive_avg_pool2d(F.relu(fmap), 1).flatten(1)
        out = F.dropout(out, p=self.mc_dropout_p, training=True) if mc else self.dropout(out)
        return self.classifier(out)

    def logits_to_probs(self, logits):
        return torch.sigmoid(logits / self.temperature.clamp_min(1e-3) + self.calib_bias)

    @property
    def thresholds(self):
        return self._thresholds.detach().cpu()

    def set_calibration(self, temperature, thresholds, bias=None):
        self.temperature.copy_(torch.as_tensor(temperature, dtype=torch.float32))
        self._thresholds.copy_(torch.as_tensor(thresholds, dtype=torch.float32))
        self.calib_bias.copy_(torch.as_tensor(0.0 if bias is None else bias, dtype=torch.float32)
                              .expand_as(self.calib_bias))

    def param_groups(self, lr: float, backbone_lr_mult: float = 0.1, wd: float = 1e-4):
        return [
            {"params": self.backbone.parameters(), "lr": lr * backbone_lr_mult, "weight_decay": wd},
            {"params": self.classifier.parameters(), "lr": lr, "weight_decay": wd},
        ]


def save_checkpoint(model: NeuroScanNet, path: str | Path, extra: dict | None = None) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    torch.save({
        "format": "neuroscan-v2",
        "arch": model.arch,
        "labels": model.labels,
        "input_size": model.input_size,
        "dropout": model.mc_dropout_p,
        "state_dict": model.state_dict(),
        "extra": extra or {},
    }, path)


def load_checkpoint(path: str | Path, map_location: str = "cpu") -> NeuroScanNet:
    ckpt = torch.load(path, map_location=map_location, weights_only=False)
    if ckpt.get("format") != "neuroscan-v2":
        raise ValueError(f"{path} is not a NeuroScan v2 checkpoint")
    model = NeuroScanNet(ckpt["arch"], ckpt["labels"], ckpt["input_size"], ckpt["dropout"], pretrained=False)
    missing, unexpected = model.load_state_dict(ckpt["state_dict"], strict=False)
    # Checkpoints written before Platt calibration existed have no calib_bias (it stays 0).
    if unexpected or set(missing) - {"calib_bias"}:
        raise RuntimeError(f"{path}: missing={missing} unexpected={unexpected}")
    model.provenance = {**model.provenance, **ckpt.get("extra", {}).get("provenance", {}),
                        "checkpoint": str(Path(path).name)}
    model.eval()
    return model
