"""Capacity-constrained demand transfer simulation for adjacent stations."""

import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any


def simulate_step(
    stations: Sequence[Mapping[str, Any]],
    links: Sequence[Mapping[str, Any]],
    demand_mbps: Mapping[str, float],
    *,
    available: Mapping[str, bool | str | int] | None = None,
    reserve_fraction: float = 0.15,
    step_minutes: int = 5,
) -> dict[str, Any]:
    """Move excess demand over allowed links without exceeding target reserve."""
    if not math.isfinite(reserve_fraction) or not 0 <= reserve_fraction < 1:
        raise ValueError("reserve_fraction must be in [0, 1)")
    if step_minutes <= 0:
        raise ValueError("step_minutes must be positive")
    if not stations:
        raise ValueError("stations must not be empty")

    capacities: dict[str, float] = {}
    availability: dict[str, bool] = {}
    for station in stations:
        station_id = str(station["station_id"])
        capacity = _finite_nonnegative(station["capacity_mbps"], "capacity_mbps")
        if not station_id or station_id in capacities or capacity <= 0:
            raise ValueError("stations must have unique IDs and positive capacity")
        capacities[station_id] = capacity
        availability[station_id] = (
            _as_bool(available[station_id])
            if available is not None and station_id in available
            else _as_bool(station.get("available", True))
        )
    if set(demand_mbps) != set(capacities):
        raise ValueError("demand_mbps must contain exactly the configured stations")

    original = {
        station_id: _finite_nonnegative(demand_mbps[station_id], "demand_mbps")
        for station_id in capacities
    }
    current = dict(original)
    link_remaining: dict[tuple[str, str], float] = {}
    for link in links:
        source, target = str(link["source_id"]), str(link["target_id"])
        limit = _finite_nonnegative(link["max_transfer_mbps"], "max_transfer_mbps")
        if (
            source not in capacities
            or target not in capacities
            or source == target
            or limit <= 0
            or (source, target) in link_remaining
        ):
            raise ValueError("links must have unique valid endpoints and positive limits")
        link_remaining[(source, target)] = limit

    def excess(station_id: str) -> float:
        if not availability[station_id]:
            return current[station_id]
        return max(0.0, current[station_id] - capacities[station_id])

    sources = sorted(
        capacities,
        key=lambda station_id: (-excess(station_id), station_id),
    )
    transfers: list[dict[str, float | str]] = []
    for source in sources:
        for (link_source, target), remaining in sorted(
            link_remaining.items(), key=lambda item: (-item[1], item[0][1])
        ):
            if link_source != source or not availability[target]:
                continue
            target_limit = capacities[target] * (1 - reserve_fraction)
            spare = max(0.0, target_limit - current[target])
            amount = min(excess(source), spare, remaining)
            if amount <= 1e-9:
                continue
            current[source] -= amount
            current[target] += amount
            link_remaining[(source, target)] -= amount
            transfers.append(
                {"source_id": source, "target_id": target, "amount_mbps": round(amount, 6)}
            )

    before = _station_summary(capacities, availability, original)
    after = _station_summary(capacities, availability, current)
    before_overload = sum(
        step_minutes
        for station_id in capacities
        if _is_overloaded(station_id, capacities, availability, original)
    )
    after_overload = sum(
        step_minutes
        for station_id in capacities
        if _is_overloaded(station_id, capacities, availability, current)
    )
    unmet = sum(
        _unmet(station_id, capacities, availability, current)
        for station_id in capacities
    )
    demand_conserved = math.isclose(
        sum(original.values()), sum(current.values()), rel_tol=1e-9, abs_tol=1e-6
    )
    if not demand_conserved:
        raise ArithmeticError("simulation violated demand conservation")
    warnings = []
    if unmet > 1e-6:
        warnings.append(
            f"{unmet:.3f} Mbps demand remains unserved after available transfers"
        )
    return {
        "transfers": transfers,
        "before": before,
        "after": after,
        "unmet_demand_mbps": round(unmet, 6),
        "before_overloaded_station_minutes": before_overload,
        "after_overloaded_station_minutes": after_overload,
        "overloaded_station_minutes": after_overload,
        "demand_conserved": demand_conserved,
        "warnings": warnings,
    }


