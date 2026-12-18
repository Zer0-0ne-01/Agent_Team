"""Predict a crossing from <=85 at issue to >85 at the forecast target."""

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier


def counts(actual, predicted):
    hits = int((actual & predicted).sum())
    positives, alerts = int(actual.sum()), int(predicted.sum())
    return {
        "events": positives,
        "alerts": alerts,
        "hits": hits,
        "precision": hits / alerts if alerts else None,
        "recall": hits / positives if positives else None,
        "f1": 2 * hits / (alerts + positives) if alerts + positives else None,
    }


def evaluate_onsets(x, y, steps, partitions):
    def subset(index):
        r, c = index
        keep = y[r, c] <= 85
        r, c = r[keep], c[keep]
        return x[r, c], y[r + steps, c] > 85

    partitions = tuple(partitions)
    train, valid, test = map(subset, partitions)
    # A proxy score remains usable when no positive training examples exist.
    model = None
    if train[1].sum() >= 10 and not train[1].all():
        model = HistGradientBoostingClassifier(
            max_iter=60,
            max_leaf_nodes=12,
            early_stopping=False,
            random_state=42,
            class_weight="balanced",
        ).fit(*train)

    def score(data):
        return (
            model.predict_proba(data)[:, 1] if model is not None else data[:, 0] / 100
        )

    thresholds = np.arange(1, 101) / 100
    if valid[1].any():
        scores = score(valid[0])
        threshold = max(
            thresholds, key=lambda t: (counts(valid[1], scores >= t)["f1"], t)
        )
    else:
        threshold = 0.8
    # Challenger only. Keep the historical detector and its test results intact.
    # Causal five-slot summaries, excluding missing measurements.
    window = np.lib.stride_tricks.sliding_window_view(
        np.pad(y, ((4, 0), (0, 0)), constant_values=np.nan), 5, axis=0
    )
    count = np.isfinite(window).sum(axis=-1)
    mean = np.nansum(window, axis=-1) / np.maximum(1, count)
    extra = np.stack(
        [
            y - window[..., -2],
            y - mean,
            np.fmax.reduce(window, axis=-1),
            np.fmin.reduce(window, axis=-1),
            count,
        ],
        axis=-1,
    )

    def augment(index, data):
        r, c = index
        return np.column_stack((data[0], extra[r, c][y[r, c] <= 85]))

    a, b, c = [
        augment(idx, data)
        for idx, data in zip(partitions, (train, valid, test), strict=True)
    ]
    if model is not None:
        challenger = HistGradientBoostingClassifier(
            max_iter=60, max_leaf_nodes=12, early_stopping=False, random_state=42
        ).fit(a, train[1])
        validation_scores, test_scores = [
            challenger.predict_proba(v)[:, 1] for v in (b, c)
        ]
    else:
        # No labels for supervised fitting. Extrapolate a damped local trend.
        validation_scores, test_scores = [
            (v[:, 0] + 0.5 * np.nan_to_num(v[:, -4])) / 100 for v in (b, c)
        ]

    def f_half(t):
        alarms = validation_scores >= t
        return np.sum(alarms & valid[1]) / (alarms.sum() + 0.25 * valid[1].sum())

    cutoff = (
        max(np.linspace(0.001, 1, 250), key=lambda t: (f_half(t), t))
        if valid[1].any()
        else 0.85
    )
    actual = test[1]
    return {
        "method": "balanced-hgb" if model is not None else "current-load",
        "threshold": float(threshold),
        "train_events": int(train[1].sum()),
        "validation_events": int(valid[1].sum()),
        "rolling": {
            "threshold": float(cutoff),
            "test": counts(actual, test_scores >= cutoff),
        },
        "baseline": counts(actual, np.zeros_like(actual)),
        "test": counts(actual, score(test[0]) >= threshold),
    }
