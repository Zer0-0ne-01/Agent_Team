"""Leakage-aware feature creation for station demand forecasts."""

from __future__ import annotations

import csv
import math
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any

STEP_MINUTES = 5
HISTORY_STEPS = 288  # one day of five-minute observations
LAGS = (0, 1, 3, 6, 12, 72, 288)
ROLLING_WINDOWS = (3, 12, 72, 288)
REQUIRED_TRAFFIC_COLUMNS = {
    "timestamp",
    "station_id",
    "demand_mbps",
    "active_users",
    "event_flag",
    "available",
}
REQUIRED_STATION_COLUMNS = {"station_id", "capacity_mbps"}


class DatasetError(ValueError):
    """Raised when input traffic cannot safely be used for training or inference."""


def _parse_timestamp(value: str) -> datetime:
    try:
        timestamp = datetime.fromisoformat(value)
    except (AttributeError, ValueError) as exc:
        raise DatasetError(f"Invalid timestamp: {value!r}") from exc
    if timestamp.tzinfo is None or timestamp.utcoffset() != timedelta(0):
        raise DatasetError(f"Timestamp must be UTC: {value!r}")
    return timestamp.astimezone(UTC)


def _parse_bool(value: str, field: str) -> bool:
    normalized = str(value).strip().lower()
    if normalized in {"true", "1"}:
        return True
    if normalized in {"false", "0"}:
        return False
    raise DatasetError(f"Invalid {field} value: {value!r}")


def load_stations(path: str | Path) -> dict[str, dict[str, float]]:
    stations: dict[str, dict[str, float]] = {}
    try:
        with Path(path).open(encoding="utf-8", newline="") as stream:
            reader = csv.DictReader(stream)
            missing = REQUIRED_STATION_COLUMNS - set(reader.fieldnames or ())
            if missing:
                raise DatasetError(
                    f"Stations file is missing columns: {sorted(missing)}"
                )
            for row_number, row in enumerate(reader, start=2):
                station_id = (row.get("station_id") or "").strip()
                if not station_id or station_id in stations:
                    raise DatasetError(
                        f"Missing or duplicate station_id at row {row_number}"
                    )
                try:
                    capacity = float(row["capacity_mbps"])
                except (TypeError, ValueError) as exc:
                    raise DatasetError(f"Invalid capacity at row {row_number}") from exc
                if not math.isfinite(capacity) or capacity <= 0:
                    raise DatasetError(f"Capacity must be positive at row {row_number}")
                stations[station_id] = {"capacity_mbps": capacity}
    except (OSError, UnicodeError, csv.Error) as exc:
        raise DatasetError(f"Could not read stations file: {exc}") from exc
    if not stations:
        raise DatasetError("Stations file contains no stations")
    return stations


def load_traffic(path: str | Path) -> dict[str, list[dict[str, Any]]]:
    by_station: dict[str, list[dict[str, Any]]] = defaultdict(list)
    seen: set[tuple[str, datetime]] = set()
    try:
        with Path(path).open(encoding="utf-8", newline="") as stream:
            reader = csv.DictReader(stream)
            missing = REQUIRED_TRAFFIC_COLUMNS - set(reader.fieldnames or ())
            if missing:
                raise DatasetError(
                    f"Traffic file is missing columns: {sorted(missing)}"
                )
            for row_number, row in enumerate(reader, start=2):
                station_id = (row.get("station_id") or "").strip()
                timestamp = _parse_timestamp(row.get("timestamp", ""))
                try:
                    demand = float(row["demand_mbps"])
                    active_users = float(row["active_users"])
                except (TypeError, ValueError) as exc:
                    raise DatasetError(
                        f"Invalid numeric value at row {row_number}"
                    ) from exc
                if not station_id or not math.isfinite(demand) or demand < 0:
                    raise DatasetError(f"Invalid station or demand at row {row_number}")
                if not math.isfinite(active_users) or active_users < 0:
                    raise DatasetError(f"Invalid active_users at row {row_number}")
                key = (station_id, timestamp)
                if key in seen:
                    raise DatasetError(
                        f"Duplicate station/timestamp at row {row_number}"
                    )
                seen.add(key)
                by_station[station_id].append(
                    {
                        "timestamp": timestamp,
                        "demand_mbps": demand,
                        "active_users": active_users,
                        # This is the event state known at the observation time only.
                        "event_flag": _parse_bool(row["event_flag"], "event_flag"),
                        "available": _parse_bool(row["available"], "available"),
                    }
                )
    except (OSError, UnicodeError, csv.Error) as exc:
        raise DatasetError(f"Could not read traffic file: {exc}") from exc
    if not by_station:
        raise DatasetError("Traffic file contains no observations")
    for station_id, rows in by_station.items():
        rows.sort(key=lambda item: item["timestamp"])
        for previous, current in pairwise(rows):
            if current["timestamp"] - previous["timestamp"] != timedelta(
                minutes=STEP_MINUTES
            ):
                raise DatasetError(
                    f"{station_id} has a missing or irregular five-minute step"
                )
    return dict(by_station)


