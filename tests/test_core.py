"""Fast unit tests (no model downloads). Run: python -m pytest -q"""

import io

import numpy as np
import pandas as pd
import pytest
import torch

from neuroscan import metrics as M
from neuroscan.data import SyntheticCXRDataset, assert_patient_disjoint, patient_level_split
from neuroscan.imaging import load_image, preprocess
from neuroscan.labels import NIH_LABELS
from neuroscan.quality import image_checks, summarise
from neuroscan.report import build_report
from neuroscan.xai import cam_to_boxes, iou, pointing_game_hit


# ───────────────────────── data / leakage ─────────────────────────

def _fake_meta(n_patients=200, per=3, seed=0):
    rng = np.random.default_rng(seed)
    rows = []
    for p in range(n_patients):
        for k in range(rng.integers(1, per + 1)):
            rows.append({"image": f"{p:05d}_{k:03d}.png", "patient_id": p})
    df = pd.DataFrame(rows)
    for l in NIH_LABELS:
        df[l] = (rng.random(len(df)) < 0.1).astype(int)
    return df


def test_patient_level_split_is_disjoint_and_complete():
    df = patient_level_split(_fake_meta())
    assert set(df.split) == {"train", "val", "test"}
    assert_patient_disjoint(df)
    tr = set(df.patient_id[df.split == "train"])
    assert tr.isdisjoint(df.patient_id[df.split == "test"])
    assert tr.isdisjoint(df.patient_id[df.split == "val"])


def test_leakage_detector_fires():
    df = pd.DataFrame({"patient_id": [1, 1, 2], "split": ["train", "test", "val"]})
    with pytest.raises(AssertionError):
        assert_patient_disjoint(df)


def test_synthetic_dataset_shapes():
    ds = SyntheticCXRDataset(n=4, size=32)
    x, y, i = ds[0]
    assert x.shape == (1, 32, 32) and y.shape == (len(NIH_LABELS),) and 0 <= x.min() and x.max() <= 1


# ───────────────────────── metrics ─────────────────────────

def test_auroc_and_none_for_single_class():
    y = np.array([[0, 0], [0, 0], [1, 0], [1, 0]])
    p = np.array([[0.1, 0.3], [0.2, 0.2], [0.8, 0.1], [0.9, 0.4]])
    au = M.auroc(y, p)
    assert au[0] == 1.0 and au[1] is None


def test_patient_bootstrap_ci_brackets_point_estimate():
    rng = np.random.default_rng(0)
    y = (rng.random((400, 2)) < 0.3).astype(int)
    p = np.clip(y * 0.4 + rng.random((400, 2)) * 0.6, 0, 1)
    groups = np.repeat(np.arange(200), 2)
    ci = M.bootstrap_ci(y, p, groups, n_boot=200)
    au = M.auroc(y, p)
    for j in range(2):
        lo, hi = ci["per_label"][j]
        assert lo <= au[j] <= hi
    assert ci["unit"] == "patient"


def test_temperature_scaling_recovers_known_temperature():
    rng = np.random.default_rng(1)
    z_true = rng.normal(0, 2, (5000, 1))
    y = (rng.random((5000, 1)) < 1 / (1 + np.exp(-z_true))).astype(float)
    T = M.fit_temperature(z_true * 3.0, y)  # logits over-confident by 3x
    assert abs(T[0] - 3.0) < 0.3


def test_youden_threshold_separates():
    y = np.array([[0], [0], [0], [1], [1], [1]])
    p = np.array([[0.1], [0.2], [0.3], [0.6], [0.7], [0.8]])
    th = M.youden_thresholds(y, p)
    ops = M.operating_point_metrics(y, p, th)[0]
    assert ops["sensitivity"] == 1.0 and ops["specificity"] == 1.0


def test_ece_zero_for_perfect_calibration_bins():
    y = np.array([[1], [0]] * 50)
    p = np.full((100, 1), 0.5)
    assert M.expected_calibration_error(y, p)[0] == pytest.approx(0.0)


# ───────────────────────── imaging / QC ─────────────────────────

def _png_bytes(arr_u8, mode="L"):
    from PIL import Image

    buf = io.BytesIO()
    Image.fromarray(arr_u8, mode).save(buf, format="PNG")
    return buf.getvalue()


def test_colour_photo_fails_qc():
    rgb = np.zeros((300, 300, 3), np.uint8)
    rgb[..., 0] = 200
    rgb[..., 1] = np.linspace(0, 255, 300, dtype=np.uint8)
    qc = summarise(image_checks(load_image(_png_bytes(rgb, "RGB"))))
    assert "grayscale" in qc["blocking"]


