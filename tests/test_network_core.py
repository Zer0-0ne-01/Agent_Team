import csv
from pathlib import Path

import pytest

from backend.evaluate import evaluate_dataset
from backend.forecasting import evaluate_last_value, forecast_last_value
from backend.simulator import simulate_step, simulate_traffic
from backend.synthetic_data import generate_dataset, validate_dataset


def test_synthetic_dataset_is_reproducible_and_schema_valid(tmp_path: Path) -> None:
    first = generate_dataset(tmp_path / "first", seed=17, station_count=10, days=1)
    second = generate_dataset(tmp_path / "second", seed=17, station_count=10, days=1)

    assert validate_dataset(first["stations"], first["links"], first["traffic"]) == []
    assert first["stations"].read_bytes() == second["stations"].read_bytes()
    assert first["links"].read_bytes() == second["links"].read_bytes()
    assert first["traffic"].read_bytes() == second["traffic"].read_bytes()
    assert first["manifest"].read_bytes() == second["manifest"].read_bytes()
    with first["traffic"].open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert any(row["event_flag"] == "1" for row in rows)
    assert any(row["available"] == "0" for row in rows)


def test_evaluation_report_contains_test_metrics_and_scenario_results(
    tmp_path: Path,
) -> None:
    generate_dataset(tmp_path, seed=17, station_count=10, days=1)

    report = evaluate_dataset(tmp_path)

    assert report["dataset"]["generator_version"] == "1.0.0"
    assert [row["horizon_min"] for row in report["forecast_metrics"]] == [
        15,
        30,
        60,
    ]
    assert report["simulation"]["steps"] == 288
    assert report["simulation"]["demand_conserved"] is True


def test_forecast_uses_latest_available_value_and_validates_horizon() -> None:
    history = [
        {
            "timestamp": "2025-01-01T00:00:00Z",
            "station_id": "s1",
            "demand_mbps": 90,
            "available": "1",
        },
        {
            "timestamp": "2025-01-01T00:05:00Z",
            "station_id": "s1",
            "demand_mbps": 0,
            "available": "0",
        },
    ]

    forecast = forecast_last_value(
        history, [{"station_id": "s1", "capacity_mbps": 100}], 15
    )

    assert forecast == [
        {
            "station_id": "s1",
            "forecast_at": "2025-01-01T00:20:00Z",
            "horizon_min": 15,
            "predicted_demand_mbps": 90.0,
            "predicted_load_pct": 90.0,
            "risk": True,
            "model_version": "last-value-v1",
        }
    ]
    with pytest.raises(ValueError, match="horizon_min"):
        forecast_last_value(history, [{"station_id": "s1", "capacity_mbps": 100}], 20)


def test_baseline_evaluation_uses_time_order_and_reports_metrics() -> None:
    rows = [
        {
            "timestamp": f"2025-01-01T{index // 12:02d}:{(index % 12) * 5:02d}:00Z",
            "station_id": "s1",
            "demand_mbps": 120 if index >= 90 else 90,
            "available": "1",
        }
        for index in range(100)
    ]

    result = evaluate_last_value(
        rows, [{"station_id": "s1", "capacity_mbps": 100}], horizons=(15,)
    )[0]

    assert result["samples"] == 12
    assert result["mae_mbps"] > 0
    assert result["false_negative"] > 0
    assert result["recall"] < 1


def test_simulation_respects_link_capacity_reserve_and_demand_conservation() -> None:
    stations = [
        {"station_id": "a", "capacity_mbps": 100},
        {"station_id": "b", "capacity_mbps": 100},
    ]
    links = [{"source_id": "a", "target_id": "b", "max_transfer_mbps": 25}]

    result = simulate_step(
        stations, links, {"a": 130, "b": 50}, reserve_fraction=0.15
    )

    assert result["transfers"] == [
        {"source_id": "a", "target_id": "b", "amount_mbps": 25.0}
    ]
    assert result["after"][0]["demand_mbps"] == 105
    assert result["after"][1]["demand_mbps"] == 75
    assert result["unmet_demand_mbps"] == 5
    assert result["demand_conserved"] is True


def test_simulator_never_transfers_to_an_unavailable_station() -> None:
    stations = [
        {"station_id": "a", "capacity_mbps": 100},
        {"station_id": "b", "capacity_mbps": 100},
    ]
    links = [{"source_id": "a", "target_id": "b", "max_transfer_mbps": 100}]

    result = simulate_step(
        stations,
        links,
        {"a": 130, "b": 0},
        available={"a": "1", "b": "0"},
    )

    assert result["transfers"] == []
    assert result["unmet_demand_mbps"] == 30
    assert result["after"][1]["available"] is False


def test_period_simulation_compares_the_same_traffic_and_preserves_demand() -> None:
    stations = [
        {"station_id": "a", "capacity_mbps": 100},
        {"station_id": "b", "capacity_mbps": 100},
    ]
    links = [{"source_id": "a", "target_id": "b", "max_transfer_mbps": 25}]
    rows = [
        {
            "timestamp": "2025-01-01T00:00:00Z",
            "station_id": "a",
            "demand_mbps": 130,
            "available": "1",
        },
        {
            "timestamp": "2025-01-01T00:00:00Z",
            "station_id": "b",
            "demand_mbps": 50,
            "available": "1",
        },
    ]

    result = simulate_traffic(rows, stations, links)

    assert result["steps"] == 1
    assert result["demand_conserved"] is True
    assert result["baseline_overloaded_station_minutes"] == 5
    assert result["overloaded_station_minutes"] == 5
    assert result["transfers"][0]["amount_mbps"] == 25


def test_last_value_evaluation_matches_prediction_during_origin_outage():
    from datetime import UTC, datetime, timedelta

    from backend.forecasting import evaluate_last_value

    start = datetime(2026, 1, 1, tzinfo=UTC)
    rows = [{"station_id": "A", "timestamp": (start + timedelta(minutes=i * 5)).isoformat(), "demand_mbps": 0 if i == 85 else 80, "available": i != 85} for i in range(100)]
    measured = evaluate_last_value(rows, [{"station_id": "A", "capacity_mbps": 100}], [15])[0]
    assert measured["mae_mbps"] == 0
    assert measured["samples"] == 12
