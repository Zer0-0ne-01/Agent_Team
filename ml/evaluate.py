"""Regression and overload-risk metrics for demand forecasts."""

from __future__ import annotations

import math
from typing import Any

WARNING_LOAD_PCT = 85.0
OVERLOAD_LOAD_PCT = 100.0


def calculate_metrics(
    samples: list[dict[str, Any]], predictions: list[float]
) -> dict[str, float | int]:
    if not samples or len(samples) != len(predictions):
        raise ValueError("samples and predictions must have the same non-zero length")
    actual = [float(sample["target"]) for sample in samples]
    predicted = [float(value) for value in predictions]
    if any(not math.isfinite(value) for value in predicted):
        raise ValueError("predictions must be finite numbers")
    errors = [prediction - truth for prediction, truth in zip(predicted, actual)]
    mae = sum(abs(error) for error in errors) / len(errors)
    rmse = math.sqrt(sum(error * error for error in errors) / len(errors))
    truth_overload = [
        truth / float(sample["capacity_mbps"]) * 100 > OVERLOAD_LOAD_PCT
        for truth, sample in zip(actual, samples)
    ]
    predicted_overload = [
        prediction / float(sample["capacity_mbps"]) * 100 > OVERLOAD_LOAD_PCT
        for prediction, sample in zip(predicted, samples)
    ]
    true_positive = sum(
        actual_flag and predicted_flag
        for actual_flag, predicted_flag in zip(truth_overload, predicted_overload)
    )
    false_positive = sum(
        not actual_flag and predicted_flag
        for actual_flag, predicted_flag in zip(truth_overload, predicted_overload)
    )
    false_negative = sum(
        actual_flag and not predicted_flag
        for actual_flag, predicted_flag in zip(truth_overload, predicted_overload)
    )
    precision = (
        true_positive / (true_positive + false_positive)
        if true_positive + false_positive
        else 0.0
    )
    recall = (
        true_positive / (true_positive + false_negative)
        if true_positive + false_negative
        else 0.0
    )
    return {
        "mae_mbps": round(mae, 6),
        "rmse_mbps": round(rmse, 6),
        "overload_precision": round(precision, 6),
        "overload_recall": round(recall, 6),
        "warning_threshold_load_pct": WARNING_LOAD_PCT,
        "overload_threshold_load_pct": OVERLOAD_LOAD_PCT,
        "sample_count": len(samples),
        "overload_true_positive": true_positive,
        "overload_false_positive": false_positive,
        "overload_false_negative": false_negative,
    }
