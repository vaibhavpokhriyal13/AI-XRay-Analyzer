"""Trained-run selection (validation-only) and the selective-prediction analysis."""

import json

import numpy as np
import pytest

from neuroscan.engine import select_trained_run
from neuroscan.selective import analyse, op_norm


def _run(wdir, name, val_auroc, test_auroc=0.5, synthetic=False):
    d = wdir / name
    d.mkdir(parents=True)
    (d / "best.pt").write_bytes(b"")
    (d / "metrics.json").write_text(json.dumps({"synthetic_smoke_test": synthetic,
                                                "validation": {"macro_auroc": val_auroc},
                                                "test": {"macro_auroc": test_auroc}}))


def test_selects_best_validation_not_test(tmp_path):
    _run(tmp_path, "a_run", val_auroc=0.77, test_auroc=0.90)  # better on test — must not matter
    _run(tmp_path, "b_run", val_auroc=0.80, test_auroc=0.70)
    name, why = select_trained_run(tmp_path)
    assert name == "b_run" and "validation" in why


def test_selection_ignores_smoke_tests_and_honours_override(tmp_path):
    _run(tmp_path, "real", val_auroc=0.70)
    _run(tmp_path, "smoke", val_auroc=0.99, synthetic=True)
    assert select_trained_run(tmp_path)[0] == "real"
    assert select_trained_run(tmp_path, "smoke")[0] == "smoke"
    with pytest.raises(RuntimeError):
        select_trained_run(tmp_path, "missing")
    assert select_trained_run(tmp_path / "empty")[0] is None


def test_op_norm_maps_threshold_to_half():
    thr = np.array([0.1, 0.7])
    assert np.allclose(op_norm(thr[None], thr), 0.5)
    assert np.allclose(op_norm(np.array([[0.0, 1.0]]), thr), [[0.0, 1.0]])


def test_selective_prediction_on_informative_scores():
    rng = np.random.default_rng(0)
    n = 4000
    y = (rng.random((n, 2)) < 0.3).astype(int)
    p = np.clip(0.3 + 0.35 * (y - 0.3) + 0.2 * rng.standard_normal((n, 2)), 0, 1)
    r = analyse(y, p, np.array([0.3, 0.3]), ["A", "B"], coverages=(1.0, 0.8, 0.5))
    # Errors concentrate near the threshold, so deferring low-margin images helps.
    assert r["macro_error_detection_auroc"] > 0.7
    errs = [c["error_rate"] for c in r["macro_risk_coverage"]]
    assert errs[0] > errs[1] > errs[2]
    assert r["per_label"]["A"]["risk_coverage"][0]["n_kept"] == n
