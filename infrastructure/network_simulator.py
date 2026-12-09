"""Discrete, directed traffic redistribution using observed and forecast demand."""

import argparse
import csv
import json
import math
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path


class InputError(ValueError):
    """Invalid or incomplete simulator input."""


def utc(value: str) -> datetime:
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is None:
            raise ValueError
        return stamp.astimezone(timezone.utc)
    except (ValueError, TypeError) as exc:
        raise InputError(f"Expected timestamp with UTC offset, got {value!r}") from exc


def number(value: float, name: str, *, nonnegative: bool = True) -> None:
    if type(value) not in (int, float):
        raise InputError(f"Invalid {name}: expected a number")
    try:
        finite = math.isfinite(value)
    except OverflowError as exc:
        raise InputError(f"Invalid {name}: outside the supported numeric range") from exc
    if not finite or (nonnegative and value < 0):
        raise InputError(f"Invalid {name}: {value!r}")


def identifier(value: str) -> None:
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise InputError(f"Invalid station_id: {value!r}")


@dataclass(frozen=True)
class Station:
    station_id: str
    x: float
    y: float
    capacity_mbps: float


@dataclass(frozen=True)
class Link:
    source_id: str
    target_id: str
    max_transfer_mbps: float


@dataclass(frozen=True)
class Traffic:
    timestamp: str
    station_id: str
    demand_mbps: float
    active_users: int
    event_flag: bool
    available: bool


@dataclass(frozen=True)
class Forecast:
    station_id: str
    forecast_at: str
    horizon_min: int
    predicted_demand_mbps: float
    predicted_load_pct: float | None
    risk: bool
    model_version: str

    def validate(self, station: Station) -> None:
        utc(self.forecast_at)
        if type(self.horizon_min) is not int or not 1 <= self.horizon_min <= 1440:
            raise InputError("horizon_min must be an integer in [1, 1440]")
        number(self.predicted_demand_mbps, "predicted_demand_mbps")
        if type(self.risk) is not bool:
            raise InputError("risk must be a boolean")
        if not isinstance(self.model_version, str) or not self.model_version.strip():
            raise InputError("model_version must be a nonempty string")
        expected = (
            self.predicted_demand_mbps / station.capacity_mbps * 100
            if station.capacity_mbps else None
        )
        if expected is None:
            if self.predicted_load_pct is not None:
                raise InputError("predicted_load_pct must be null at zero nominal capacity")
        else:
            number(self.predicted_load_pct, "predicted_load_pct")
            if not math.isclose(self.predicted_load_pct, expected, abs_tol=0.01):
                raise InputError("predicted_load_pct differs from demand / nominal capacity")
        if self.risk != (expected > 85 if expected is not None else self.predicted_demand_mbps > 0):
            raise InputError("risk differs from the >85% rule")


@dataclass(frozen=True)
class Transfer:
    timestamp: str
    source_id: str
    target_id: str
    mbps: float


@dataclass(frozen=True)
class StationState:
    timestamp: str
    station_id: str
    demand_mbps: float
    capacity_mbps: float
    served_mbps: float
    unmet_mbps: float
    reserve_mbps: float
    load_pct: float | None
    overloaded: bool
    risk: bool
    available: bool
    active_users: int
    event_flag: bool


@dataclass(frozen=True)
class Metrics:
    overloaded_station_count: int
    overloaded_station_minutes: float
    unmet_demand_megabits: float
    transferred_megabits: float


@dataclass(frozen=True)
class Comparison:
    baseline: Metrics
    optimized: Metrics
    overloaded_station_minutes_saved: float
    unmet_demand_megabits_saved: float
    reduction_pct: float | None


@dataclass(frozen=True)
class SimulationResult:
    transfers: tuple[Transfer, ...]
    before: tuple[StationState, ...]
    after: tuple[StationState, ...]
    step_minutes: dict[str, float]
    unmet_demand: float
    overloaded_station_minutes: float
    warnings: tuple[str, ...]
    metrics: Comparison

    def to_dict(self) -> dict:
        return asdict(self)


def _state(row: Traffic, timestamp: str, capacity: float, demand: float) -> StationState:
    return StationState(
        timestamp, row.station_id, demand, capacity, min(demand, capacity),
        max(0.0, demand - capacity), max(0.0, capacity - demand),
        demand / capacity * 100 if capacity else None,
        demand > capacity, demand > 0.85 * capacity, capacity > 0,
        row.active_users, row.event_flag,
    )