def _features_for(
    history: list[dict[str, Any]], station_id: str, capacity: float
) -> dict[str, float]:
    current = history[-1]
    timestamp: datetime = current["timestamp"]
    hour = timestamp.hour + timestamp.minute / 60
    weekday = timestamp.weekday()
    features: dict[str, float] = {
        f"station_{station_id}": 1.0,
        "capacity_mbps": capacity,
        "active_users": current["active_users"],
        "event_current": float(current["event_flag"]),
        "hour_sin": math.sin(2 * math.pi * hour / 24),
        "hour_cos": math.cos(2 * math.pi * hour / 24),
        "weekday_sin": math.sin(2 * math.pi * weekday / 7),
        "weekday_cos": math.cos(2 * math.pi * weekday / 7),
    }
    demands = [row["demand_mbps"] for row in history]
    for lag in LAGS:
        if lag < len(demands):
            features[f"demand_lag_{lag}"] = demands[-(lag + 1)]
    for window in ROLLING_WINDOWS:
        values = demands[-window:]
        if len(values) == window:
            features[f"demand_mean_{window}"] = sum(values) / window
            features[f"demand_max_{window}"] = max(values)
    return features


def build_supervised_samples(
    traffic_path: str | Path,
    stations_path: str | Path,
    horizon_min: int = 15,
) -> list[dict[str, Any]]:
    """Create samples using only observations available at forecast time."""
    if horizon_min not in {15, 30, 60} or horizon_min % STEP_MINUTES:
        raise ValueError("horizon_min must be 15, 30, or 60")
    horizon_steps = horizon_min // STEP_MINUTES
    stations = load_stations(stations_path)
    by_station = load_traffic(traffic_path)
    unknown_stations = set(by_station) - set(stations)
    if unknown_stations:
        raise DatasetError(
            f"Traffic contains unknown stations: {sorted(unknown_stations)}"
        )

    samples: list[dict[str, Any]] = []
    for station_id, rows in by_station.items():
        capacity = stations[station_id]["capacity_mbps"]
        for index in range(HISTORY_STEPS - 1, len(rows) - horizon_steps):
            current = rows[index]
            future = rows[index + horizon_steps]
            if not current["available"] or not future["available"]:
                continue
            history = rows[max(0, index - HISTORY_STEPS + 1) : index + 1]
            samples.append(
                {
                    "timestamp": current["timestamp"],
                    "target_timestamp": future["timestamp"],
                    "station_id": station_id,
                    "features": _features_for(history, station_id, capacity),
                    "target": future["demand_mbps"],
                    "baseline": current["demand_mbps"],
                    "capacity_mbps": capacity,
                }
            )
    if not samples:
        raise DatasetError(
            f"Not enough valid history for a {horizon_min}-minute forecast; "
            f"at least {HISTORY_STEPS + horizon_steps} observations per station are required"
        )
    return sorted(
        samples, key=lambda sample: (sample["timestamp"], sample["station_id"])
    )


def build_inference_samples(
    traffic_path: str | Path,
    stations_path: str | Path,
) -> list[dict[str, Any]]:
    """Build one forecast row per available station from its latest history."""
    stations = load_stations(stations_path)
    by_station = load_traffic(traffic_path)
    samples = []
    for station_id, rows in by_station.items():
        if station_id not in stations:
            raise DatasetError(f"Traffic contains unknown station: {station_id}")
        current = rows[-1]
        if not current["available"]:
            continue
        history = rows[-HISTORY_STEPS:]
        if len(history) < HISTORY_STEPS:
            raise DatasetError(f"Not enough history to forecast {station_id}")
        samples.append(
            {
                "timestamp": current["timestamp"],
                "station_id": station_id,
                "features": _features_for(
                    history, station_id, stations[station_id]["capacity_mbps"]
                ),
                "baseline": current["demand_mbps"],
                "capacity_mbps": stations[station_id]["capacity_mbps"],
            }
        )
    return sorted(samples, key=lambda sample: sample["station_id"])


def temporal_split(
    samples: list[dict[str, Any]], horizon_min: int
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Split chronologically 70/15/15 and purge overlapping forecast targets."""
    if horizon_min not in {15, 30, 60}:
        raise ValueError("horizon_min must be 15, 30, or 60")
    timestamps = sorted({sample["timestamp"] for sample in samples})
    if len(timestamps) < 20:
        raise DatasetError(
            "At least 20 unique timestamps are required for temporal splitting"
        )
    first_boundary = int(len(timestamps) * 0.70)
    second_boundary = int(len(timestamps) * 0.85)
    purge = horizon_min // STEP_MINUTES
    train_end = max(0, first_boundary - purge - 1)
    validation_end = max(first_boundary, second_boundary - purge - 1)
    train_limit = timestamps[train_end]
    validation_start = timestamps[first_boundary]
    validation_limit = timestamps[validation_end]
    test_start = timestamps[second_boundary]

    train = [sample for sample in samples if sample["timestamp"] <= train_limit]
    validation = [
        sample
        for sample in samples
        if validation_start <= sample["timestamp"] <= validation_limit
    ]
    test = [sample for sample in samples if sample["timestamp"] >= test_start]
    if not train or not validation or not test:
        raise DatasetError("Temporal split produced an empty partition")
    return train, validation, test
