from datetime import datetime

import numpy as np
import pytest

from ml.lte import STEP, early_warning, features, metrics, split


def test_warning_is_distinct_from_threshold_and_f1():
    actual = np.array([86, 88, 85])
    guess = np.array([87, 80, 90])
    assert metrics(actual, guess)["risk_f1"] == 0.5
    assert early_warning(guess, np.array([78, 72, 88]), 1).tolist() == [
        False,
        True,
        False,
    ]


@pytest.mark.parametrize("steps", [1, 2, 4])
def test_partitions_and_missing_targets(steps):
    y = np.arange(100, dtype=float)[:, None]
    y[13] = np.nan
    for (r, c), (start, end) in zip(
        split(y, steps), [(0, 70), (70, 85), (85, 100)], strict=True
    ):
        assert min(r) == start and max(r) + steps == end - 1
        assert np.isfinite(y[r + steps, c]).all() and np.isfinite(y[r, c]).all()


def test_features_are_causal_and_keep_missing_lags():
    clock = [datetime(2023, 10, 7) + i * STEP for i in range(800)]
    y = np.arange(800, dtype=float)[:, None]
    y[699] = np.nan
    x = features(clock, y)
    assert np.isnan(x[700, 0, 1])
    assert x[700, 0, 4] == 604
    y[701:] = 0
    np.testing.assert_equal(x[:701], features(clock, y)[:701])


def test_risk_is_strict_and_undefined_precision_is_not_zero():
    result = metrics(np.array([85, 86]), np.array([85, 85]))
    assert result["actual_high"] == 1
    assert result["risk_precision"] is None and result["risk_recall"] == 0
