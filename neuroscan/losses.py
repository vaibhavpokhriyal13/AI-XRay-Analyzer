"""Loss functions for imbalanced, noisily-labelled multi-label classification."""

from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F


class AsymmetricLoss(nn.Module):
    """Asymmetric Loss (Ridnik et al., ICCV 2021).

    Down-weights easy negatives (gamma_neg) and hard-thresholds very easy negatives via
    probability shifting (clip), which also discards some mislabeled negatives — useful
    for NLP-mined NIH labels where many "negatives" are missed positives.
    """

    def __init__(self, gamma_neg: float = 4.0, gamma_pos: float = 0.0, clip: float = 0.05, eps: float = 1e-8):
        super().__init__()
        self.gamma_neg, self.gamma_pos, self.clip, self.eps = gamma_neg, gamma_pos, clip, eps

    def forward(self, logits: torch.Tensor, y: torch.Tensor) -> torch.Tensor:
        p = torch.sigmoid(logits.float())
        p_neg = (1 - p + self.clip).clamp(max=1) if self.clip > 0 else 1 - p
        loss_pos = y * torch.log(p.clamp(min=self.eps))
        loss_neg = (1 - y) * torch.log(p_neg.clamp(min=self.eps))
        loss = loss_pos + loss_neg
        with torch.no_grad():
            pt = p * y + p_neg * (1 - y)
            gamma = self.gamma_pos * y + self.gamma_neg * (1 - y)
            w = torch.pow(1 - pt, gamma)
        return -(loss * w).sum(1).mean()


class WeightedBCE(nn.Module):
    """BCE with per-label positive weights (neg/pos ratio, capped)."""

    def __init__(self, pos_weight: torch.Tensor):
        super().__init__()
        self.register_buffer("pos_weight", pos_weight)

    def forward(self, logits, y):
        return F.binary_cross_entropy_with_logits(logits.float(), y, pos_weight=self.pos_weight)


def make_loss(name: str, train_targets) -> nn.Module:
    if name == "asl":
        return AsymmetricLoss()
    if name == "bce":
        return nn.BCEWithLogitsLoss()
    if name == "wbce":
        t = torch.as_tensor(train_targets, dtype=torch.float32)
        pos = t.sum(0).clamp(min=1)
        return WeightedBCE(((len(t) - pos) / pos).clamp(max=50))
    raise ValueError(name)
