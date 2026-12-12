"""Train a leakage-aware short-horizon forecaster and compare to baseline."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import joblib
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.feature_extraction import DictVectorizer

from ml.baseline import predict_last_value
from ml.evaluate import calculate_metrics
from ml.features import build_supervised_samples, temporal_split

MODEL_VERSION = "1.0.0"


def _features(samples: list[dict[str, Any]]) -> list[dict[str, float]]:
    return [sample["features"] for sample in samples]


def _targets(samples: list[dict[str, Any]]) -> list[float]:
    return [float(sample["target"]) for sample in samples]


def train_forecaster(
    traffic_path: str | Path,
    stations_path: str | Path,
    *,
    horizon_min: int = 15,
    artifact_path: str | Path | None = None,
    metrics_path: str | Path | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Fit on the training period, select on validation, report once on test."""
    samples = build_supervised_samples(traffic_path, stations_path, horizon_min)
    train, validation, test = temporal_split(samples, horizon_min)

    vectorizer = DictVectorizer(sparse=False, dtype=float)
    x_train = vectorizer.fit_transform(_features(train))
    x_validation = vectorizer.transform(_features(validation))
    x_test = vectorizer.transform(_features(test))
    candidate = HistGradientBoostingRegressor(
        learning_rate=0.08,
        max_iter=100,
        max_leaf_nodes=15,
        min_samples_leaf=30,
        l2_regularization=1.0,
        random_state=42,
    )
    candidate.fit(x_train, _targets(train))

    validation_model = [max(0.0, float(x)) for x in candidate.predict(x_validation)]
    validation_baseline = predict_last_value(validation)
    validation_model_metrics = calculate_metrics(validation, validation_model)
    validation_baseline_metrics = calculate_metrics(validation, validation_baseline)
    use_candidate = (
        validation_model_metrics["mae_mbps"] < validation_baseline_metrics["mae_mbps"]
    )

    if use_candidate:
        combined = train + validation
        vectorizer = DictVectorizer(sparse=False, dtype=float)
        x_combined = vectorizer.fit_transform(_features(combined))
        selected_model: HistGradientBoostingRegressor | None = (
            HistGradientBoostingRegressor(
                learning_rate=0.08,
                max_iter=100,
                max_leaf_nodes=15,
                min_samples_leaf=30,
                l2_regularization=1.0,
                random_state=42,
            )
        )
        selected_model.fit(x_combined, _targets(combined))
        x_test = vectorizer.transform(_features(test))
        test_predictions = [max(0.0, float(x)) for x in selected_model.predict(x_test)]
        selected_name = "hist_gradient_boosting"
    else:
        selected_model = None
        test_predictions = predict_last_value(test)
        selected_name = "last_value_baseline"

    baseline_test_metrics = calculate_metrics(test, predict_last_value(test))
    selected_test_metrics = calculate_metrics(test, test_predictions)
    time_bounds = {
        "train_start": min(sample["timestamp"] for sample in train).isoformat(),
        "train_end": max(sample["timestamp"] for sample in train).isoformat(),
        "validation_start": min(
            sample["timestamp"] for sample in validation
        ).isoformat(),
        "validation_end": max(sample["timestamp"] for sample in validation).isoformat(),
        "test_start": min(sample["timestamp"] for sample in test).isoformat(),
        "test_end": max(sample["timestamp"] for sample in test).isoformat(),
        "purge_gap_steps": horizon_min // 5,
    }
    metrics: dict[str, Any] = {
        "model_version": MODEL_VERSION,
        "horizon_min": horizon_min,
        "selected_model": selected_name,
        "selection_rule": "candidate selected only when validation MAE is lower than baseline MAE",
        "validation": {
            "candidate": validation_model_metrics,
            "baseline": validation_baseline_metrics,
        },
        "test": {
            "selected": selected_test_metrics,
            "baseline": baseline_test_metrics,
        },
        "split": time_bounds,
    }
    bundle = {
        "model_version": MODEL_VERSION,
        "horizon_min": horizon_min,
        "selected_model": selected_name,
        "vectorizer": vectorizer if selected_model is not None else None,
        "model": selected_model,
        "metrics": metrics,
        "trained_at_utc": datetime.now(UTC)
        .isoformat(timespec="seconds")
        .replace("+00:00", "Z"),
        "risk_threshold_load_pct": 85.0,
    }
    if artifact_path is not None:
        target = Path(artifact_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(bundle, target)
    if metrics_path is not None:
        target = Path(metrics_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return bundle, metrics


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--traffic", type=Path, default=Path("data/traffic.csv"))
    parser.add_argument("--stations", type=Path, default=Path("data/stations.csv"))
    parser.add_argument("--horizon", type=int, default=15, choices=(15, 30, 60))
    parser.add_argument(
        "--model", type=Path, default=Path("artifacts/network_demand.joblib")
    )
    parser.add_argument("--metrics", type=Path, default=Path("artifacts/metrics.json"))
    args = parser.parse_args()
    _, metrics = train_forecaster(
        args.traffic,
        args.stations,
        horizon_min=args.horizon,
        artifact_path=args.model,
        metrics_path=args.metrics,
    )
    print(json.dumps(metrics, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
