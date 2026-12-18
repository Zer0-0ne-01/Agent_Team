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
    actual = test[1]
    return {
        "method": "balanced-hgb" if model is not None else "current-load",
        "threshold": float(threshold),
        "train_events": int(train[1].sum()),
        "validation_events": int(valid[1].sum()),
        "baseline": counts(actual, np.zeros_like(actual)),
        "test": counts(actual, score(test[0]) >= threshold),
    }
