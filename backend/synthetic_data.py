"""Reproducible synthetic mobile-network dataset generation and validation."""

import argparse
import csv
import json
import math
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path

STATION_FIELDS = ("station_id", "x", "y", "capacity_mbps")
LINK_FIELDS = ("source_id", "target_id", "max_transfer_mbps")
TRAFFIC_FIELDS = (
    "timestamp",
    "station_id",
    "demand_mbps",
    "active_users",
    "event_flag",
    "available",
)
_START = datetime(2025, 1, 1, tzinfo=UTC)
_STEP = timedelta(minutes=5)
_GENERATOR_VERSION = "1.0.0"


def _write_rows(path: Path, fields: tuple[str, ...], rows: list[dict[str, object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def generate_dataset(
    output_dir: str | Path,
    *,
    seed: int = 2026,
    station_count: int = 10,
    days: int = 30,
) -> dict[str, Path]:
    """Write stations.csv, links.csv, and traffic.csv using a stable seed."""
    if not 10 <= station_count <= 20:
        raise ValueError("station_count must be between 10 and 20")
    if days < 1:
        raise ValueError("days must be at least 1")
    if type(seed) is not int:
        raise TypeError("seed must be an integer")

    output = Path(output_dir)
    output.mkdir(parents=True, exist_ok=True)
    randomizer = random.Random(seed)
    event_start_day = max(1, round(days * 0.9))
    failure_day = max(1, round(days * 0.87))
    stations: list[dict[str, object]] = []
    for index in range(station_count):
        stations.append(
            {
                "station_id": f"station-{index + 1:02d}",
                "x": round((index % 5) * 1.2 + randomizer.uniform(-0.15, 0.15), 4),
                "y": round((index // 5) * 1.2 + randomizer.uniform(-0.15, 0.15), 4),
                "capacity_mbps": 100 + (index % 5) * 20,
            }
        )

    links: list[dict[str, object]] = []
    for index, station in enumerate(stations):
        next_station = stations[(index + 1) % station_count]
        links.extend(
            (
                {
                    "source_id": station["station_id"],
                    "target_id": next_station["station_id"],
                    "max_transfer_mbps": 25,
                },
                {
                    "source_id": next_station["station_id"],
                    "target_id": station["station_id"],
                    "max_transfer_mbps": 25,
                },
            )
        )

    station_path = output / "stations.csv"
    links_path = output / "links.csv"
    traffic_path = output / "traffic.csv"
    manifest_path = output / "dataset_manifest.json"
    _write_rows(station_path, STATION_FIELDS, stations)
    _write_rows(links_path, LINK_FIELDS, links)

    with traffic_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(
            stream, fieldnames=TRAFFIC_FIELDS, lineterminator="\n"
        )
        writer.writeheader()
        for step in range(days * 24 * 12):
            timestamp = _START + step * _STEP
            hour = timestamp.hour + timestamp.minute / 60
            daytime_peak = 0.32 if 7 <= hour < 11 or 17 <= hour < 22 else 0.0
            overnight_dip = -0.12 if hour < 5 else 0.0
            weekend_adjustment = -0.06 if timestamp.weekday() >= 5 else 0.0
            event_active = (
                event_start_day <= timestamp.day < event_start_day + 2
                and 17 <= hour < 20
            )
            for index, station in enumerate(stations):
                event_station = event_active and index in {0, 3, 6}
                load = (
                    0.43
                    + daytime_peak
                    + overnight_dip
                    + weekend_adjustment
                    + (0.35 if event_station else 0.0)
                    + randomizer.uniform(-0.035, 0.035)
                )
                capacity = int(station["capacity_mbps"])
                demand = round(max(0.0, capacity * load), 3)
                failed = (
                    index == 0
                    and timestamp.day == failure_day
                    and 18 <= hour < 20
                )
                writer.writerow(
                    {
                        "timestamp": timestamp.isoformat().replace("+00:00", "Z"),
                        "station_id": station["station_id"],
                        "demand_mbps": demand,
                        "active_users": round(demand * 1.7),
                        "event_flag": int(event_station),
                        "available": int(not failed),
                    }
                )

    manifest_path.write_text(
        json.dumps(
            {
                "generator_version": _GENERATOR_VERSION,
                "seed": seed,
                "station_count": station_count,
                "days": days,
                "step_minutes": 5,
                "start_timestamp": _START.isoformat().replace("+00:00", "Z"),
                "schemas": {
                    "stations": list(STATION_FIELDS),
                    "links": list(LINK_FIELDS),
                    "traffic": list(TRAFFIC_FIELDS),
                },
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )
    return {
        "stations": station_path,
        "links": links_path,
        "traffic": traffic_path,
        "manifest": manifest_path,
    }


def _read_csv(path: str | Path, expected_fields: tuple[str, ...]) -> list[dict[str, str]]:
    with Path(path).open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        if tuple(reader.fieldnames or ()) != expected_fields:
            raise ValueError(
                f"{Path(path).name} columns must be {', '.join(expected_fields)}"
            )
        return list(reader)


def validate_dataset(
    stations_path: str | Path,
    links_path: str | Path,
    traffic_path: str | Path,
) -> list[str]:
    """Return all schema and row-level data quality errors found in the CSVs."""
    errors: list[str] = []
    try:
        stations = _read_csv(stations_path, STATION_FIELDS)
        links = _read_csv(links_path, LINK_FIELDS)
        traffic = _read_csv(traffic_path, TRAFFIC_FIELDS)
    except (OSError, UnicodeDecodeError, csv.Error, ValueError) as exc:
        return [str(exc)]

    station_ids: set[str] = set()
    if not 10 <= len(stations) <= 20:
        errors.append("stations.csv: expected between 10 and 20 stations")
    for line, row in enumerate(stations, start=2):
        station_id = row["station_id"]
        if not station_id or station_id in station_ids:
            errors.append(f"stations.csv:{line}: empty or duplicate station_id")
        station_ids.add(station_id)
        try:
            x, y = float(row["x"]), float(row["y"])
            capacity = float(row["capacity_mbps"])
            if not all(math.isfinite(value) for value in (x, y, capacity)):
                raise ValueError
            if capacity <= 0:
                errors.append(f"stations.csv:{line}: capacity_mbps must be positive")
        except ValueError:
            errors.append(f"stations.csv:{line}: invalid coordinates or capacity")

    seen_links: set[tuple[str, str]] = set()
    for line, row in enumerate(links, start=2):
        source, target = row["source_id"], row["target_id"]
        key = (source, target)
        if source not in station_ids or target not in station_ids or source == target:
            errors.append(f"links.csv:{line}: unknown or identical endpoint")
        if key in seen_links:
            errors.append(f"links.csv:{line}: duplicate link")
        seen_links.add(key)
        try:
            limit = float(row["max_transfer_mbps"])
            if not math.isfinite(limit) or limit <= 0:
                raise ValueError
        except ValueError:
            errors.append(f"links.csv:{line}: max_transfer_mbps must be positive")

    last_timestamp: dict[str, datetime] = {}
    first_timestamp: dict[str, datetime] = {}
    traffic_counts: dict[str, int] = {station_id: 0 for station_id in station_ids}
    seen_traffic: set[tuple[str, str]] = set()
    for line, row in enumerate(traffic, start=2):
        station_id = row["station_id"]
        if station_id not in station_ids:
            errors.append(f"traffic.csv:{line}: unknown station_id")
            continue
        try:
            timestamp = datetime.fromisoformat(row["timestamp"].replace("Z", "+00:00"))
            if timestamp.tzinfo is None or timestamp.utcoffset() != timedelta(0):
                raise ValueError
            demand = float(row["demand_mbps"])
            users = int(row["active_users"])
            event = int(row["event_flag"])
            available = int(row["available"])
            if (
                not math.isfinite(demand)
                or demand < 0
                or users < 0
                or event not in (0, 1)
                or available not in (0, 1)
            ):
                raise ValueError
        except (ValueError, OverflowError):
            errors.append(f"traffic.csv:{line}: invalid timestamp or traffic values")
            continue
        pair = (timestamp.isoformat(), station_id)
        if pair in seen_traffic:
            errors.append(f"traffic.csv:{line}: duplicate station timestamp")
        seen_traffic.add(pair)
        previous = last_timestamp.get(station_id)
        if previous is not None and timestamp - previous != _STEP:
            errors.append(
                f"traffic.csv:{line}: timestamps are not consecutive 5-minute UTC steps"
            )
        first_timestamp.setdefault(station_id, timestamp)
        last_timestamp[station_id] = timestamp
        traffic_counts[station_id] += 1
    counts = set(traffic_counts.values())
    if not traffic or (counts and len(counts) != 1):
        errors.append("traffic.csv: station series are empty or have different lengths")
    if len(set(first_timestamp.values())) > 1 or len(set(last_timestamp.values())) > 1:
        errors.append("traffic.csv: station series do not cover the same time range")
    return errors


def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("data"))
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--stations", type=int, default=10)
    parser.add_argument("--days", type=int, default=30)
    args = parser.parse_args()
    paths = generate_dataset(
        args.output_dir,
        seed=args.seed,
        station_count=args.stations,
        days=args.days,
    )
    errors = validate_dataset(paths["stations"], paths["links"], paths["traffic"])
    if errors:
        raise SystemExit("\n".join(errors))
    for name, path in paths.items():
        print(f"{name}: {path}")


if __name__ == "__main__":
    _main()
