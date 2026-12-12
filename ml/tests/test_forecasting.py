from __future__ import annotations

import csv
import math
from datetime import UTC, datetime, timedelta

import pytest

from ml.features import DatasetError, build_supervised_samples, temporal_split
from ml.predict import predict_forecast
from ml.train import train_forecaster


def _write_dataset(tmp_path, *, steps: int = 480):
    stations_path = tmp_path / "stations.csv"
    traffic_path = tmp_path / "traffic.csv"
    station_ids = ["BS_01", "BS_02"]
    with stations_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["station_id", "capacity_mbps"])
        writer.writeheader()
        writer.writerows(
            [
                {"station_id": "BS_01", "capacity_mbps": 100},
                {"station_id": "BS_02", "capacity_mbps": 120},
            ]
        )
    start = datetime(2026, 1, 1, tzinfo=UTC)
    with traffic_path.open("w", encoding="utf-8", newline="") as stream:
        fields = [
            "timestamp",
            "station_id",
            "demand_mbps",
            "active_users",
            "event_flag",
            "available",
        ]
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for step in range(steps):
            timestamp = start + timedelta(minutes=5 * step)
            for station_index, station_id in enumerate(station_ids):
                hour = step / 12
                demand = 45 + station_index * 10 + 12 * math.sin(hour * math.tau / 24)
                if 300 <= step < 340:
                    demand += 25
                writer.writerow(
                    {
                        "timestamp": timestamp.isoformat().replace("+00:00", "Z"),
                        "station_id": station_id,
                        "demand_mbps": round(demand, 3),
                        "active_users": round(demand * 2),
                        "event_flag": str(300 <= step < 340).lower(),
                        "available": "true",
                    }
                )
    return traffic_path, stations_path


def test_training_uses_temporal_holdout_and_emits_simulator_contract(tmp_path):
    traffic, stations = _write_dataset(tmp_path)
    samples = build_supervised_samples(traffic, stations, horizon_min=15)
    train, validation, test = temporal_split(samples, 15)
    assert max(row["target_timestamp"] for row in train) < min(
        row["timestamp"] for row in validation
    )
    assert max(row["target_timestamp"] for row in validation) < min(
        row["timestamp"] for row in test
    )

    artifact = tmp_path / "model.joblib"
    metrics_path = tmp_path / "metrics.json"
    bundle, metrics = train_forecaster(
        traffic,
        stations,
        horizon_min=15,
        artifact_path=artifact,
        metrics_path=metrics_path,
    )
    forecasts = predict_forecast(traffic, stations, artifact)

    assert artifact.is_file() and metrics_path.is_file()
    assert metrics["selected_model"] in {
        "hist_gradient_boosting",
        "last_value_baseline",
    }
    assert metrics["test"]["selected"]["sample_count"] == len(test)
    assert len(forecasts) == 2
    assert forecasts[0]["horizon_min"] == 15
    assert forecasts[0]["forecast_at"].endswith("Z")
    assert forecasts[0]["predicted_demand_mbps"] >= 0
    assert forecasts[0]["model_version"] == bundle["model_version"]


def test_future_target_change_does_not_change_features_at_forecast_time(tmp_path):
    traffic, stations = _write_dataset(tmp_path)
    before = build_supervised_samples(traffic, stations, horizon_min=15)
    selected = next(sample for sample in before if sample["station_id"] == "BS_01")
    future_timestamp = selected["target_timestamp"]

    with traffic.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    for row in rows:
        if row["station_id"] == "BS_01" and row[
            "timestamp"
        ] == future_timestamp.isoformat().replace("+00:00", "Z"):
            row["demand_mbps"] = "9999"
            row["event_flag"] = "true"
    with traffic.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)

    after = build_supervised_samples(traffic, stations, horizon_min=15)
    changed = next(
        sample
        for sample in after
        if sample["station_id"] == selected["station_id"]
        and sample["timestamp"] == selected["timestamp"]
    )
    assert changed["features"] == selected["features"]
    assert changed["target"] == 9999


def test_irregular_sampling_is_rejected(tmp_path):
    traffic, stations = _write_dataset(tmp_path, steps=320)
    with traffic.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    rows = [
        row
        for row in rows
        if not (
            row["station_id"] == "BS_01"
            and row["timestamp"].startswith("2026-01-01T01:00:00")
        )
    ]
    with traffic.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    with pytest.raises(DatasetError, match="irregular"):
        build_supervised_samples(traffic, stations, horizon_min=15)


@pytest.mark.parametrize("horizon_min", [15, 30, 60])
def test_supported_horizons_have_matching_target_timestamps(tmp_path, horizon_min):
    traffic, stations = _write_dataset(tmp_path)
    samples = build_supervised_samples(traffic, stations, horizon_min=horizon_min)
    assert samples
    assert all(
        sample["target_timestamp"] - sample["timestamp"]
        == timedelta(minutes=horizon_min)
        for sample in samples
    )
