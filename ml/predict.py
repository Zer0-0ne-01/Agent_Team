"""Generate forecast records compatible with the simulator and API."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

import joblib

from ml.features import build_inference_samples


def predict_forecast(
    traffic_path: str | Path,
    stations_path: str | Path,
    model_path: str | Path,
) -> list[dict[str, Any]]:
    bundle = joblib.load(model_path)
    horizon_min = int(bundle["horizon_min"])
    samples = build_inference_samples(traffic_path, stations_path)
    if not samples:
        return []
    if bundle["selected_model"] == "hist_gradient_boosting":
        features = bundle["vectorizer"].transform(
            [sample["features"] for sample in samples]
        )
        raw_predictions = bundle["model"].predict(features)
    elif bundle["selected_model"] == "last_value_baseline":
        raw_predictions = [sample["baseline"] for sample in samples]
    else:
        raise ValueError(f"Unsupported model in artifact: {bundle['selected_model']!r}")

    forecasts = []
    for sample, prediction in zip(samples, raw_predictions):
        demand = max(0.0, float(prediction))
        capacity = float(sample["capacity_mbps"])
        forecast_at = sample["timestamp"] + timedelta(minutes=horizon_min)
        forecasts.append(
            {
                "station_id": sample["station_id"],
                "forecast_at": forecast_at.isoformat().replace("+00:00", "Z"),
                "horizon_min": horizon_min,
                "predicted_demand_mbps": round(demand, 2),
                "predicted_load_pct": round(demand / capacity * 100, 2),
                "risk": demand / capacity * 100 > bundle["risk_threshold_load_pct"],
                "model_version": bundle["model_version"],
            }
        )
    return forecasts