@dataclass
class _Snapshot:
    timestamp: str
    capacity: dict[str, float]
    demand: dict[str, float]
    predicted: dict[str, float]

    def redistribute(self, links: list[Link]) -> list[Transfer]:
        initial = self.demand.copy()
        remaining = self.predicted.copy()
        applied = []
        for link in links:
            source, target = link.source_id, link.target_id
            source_cap, target_cap = self.capacity[source], self.capacity[target]
            if not source_cap or initial[source] <= source_cap:
                continue
            if self.predicted[source] <= source_cap:
                continue
            delta = min(
                max(0.0, self.demand[source] - 0.95 * source_cap),
                max(0.0, remaining[source] - 0.95 * source_cap),
                max(0.0, target_cap - self.demand[target]),
                max(0.0, target_cap - remaining[target]),
                link.max_transfer_mbps,
            )
            if delta > 0:
                self.demand[source] -= delta
                self.demand[target] += delta
                remaining[source] -= delta
                remaining[target] += delta
                applied.append(Transfer(self.timestamp, source, target, delta))
        return applied


class NetworkSimulator:
    def __init__(self, stations: Iterable[Station], links: Iterable[Link]) -> None:
        self.stations: dict[str, Station] = {}
        for station in stations:
            identifier(station.station_id)
            if station.station_id in self.stations:
                raise InputError(f"Duplicate station: {station.station_id}")
            number(station.x, "x", nonnegative=False)
            number(station.y, "y", nonnegative=False)
            number(station.capacity_mbps, "capacity_mbps")
            self.stations[station.station_id] = station
        if not self.stations:
            raise InputError("At least one station is required")
        edges = {}
        for link in links:
            edge = (link.source_id, link.target_id)
            if edge in edges or edge[0] == edge[1] or set(edge) - self.stations.keys():
                raise InputError(f"Duplicate or invalid directed edge: {edge}")
            number(link.max_transfer_mbps, "max_transfer_mbps")
            edges[edge] = link
        self.links = [edges[key] for key in sorted(edges)]

    def _traffic(self, traffic: Iterable[Traffic]) -> dict[datetime, dict[str, Traffic]]:
        grouped = defaultdict(dict)
        for row in traffic:
            stamp = utc(row.timestamp)
            if row.station_id not in self.stations or row.station_id in grouped[stamp]:
                raise InputError(f"Unknown station or duplicate traffic row: {row.station_id}")
            number(row.demand_mbps, "demand_mbps")
            if type(row.active_users) is not int or row.active_users < 0:
                raise InputError("active_users must be a nonnegative integer")
            if type(row.available) is not bool or type(row.event_flag) is not bool:
                raise InputError("available and event_flag must be booleans")
            grouped[stamp][row.station_id] = row
        if not grouped:
            raise InputError("At least one traffic step is required")
        for stamp, step in grouped.items():
            missing = self.stations.keys() - step.keys()
            if missing:
                raise InputError(f"Incomplete step {stamp.isoformat()}: {sorted(missing)}")
        return grouped

    def run(
        self,
        traffic: Iterable[Traffic],
        *,
        final_step_minutes: float,
        optimize: bool = True,
        forecasts: Iterable[Forecast] = (),
    ) -> SimulationResult:
        number(final_step_minutes, "final_step_minutes")
        if final_step_minutes == 0:
            raise InputError("final_step_minutes must be positive")
        groups = self._traffic(traffic)
        forecasts_by_target: dict[tuple[datetime, str], tuple[datetime, float]] = {}
        seen = set()
        for forecast in forecasts:
            if forecast.station_id not in self.stations:
                raise InputError(f"Unknown forecast station: {forecast.station_id}")
            forecast.validate(self.stations[forecast.station_id])
            issued = utc(forecast.forecast_at)
            target = issued + timedelta(minutes=forecast.horizon_min)
            key = (target, forecast.station_id)
            if (key, issued) in seen:
                raise InputError(f"Duplicate forecast: {key}")
            seen.add((key, issued))
            if key not in forecasts_by_target or issued > forecasts_by_target[key][0]:
                forecasts_by_target[key] = (issued, forecast.predicted_demand_mbps)
        before, after, transfers, warnings = [], [], [], []
        durations = {}
        stamps = sorted(groups)
        for index, stamp in enumerate(stamps):
            label = stamp.isoformat()
            durations[label] = (
                (stamps[index + 1] - stamp).total_seconds() / 60
                if index + 1 < len(stamps) else final_step_minutes
            )
            rows = groups[stamp]
            keys = sorted(rows)
            current = {key: rows[key].demand_mbps for key in keys}
            capacity = {
                key: self.stations[key].capacity_mbps if rows[key].available else 0.0
                for key in keys
            }
            predicted = {
                key: forecasts_by_target.get((stamp, key), (stamp, current[key]))[1]
                for key in keys
            }
            before.extend(_state(rows[k], label, capacity[k], current[k]) for k in keys)
            snapshot = _Snapshot(label, capacity, current, predicted)
            if optimize:
                transfers.extend(snapshot.redistribute(self.links))
            for key in keys:
                state = _state(rows[key], label, capacity[key], current[key])
                after.append(state)
                if state.unmet_mbps:
                    warnings.append(f"{label} {key}: {state.unmet_mbps:g} Mbps unmet")
        baseline = _metrics(before, durations, [])
        optimized = _metrics(after, durations, transfers)
        saved = baseline.overloaded_station_minutes - optimized.overloaded_station_minutes
        return SimulationResult(
            tuple(transfers), tuple(before), tuple(after), durations,
            optimized.unmet_demand_megabits, optimized.overloaded_station_minutes,
            tuple(warnings),
            Comparison(
                baseline, optimized, saved,
                baseline.unmet_demand_megabits - optimized.unmet_demand_megabits,
                saved / baseline.overloaded_station_minutes * 100
                if baseline.overloaded_station_minutes else None,
            ),
        )