def simulate_traffic(
    rows: Sequence[Mapping[str, Any]],
    stations: Sequence[Mapping[str, Any]],
    links: Sequence[Mapping[str, Any]],
    *,
    reserve_fraction: float = 0.15,
    step_minutes: int = 5,
) -> dict[str, Any]:
    """Compare baseline and transfer results over the same observed time series."""
    by_time: dict[str, dict[str, Mapping[str, Any]]] = defaultdict(dict)
    station_ids = {str(station["station_id"]) for station in stations}
    for row in rows:
        timestamp = str(row["timestamp"])
        _parse_timestamp(timestamp)
        station_id = str(row["station_id"])
        if station_id not in station_ids or station_id in by_time[timestamp]:
            raise ValueError("traffic contains an unknown or duplicate station timestamp")
        by_time[timestamp][station_id] = row
    if not by_time:
        raise ValueError("rows must not be empty")

    baseline_minutes = optimized_minutes = 0
    baseline_unmet = optimized_unmet = 0.0
    capacities = _capacity_map(stations)
    demand_totals: dict[str, list[float]] = {
        station_id: [0.0, 0.0] for station_id in station_ids
    }
    transfer_totals: dict[tuple[str, str], float] = defaultdict(float)
    expected_count = len(station_ids)

    ordered_timestamps = sorted(by_time, key=_parse_timestamp)
    if any(
        _parse_timestamp(current) - _parse_timestamp(previous)
        != timedelta(minutes=step_minutes)
        for previous, current in zip(ordered_timestamps, ordered_timestamps[1:])
    ):
        raise ValueError(f"traffic must use consecutive {step_minutes}-minute steps")

    for timestamp in ordered_timestamps:
        step = by_time[timestamp]
        if set(step) != station_ids:
            raise ValueError(f"traffic at {timestamp} does not contain every station")
        demands = {
            station_id: _finite_nonnegative(step[station_id]["demand_mbps"], "demand_mbps")
            for station_id in station_ids
        }
        availability = {
            station_id: _as_bool(step[station_id]["available"])
            for station_id in station_ids
        }
        result = simulate_step(
            stations,
            links,
            demands,
            available=availability,
            reserve_fraction=reserve_fraction,
            step_minutes=step_minutes,
        )
        baseline_minutes += int(result["before_overloaded_station_minutes"])
        optimized_minutes += int(result["after_overloaded_station_minutes"])
        baseline_unmet += sum(
            _unmet(station_id, capacities, availability, demands)
            for station_id in station_ids
        )
        optimized_unmet += float(result["unmet_demand_mbps"])
        before_by_id = {item["station_id"]: item for item in result["before"]}
        after_by_id = {item["station_id"]: item for item in result["after"]}
        for station_id in station_ids:
            demand_totals[station_id][0] += float(before_by_id[station_id]["demand_mbps"])
            demand_totals[station_id][1] += float(after_by_id[station_id]["demand_mbps"])
        for transfer in result["transfers"]:
            key = (str(transfer["source_id"]), str(transfer["target_id"]))
            transfer_totals[key] += float(transfer["amount_mbps"])

    if expected_count == 0:
        raise ValueError("stations must not be empty")
    before = [
        {
            "station_id": station_id,
            "total_demand_mbps": round(values[0], 6),
        }
        for station_id, values in sorted(demand_totals.items())
    ]
    after = [
        {
            "station_id": station_id,
            "total_demand_mbps": round(values[1], 6),
        }
        for station_id, values in sorted(demand_totals.items())
    ]
    total_before = sum(item["total_demand_mbps"] for item in before)
    total_after = sum(item["total_demand_mbps"] for item in after)
    conserved = math.isclose(total_before, total_after, rel_tol=1e-9, abs_tol=1e-5)
    if not conserved:
        raise ArithmeticError("simulation violated demand conservation")
    reduction = (
        round((baseline_minutes - optimized_minutes) / baseline_minutes, 6)
        if baseline_minutes
        else None
    )
    return {
        "steps": len(by_time),
        "before": before,
        "after": after,
        "transfers": [
            {
                "source_id": source,
                "target_id": target,
                "amount_mbps": round(amount, 6),
            }
            for (source, target), amount in sorted(transfer_totals.items())
        ],
        "baseline_unmet_demand_mbps_sum": round(baseline_unmet, 6),
        "unmet_demand_mbps_sum": round(optimized_unmet, 6),
        "baseline_overloaded_station_minutes": baseline_minutes,
        "overloaded_station_minutes": optimized_minutes,
        "overload_reduction_fraction": reduction,
        "demand_conserved": conserved,
        "warnings": (
            ["No baseline overloaded station-minutes; reduction is not applicable."]
            if baseline_minutes == 0
            else []
        ),
    }


def _station_summary(
    capacities: Mapping[str, float],
    availability: Mapping[str, bool],
    demands: Mapping[str, float],
) -> list[dict[str, Any]]:
    summary = []
    for station_id in sorted(capacities):
        demand = demands[station_id]
        is_available = availability[station_id]
        summary.append(
            {
                "station_id": station_id,
                "demand_mbps": round(demand, 6),
                "capacity_mbps": capacities[station_id],
                "available": is_available,
                "load_pct": (
                    round(demand / capacities[station_id] * 100, 3)
                    if is_available
                    else None
                ),
                "unmet_demand_mbps": round(
                    _unmet(station_id, capacities, availability, demands), 6
                ),
            }
        )
    return summary


def _unmet(
    station_id: str,
    capacities: Mapping[str, float],
    availability: Mapping[str, bool],
    demands: Mapping[str, float],
) -> float:
    if not availability[station_id]:
        return demands[station_id]
    return max(0.0, demands[station_id] - capacities[station_id])


def _is_overloaded(
    station_id: str,
    capacities: Mapping[str, float],
    availability: Mapping[str, bool],
    demands: Mapping[str, float],
) -> bool:
    return _unmet(station_id, capacities, availability, demands) > 1e-9


def _capacity_map(stations: Sequence[Mapping[str, Any]]) -> dict[str, float]:
    return {
        str(station["station_id"]): _finite_nonnegative(
            station["capacity_mbps"], "capacity_mbps"
        )
        for station in stations
    }


def _finite_nonnegative(value: Any, name: str) -> float:
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"{name} must be finite and non-negative")
    return number


def _as_bool(value: Any) -> bool:
    if isinstance(value, str):
        if value not in {"0", "1", "true", "false", "True", "False"}:
            raise ValueError("availability must be 0 or 1")
        return value in {"1", "true", "True"}
    if isinstance(value, bool):
        return value
    if type(value) is int and value in (0, 1):
        return bool(value)
    raise ValueError("availability must be 0 or 1")


def _parse_timestamp(value: str) -> datetime:
    timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if timestamp.tzinfo is None:
        raise ValueError("timestamps must include a timezone")
    return timestamp
