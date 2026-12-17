"""Leakage-conscious last-observation forecasting and temporal evaluation."""

import itertools
import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any


def forecast_last_value(
    history: Sequence[Mapping[str, Any]],
    stations: Sequence[Mapping[str, Any]],
    horizon_min: int,
    *,
    risk_threshold_pct: float = 85.0,
) -> list[dict[str, Any]]:
    """Forecast each station from its latest observed available demand."""
    if horizon_min not in {15, 30, 60}:
        raise ValueError("horizon_min must be 15, 30, or 60")
    if not math.isfinite(risk_threshold_pct) or not 0 <= risk_threshold_pct <= 100:
        raise ValueError("risk_threshold_pct must be between 0 and 100")
    if not history:
        raise ValueError("history must not be empty")

    latest_time = max(_parse_timestamp(row["timestamp"]) for row in history).astimezone(
        UTC
    )
    by_station: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in history:
        if _as_bool(row.get("available", True)):
            by_station[str(row["station_id"])].append(row)

    forecast_at = latest_time + timedelta(minutes=horizon_min)
    result: list[dict[str, Any]] = []
    for station in stations:
        station_id = str(station["station_id"])
        observations = by_station.get(station_id, [])
        if not observations:
            raise ValueError(f"No available history for {station_id}")
        last = max(observations, key=lambda row: _parse_timestamp(row["timestamp"]))
        demand = _finite_nonnegative(last["demand_mbps"], "demand_mbps")
        capacity = _finite_nonnegative(station["capacity_mbps"], "capacity_mbps")
        if capacity <= 0:
            raise ValueError(f"capacity_mbps must be positive for {station_id}")
        load_pct = demand / capacity * 100
        result.append(
            {
                "station_id": station_id,
                "forecast_at": forecast_at.isoformat().replace("+00:00", "Z"),
                "horizon_min": horizon_min,
                "predicted_demand_mbps": demand,
                "predicted_load_pct": round(load_pct, 3),
                "risk": load_pct > risk_threshold_pct,
                "model_version": "last-value-v1",
            }
        )
    return result


def evaluate_last_value(
    rows: Sequence[Mapping[str, Any]],
    stations: Sequence[Mapping[str, Any]],
    horizons: Sequence[int] = (15, 30, 60),
) -> list[dict[str, int | float]]:
    """Evaluate the naive baseline only on the final chronological 15% of data."""
    if not rows:
        raise ValueError("rows must not be empty")
    if not horizons or any(value not in {15, 30, 60} for value in horizons):
        raise ValueError("horizons must contain 15, 30, or 60 minute values")

    capacity_by_id = {
        str(station["station_id"]): _finite_nonnegative(
            station["capacity_mbps"], "capacity_mbps"
        )
        for station in stations
    }
    if any(capacity <= 0 for capacity in capacity_by_id.values()):
        raise ValueError("station capacities must be positive")

    grouped: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in rows:
        station_id = str(row["station_id"])
        if station_id not in capacity_by_id:
            raise ValueError(f"Unknown station_id in traffic: {station_id}")
        grouped[station_id].append(row)

    output: list[dict[str, int | float]] = []
    for horizon in horizons:
        step_count = horizon // 5
        absolute_errors: list[float] = []
        true_positive = false_positive = false_negative = 0
        for station_id, series in grouped.items():
            ordered = sorted(series, key=lambda row: _parse_timestamp(row["timestamp"]))
            if len(ordered) < 10:
                continue
            timestamps = [_parse_timestamp(row["timestamp"]) for row in ordered]
            if any(
                current - previous != timedelta(minutes=5)
                for previous, current in itertools.pairwise(timestamps)
            ):
                raise ValueError(f"{station_id} traffic must use consecutive 5-minute steps")
            available_origins = []
            last_available = None
            for observation in ordered:
                if _as_bool(observation.get("available", True)):
                    last_available = observation
                available_origins.append(last_available)
            test_start = int(len(ordered) * 0.85)
            capacity = capacity_by_id[station_id]
            for target_index in range(test_start + step_count, len(ordered)):
                target = ordered[target_index]
                origin = available_origins[target_index - step_count]
                if origin is None:
                    continue
                if not _as_bool(target.get("available", True)):
                    continue
                actual = _finite_nonnegative(target["demand_mbps"], "demand_mbps")
                predicted = _finite_nonnegative(
                    origin["demand_mbps"], "demand_mbps"
                )
                absolute_errors.append(abs(actual - predicted))
                actual_overload = actual > capacity
                predicted_overload = predicted > capacity
                true_positive += int(actual_overload and predicted_overload)
                false_positive += int(not actual_overload and predicted_overload)
                false_negative += int(actual_overload and not predicted_overload)

        if not absolute_errors:
            raise ValueError(
                f"Not enough available test observations for {horizon}-minute horizon"
            )
        precision_denominator = true_positive + false_positive
        recall_denominator = true_positive + false_negative
        output.append(
            {
                "horizon_min": horizon,
                "samples": len(absolute_errors),
                "rmse_mbps": round(math.sqrt(sum(e*e for e in absolute_errors) / len(absolute_errors)), 6),
                "mae_mbps": round(sum(absolute_errors) / len(absolute_errors), 6),
                "precision": round(
                    true_positive / precision_denominator
                    if precision_denominator
                    else 0.0,
                    6,
                ),
                "recall": round(
                    true_positive / recall_denominator
                    if recall_denominator
                    else 0.0,
                    6,
                ),
                "true_positive": true_positive,
                "false_positive": false_positive,
                "false_negative": false_negative,
            }
        )
    return output


def _parse_timestamp(value: Any) -> datetime:
    timestamp = datetime.fromisoformat(str(value))
    if timestamp.tzinfo is None:
        raise ValueError("timestamps must include a timezone")
    return timestamp


def _finite_nonnegative(value: Any, name: str) -> float:
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"{name} must be finite and non-negative")
    return number


def _as_bool(value: Any) -> bool:
    if isinstance(value, str):
        if value not in {"0", "1", "true", "false", "True", "False"}:
            raise ValueError("boolean traffic values must be 0 or 1")
        return value in {"1", "true", "True"}
    if isinstance(value, bool):
        return value
    if type(value) is int and value in (0, 1):
        return bool(value)
    raise ValueError("boolean traffic values must be 0 or 1")
