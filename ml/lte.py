"""Chronological LTE backtest on the latest uninterrupted source clock."""

import itertools
import json
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor
from threadpoolctl import threadpool_limits

from ml.onset import evaluate_onsets

STEP = timedelta(minutes=15)
LAGS = (0, 1, 2, 4, 96, 192, 672)


def grid(points, *, september=False):
    stamps = sorted({datetime.fromisoformat(p["timestamp"]) for p in points})
    start = stamps[-1]
    for stamp in reversed(stamps[:-1]):
        if start - stamp != STEP:
            break
        start = stamp
    clock = [t for t in stamps if t >= start]
    if september:
        # Distinct temporal experiment, with blank slots across the September gap.
        start = datetime(2023, 9, 16, 8, 45)
        end = datetime(2023, 9, 26, 10, 30)
        clock = [start + i * STEP for i in range((end - start) // STEP + 1)]
    elif len(clock) < 96 * 10:
        raise ValueError(
            "Need at least ten continuous days of quarter-hour observations"
        )
    index = {t.isoformat(): i for i, t in enumerate(clock)}
    ids = sorted({p["station_id"] for p in points if p["timestamp"] in index})
    columns = {s: i for i, s in enumerate(ids)}
    y = np.full((len(clock), len(ids)), np.nan)
    for p in points:
        if p["timestamp"] in index:
            y[index[p["timestamp"]], columns[p["station_id"]]] = p["load_pct"]
    return clock, ids, y


def features(clock, y):
    values = []
    for lag in LAGS:
        x = np.full_like(y, np.nan)
        x[lag:] = y[: len(y) - lag]
        values.append(x)
    for calendar in (
        [t.hour * 4 + t.minute // 15 for t in clock],
        [t.weekday() for t in clock],
    ):
        values.append(np.broadcast_to(np.array(calendar)[:, None], y.shape))
    return np.stack(values, axis=-1)


def split(y, steps, bounds=None):
    # Both forecast issuance and target must fall within the same partition.
    n = len(y)
    bounds = bounds or (0, n * 70 // 100, n * 85 // 100, n)
    for left, right in itertools.pairwise(bounds):
        valid = np.isfinite(y[left : right - steps]) & np.isfinite(
            y[left + steps : right]
        )
        rows, cols = np.where(valid)
        if not len(rows):
            raise ValueError("No matching observations in LTE split")
        yield rows + left, cols


def metrics(actual, pred):
    err = actual - pred
    tp = int(((actual > 85) & (pred > 85)).sum())
    positive = int((actual > 85).sum())
    flagged = int((pred > 85).sum())
    return {
        "mae_load_pct": float(np.abs(err).mean()),
        "rmse_load_pct": float(np.sqrt((err**2).mean())),
        "risk_f1": 2 * tp / (positive + flagged) if positive + flagged else None,
        "risk_precision": tp / flagged if flagged else None,
        "risk_recall": tp / positive if positive else None,
        "actual_high": positive,
        "predicted_high": flagged,
        "true_positive": tp,
        "sample_count": len(err),
    }


def early_warning(current, previous, steps):
    # Separate advisory signal. Never change the regression forecast.
    return (
        (current >= 75)
        & (current <= 85)
        & (current + (current - previous) * min(steps, 2) > 85)
    )


def train(points, minutes, *, september=False):
    if minutes not in (15, 30, 60):
        raise ValueError("Unsupported horizon")
    clock, ids, y = grid(points, september=september)
    x = features(clock, y)
    steps = minutes // 15
    bounds = (0, len(clock) * 70 // 100, len(clock) * 85 // 100, len(clock))
    if september:
        bounds = (
            0,
            clock.index(datetime(2023, 9, 21)),
            clock.index(datetime(2023, 9, 23, 9, 45)),
            len(clock),
        )
    train_idx, val_idx, test_idx = split(y, steps, bounds)

    def targets(idx):
        r, c = idx
        return y[r + steps, c]

    def predict(method, idx):
        if method.endswith("-persist85"):
            estimate = predict(method.removesuffix("-persist85"), idx)
            return np.where(y[idx] > 85, y[idx], estimate)
        if method == "last-value-rb-v1":
            return y[idx]
        if method == "lte-hgb-v1":
            return np.clip(model.predict(x[idx]), 0, 100)
        change = residual.predict(x[idx])
        return np.clip(y[idx] + change, 0, 100)

    with threadpool_limits(limits=1):
        model = HistGradientBoostingRegressor(
            max_iter=100, max_leaf_nodes=15, early_stopping=False, random_state=42
        ).fit(x[train_idx], targets(train_idx))
        residual = HistGradientBoostingRegressor(
            max_iter=100, max_leaf_nodes=15, early_stopping=False, random_state=42
        ).fit(x[train_idx], targets(train_idx) - y[train_idx])
        candidates = {
            name: metrics(targets(val_idx), predict(name, val_idx))
            for name in (
                "last-value-rb-v1",
                "lte-hgb-v1",
                "lte-delta-v1",
                "lte-hgb-v1-persist85",
                "lte-delta-v1-persist85",
            )
        }
        reference = candidates["last-value-rb-v1"]
        eligible = [
            name
            for name, result in candidates.items()
            if (result["risk_recall"] or 0) >= (reference["risk_recall"] or 0)
        ]
        method = min(eligible, key=lambda name: candidates[name]["mae_load_pct"])
        validation = candidates[method]
        from backend.reviewer import reference_errors
        test_prediction = predict(method, test_idx)
        test = metrics(targets(test_idx), test_prediction)
        baseline = metrics(targets(test_idx), y[test_idx])
        cols = np.flatnonzero(np.isfinite(y[-1]))
        last = (len(clock) - 1, cols)
        estimates = predict(method, last)
        onset = evaluate_onsets(x,y,steps,(train_idx,val_idx,test_idx))
    alerts = early_warning(y[test_idx], x[test_idx][:, 1], steps)
    onsets = (y[test_idx] <= 85) & (targets(test_idx) > 85)
    warnings = early_warning(y[last], x[last][:, 1], steps)
    scores = dict(
        test,
        horizon_min=minutes,
        model_version=method,
        baseline_mae_load_pct=baseline["mae_load_pct"],
    )
    details = {
        "start": clock[0].isoformat(),
        "end": clock[-1].isoformat(),
        "validation_start": clock[bounds[1]].isoformat(),
        "test_start": clock[bounds[2]].isoformat(),
        "train_samples": len(train_idx[0]),
        "sectors": len(ids),
        "slots": len(clock),
        "observations": int(np.isfinite(y).sum()),
        "lag_minutes": [lag * 15 for lag in LAGS],
        "calendar": ["quarter_of_day", "weekday"],
        "validation": validation,
        "validation_candidates": candidates,
        "validation_baseline": reference,
        "reference_errors": reference_errors(targets(test_idx), test_prediction),
        "test": test,
        "test_baseline": baseline,
        "selected": method,
        "onset": onset,
        "early_warning_ids": [ids[i] for i in cols[warnings]],
        "early_warning_test": {
            "onsets": int(onsets.sum()),
            "alerts": int(alerts.sum()),
            "hits": int((alerts & onsets).sum()),
        },
    }
    return (
        dict(zip((ids[i] for i in cols), estimates.tolist(), strict=True)),
        scores,
        details,
    )


def main():
    from backend.lte_data import load_lte, select_lte

    points, source = load_lte(Path(__file__).resolve().parents[1])
    if not source["verified_source"]:
        raise ValueError("Expected the original Zenodo member")
    peak, snapshot = select_lte(points, "lte_peak")
    print(
        json.dumps(
            {
                "source": source,
                "peak_at": peak,
                "peak_sectors": len(snapshot),
                "peak_mean_pct": sum(p["load_pct"] for p in snapshot) / len(snapshot),
                "horizons": {h: train(points, h)[2] for h in (15, 30, 60)},
                "september": {
                    h: train(points, h, september=True)[2] for h in (15, 30, 60)
                },
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
