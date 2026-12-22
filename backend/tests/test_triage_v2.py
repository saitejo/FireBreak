import importlib.util
from pathlib import Path
import sys

folder = Path(__file__).resolve().parents[2] / "experiments"
sys.path.insert(0, str(folder))
try:
    spec = importlib.util.spec_from_file_location("offline_triage_v2", folder / "triage_v2.py")
    v2 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(v2)
finally:
    sys.path.pop(0)


def test_calibration_preserves_order():
    a, c = v2.calibrate([-2, -1, 0, 1, 2], [0, 0, 1, 1, 1])
    assert c >= .01
    assert v2.t1.sigmoid(a - c) < v2.t1.sigmoid(a + c)


def test_fit_rejects_holdout():
    rows = v2.t1.generate(1907)
    try:
        v2.fit(rows)
    except ValueError:
        pass
    else:
        raise AssertionError("holdout must be rejected")


def test_temporal_fit_and_prediction():
    rows = v2.t1.generate(1907)
    fitted = v2.fit([r for r in rows if r[0] < 16])
    weights, a, c = fitted
    assert len(weights) == 6 and c >= .01
    assert all(0 <= v2.predict(x, fitted) <= 1 for _, x, _ in rows[1280:])