def test_dicom_monochrome1_is_inverted():
    pydicom = pytest.importorskip("pydicom")
    from pydicom.dataset import FileDataset, FileMetaDataset
    from pydicom.uid import ExplicitVRLittleEndian, generate_uid

    meta = FileMetaDataset()
    meta.TransferSyntaxUID = ExplicitVRLittleEndian
    meta.MediaStorageSOPClassUID = generate_uid()
    meta.MediaStorageSOPInstanceUID = generate_uid()
    ds = FileDataset(None, {}, file_meta=meta, preamble=b"\0" * 128)
    arr = np.tile(np.linspace(0, 4095, 64, dtype=np.uint16), (64, 1))
    ds.Rows, ds.Columns, ds.BitsAllocated, ds.BitsStored, ds.HighBit = 64, 64, 16, 12, 11
    ds.SamplesPerPixel, ds.PixelRepresentation = 1, 0
    ds.PhotometricInterpretation, ds.Modality, ds.ViewPosition = "MONOCHROME1", "DX", "AP"
    ds.PatientName = "SHOULD^NOT^LEAK"
    ds.PixelData = arr.tobytes()
    buf = io.BytesIO()
    ds.save_as(buf, enforce_file_format=True)
    img = load_image(buf.getvalue())
    assert img.source_format == "dicom"
    assert img.array[:, 0].mean() > img.array[:, -1].mean()  # inverted
    assert "PatientName" not in img.metadata and img.metadata["ViewPosition"] == "AP"


def test_preprocess_center_crops_to_square():
    out = preprocess(np.random.rand(300, 200).astype(np.float32), 64)
    assert out.shape == (64, 64)


# ───────────────────────── XAI ─────────────────────────

def test_cam_to_boxes_finds_blob_and_pointing_game():
    cam = np.zeros((100, 100), np.float32)
    cam[20:40, 60:90] = 1.0
    boxes = cam_to_boxes(cam)
    assert len(boxes) == 1
    b = boxes[0]
    assert iou(b, (0.6, 0.2, 0.3, 0.2)) > 0.9
    assert pointing_game_hit(cam, (0.55, 0.15, 0.4, 0.3))


def test_gradcam_on_untrained_network_shapes():
    from neuroscan.models import NeuroScanNet
    from neuroscan.xai import class_activation_maps

    torch.manual_seed(0)
    m = NeuroScanNet("densenet121-imagenet", pretrained=False, input_size=64).eval()
    x = torch.rand(1, 1, 64, 64)
    cams = class_activation_maps(m, x, [0, 3], out_size=64)
    for c in (0, 3):
        assert cams[c]["map"].shape == (64, 64)
        assert 0 <= cams[c]["map"].min() and cams[c]["map"].max() <= 1.0 + 1e-6


# ───────────────────────── report grounding ─────────────────────────

def _finding(label, score, status, regions=None):
    return {"label": label, "display": label, "system": None, "score": score, "std": 0.02,
            "interval": [score - 0.02, score + 0.02], "status": status, "regions": regions or [],
            "member_scores": {"m": score}, "disagreement": False}


QC_OK = {"overall": "pass", "checks": [], "blocking": []}


def test_report_only_mentions_flagged_findings_as_present():
    fs = [_finding("Effusion", 0.8, "positive", [{"zone": "right_lower", "name": "right lower zone", "fraction": 0.7}]),
          _finding("Mass", 0.52, "indeterminate"), _finding("Pneumothorax", 0.1, "negative")]
    r = build_report(fs, QC_OK, None, {"summary": "test"})
    present = [s for sec in r["sections"] for s in sec["statements"] if s["status"] in ("positive", "indeterminate")]
    assert {s["label"] for s in present} == {"Effusion", "Mass"}
    assert "right lower zone" in r["text"]
    assert r["triage"]["level"] == "abnormal"
    assert all("evidence" in s for sec in r["sections"] for s in sec["statements"])


def test_report_negative_study_does_not_claim_normal():
    fs = [_finding(l, 0.2, "negative") for l in NIH_LABELS]
    r = build_report(fs, QC_OK, None, {"summary": "test"})
    assert r["triage"]["level"] == "no_finding_detected"
    assert "does not exclude disease" in r["impression"][0]["text"]
    assert "normal" not in r["impression"][0]["text"].lower().replace("abnormality", "")


def test_pneumothorax_is_triaged_urgent():
    r = build_report([_finding("Pneumothorax", 0.8, "positive")], QC_OK, None, {"summary": "t"})
    assert r["triage"]["level"] == "urgent" and r["impression"][0]["priority"] == "urgent"


def test_ctr_discordance_is_reported():
    anatomy = {"measurements": {"ctr": {"value": 0.42, "heart_width_px": 100, "thoracic_width_px": 238}}}
    r = build_report([_finding("Cardiomegaly", 0.8, "positive")], QC_OK, anatomy, {"summary": "t"})
    assert "Discordance" in r["text"]
