"""End-to-end test of the *real* NIH code path on a miniature dataset laid out exactly like
Kaggle's ``nih-chest-xrays/data`` mount: CSV parsing → official split → memmap cache →
training → calibration → test metrics → localization benchmark."""

import json

import numpy as np
import pandas as pd
from PIL import Image

from neuroscan.data import SyntheticCXRDataset
from neuroscan.labels import NIH_LABELS


def _make_fake_nih(root, n_patients=40, per_patient=2):
    ds = SyntheticCXRDataset(n=n_patients * per_patient, size=64, seed=3)
    img_dir = root / "images_001" / "images"
    img_dir.mkdir(parents=True)
    rows, bbox = [], []
    for i in range(len(ds)):
        pid = i // per_patient + 1
        name = f"{pid:08d}_{i % per_patient:03d}.png"
        x, y, _ = ds[i]
        Image.fromarray((x[0].numpy() * 255).astype(np.uint8)).save(img_dir / name)
        labels = [l for l, v in zip(NIH_LABELS, y.numpy()) if v] or ["No Finding"]
        rows.append({"Image Index": name, "Finding Labels": "|".join(labels), "Follow-up #": i % per_patient,
                     "Patient ID": pid, "Patient Age": 50, "Patient Gender": "M", "View Position": "PA"})
        if "Effusion" in labels:
            bbox.append({"Image Index": name, "Finding Label": "Effusion", "Bbox [x": 10, "y": 10, "w": 20, "h]": 20})
    df = pd.DataFrame(rows)
    df.to_csv(root / "Data_Entry_2017.csv", index=False)
    test_patients = set(range(1, n_patients // 4 + 1))
    (root / "test_list.txt").write_text("\n".join(df.loc[df["Patient ID"].isin(test_patients), "Image Index"]))
    (root / "train_val_list.txt").write_text("\n".join(df.loc[~df["Patient ID"].isin(test_patients), "Image Index"]))
    pd.DataFrame(bbox or [{"Image Index": rows[0]["Image Index"], "Finding Label": "Effusion", "Bbox [x": 1,
                           "y": 1, "w": 5, "h]": 5}]).to_csv(root / "BBox_List_2017.csv", index=False)
    return test_patients


def test_nih_layout_train_eval_localize(tmp_path):
    from neuroscan.localization import main as loc_main
    from neuroscan.train import main as train_main

    root = tmp_path / "data"
    root.mkdir()
    test_patients = _make_fake_nih(root)
    out = tmp_path / "run"
    train_main(["--data-root", str(root), "--cache-dir", str(tmp_path / "cache"), "--cache-size", "40",
                "--img-size", "32", "--epochs", "1", "--batch-size", "8", "--workers", "0", "--n-boot", "20",
                "--arch", "densenet121-imagenet", "--no-pretrained", "--ema", "0", "--out", str(out)])

    split = pd.read_csv(out / "split.csv")
    # official test list honoured, and no patient crosses splits
    assert set(split.loc[split.split == "test", "patient_id"]) == test_patients
    for a, b in (("train", "val"), ("train", "test"), ("val", "test")):
        assert not set(split.patient_id[split.split == a]) & set(split.patient_id[split.split == b])

    m = json.loads((out / "metrics.json").read_text())
    assert m["synthetic_smoke_test"] is False  # real code path (tiny fake data — numbers meaningless)
    assert m["test"]["n_patients"] == len(test_patients)
    assert set(m["test"]["per_label"]) == set(NIH_LABELS)
    assert (out / "roc_curves.png").exists() and (out / "reliability.png").exists()

    loc_main(["--data-root", str(root), "--checkpoint", str(out / "best.pt"), "--split-csv", str(out / "split.csv"),
              "--out", str(out / "localization.json")])
    loc = json.loads((out / "localization.json").read_text())
    assert loc["contaminated_with_nih_training"] is False

    # Evaluate-only re-calibration of the finished run (what the notebook does for run 1).
    from neuroscan.evaluate import main as eval_main

    first_created = m["created_utc"]
    eval_main(["--checkpoint", str(out / "best.pt"), "--data-root", str(root), "--cache-dir", str(tmp_path / "cache"),
               "--workers", "0", "--n-boot", "20", "--calibration", "temperature", "--note", "test re-run"])
    m2 = json.loads((out / "metrics.json").read_text())
    assert m2["note"] == "test re-run" and m2["calibration"]["method"] == "temperature"
    assert (out / f"metrics.{first_created.replace(':', '')}.json").exists()  # previous evaluation archived
    assert (out / "val_predictions.npz").exists() and (out / "test_predictions.npz").exists()
    assert m2["test"]["n_patients"] == m["test"]["n_patients"]