def _metrics(
    states: list[StationState], durations: dict[str, float], transfers: list[Transfer],
) -> Metrics:
    overloaded = [state for state in states if state.overloaded]
    return Metrics(
        len({state.station_id for state in overloaded}),
        math.fsum(durations[state.timestamp] for state in overloaded),
        math.fsum(state.unmet_mbps * durations[state.timestamp] * 60 for state in states),
        math.fsum(item.mbps * durations[item.timestamp] * 60 for item in transfers),
    )


def _boolean(text: str) -> bool:
    values = {"0": False, "1": True, "false": False, "true": True}
    try:
        return values[text.lower()]
    except KeyError as exc:
        raise InputError(f"Invalid boolean: {text!r}") from exc


def _csv(path: Path, fields: dict) -> Iterable[dict]:
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, strict=True)
            header = reader.fieldnames or []
            if not fields.keys() <= set(header) or len(header) != len(set(header)):
                raise InputError(f"{path}: missing required columns or duplicate headers")
            for row in reader:
                try:
                    if None in row or None in row.values():
                        raise InputError("wrong number of fields")
                    yield {name: convert(row[name]) for name, convert in fields.items()}
                except ValueError as exc:
                    raise InputError(f"{path}:{reader.line_num}: {exc}") from exc
    except (OSError, UnicodeError, csv.Error) as exc:
        raise InputError(f"{path}: {exc}") from exc


def load_csv(directory: Path) -> tuple[list[Station], list[Link], list[Traffic]]:
    stations = _csv(directory / "stations.csv", {
        "station_id": str, "x": float, "y": float, "capacity_mbps": float,
    })
    links = _csv(directory / "links.csv", {
        "source_id": str, "target_id": str, "max_transfer_mbps": float,
    })
    traffic = _csv(directory / "traffic.csv", {
        "timestamp": str, "station_id": str, "demand_mbps": float,
        "active_users": int, "event_flag": _boolean, "available": _boolean,
    })
    return (
        [Station(**row) for row in stations],
        [Link(**row) for row in links],
        [Traffic(**row) for row in traffic],
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--final-step-minutes", required=True, type=float)
    parser.add_argument("--baseline", action="store_true")
    args = parser.parse_args()
    try:
        stations, links, traffic = load_csv(args.directory)
        result = NetworkSimulator(stations, links).run(
            traffic, final_step_minutes=args.final_step_minutes, optimize=not args.baseline,
        )
        print(json.dumps(result.to_dict(), ensure_ascii=True, indent=2, allow_nan=False))
    except (InputError, OverflowError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
