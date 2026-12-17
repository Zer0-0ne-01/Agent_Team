"""Persisted network calculations over validated CSV observations."""

import csv
import hashlib
import io
import logging
import math
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from threading import BoundedSemaphore

from backend.database import TaskStore
from backend.forecasting import evaluate_last_value, forecast_last_value
from backend.schemas import TaskCreate, TaskStatus
from backend.simulator import simulate_step

logger = logging.getLogger(__name__)
_SLOTS = BoundedSemaphore(2)


def read_csv_file(data_dir: Path, name: str) -> tuple[list[dict], bytes]:
    path = data_dir / name
    if data_dir.is_symlink() or path.is_symlink():
        raise ValueError(f"{name}: symbolic links are not supported")
    if not path.is_file():
        raise ValueError(f"{name}: file is missing")
    if path.stat().st_size > 50_000_000:
        raise ValueError(f"{name}: file exceeds 50 MB")
    content = path.read_bytes()
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline=""))
    if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
        raise ValueError(f"{name}: invalid header")
    required = {
        "stations.csv": {"station_id", "capacity_mbps"},
        "links.csv": {"source_id", "target_id", "max_transfer_mbps"},
        "traffic.csv": {"timestamp", "station_id", "demand_mbps", "available"},
    }.get(name, set())
    if not required <= set(reader.fieldnames):
        raise ValueError(f"{name}: missing required columns")
    records = list(reader)
    if any(None in row or None in row.values() for row in records):
        raise ValueError(f"{name}: invalid column count")
    return records, content


def _number(value: str, field: str, *, positive=False) -> float:
    number = float(value)
    if not math.isfinite(number) or number < 0 or (positive and number == 0):
        raise ValueError(f"{field}: invalid numeric value")
    return number


def _boolean(value: str) -> bool:
    if value.lower() not in {"true", "false", "0", "1"}:
        raise ValueError("traffic.csv: invalid boolean")
    return value.lower() in {"true", "1"}


def load_network(data_dir: Path) -> tuple[list, list, list, str]:
    stations, station_bytes = read_csv_file(data_dir, "stations.csv")
    links, link_bytes = read_csv_file(data_dir, "links.csv")
    traffic, traffic_bytes = read_csv_file(data_dir, "traffic.csv")
    if not stations or not traffic:
        raise ValueError("stations.csv and traffic.csv must not be empty")
    station_ids = set()
    for row in stations:
        identity = row["station_id"].strip()
        if not identity or identity in station_ids:
            raise ValueError("stations.csv: empty or duplicate station_id")
        row["station_id"] = identity
        station_ids.add(identity)
        row["capacity_mbps"] = _number(
            row["capacity_mbps"], "capacity_mbps", positive=True
        )
        for coordinate in ("x", "y"):
            if coordinate in row:
                value = float(row[coordinate])
                if not math.isfinite(value):
                    raise ValueError("stations.csv: invalid coordinate")
                row[coordinate] = value
    seen_links = set()
    for row in links:
        pair = (row["source_id"], row["target_id"])
        if pair in seen_links or pair[0] == pair[1] or not set(pair) <= station_ids:
            raise ValueError("links.csv: duplicate or invalid endpoints")
        seen_links.add(pair)
        row["max_transfer_mbps"] = _number(
            row["max_transfer_mbps"], "max_transfer_mbps", positive=True
        )
    snapshots = defaultdict(set)
    for row in traffic:
        stamp = datetime.fromisoformat(row["timestamp"])
        if stamp.tzinfo is None:
            raise ValueError("traffic.csv: timestamp requires a timezone")
        row["timestamp"] = stamp.astimezone(UTC).isoformat().replace("+00:00", "Z")
        identity = row["station_id"]
        seen = snapshots[row["timestamp"]]
        if identity not in station_ids or identity in seen:
            raise ValueError("traffic.csv: unknown or duplicate station timestamp")
        seen.add(identity)
        row["demand_mbps"] = _number(row["demand_mbps"], "demand_mbps")
        row["available"] = _boolean(row["available"])
        row["event_flag"] = _boolean(row.get("event_flag", "false"))
    stamps = sorted(snapshots)
    if any(ids != station_ids for ids in snapshots.values()):
        raise ValueError("traffic.csv: incomplete station observations")
    if any(
        datetime.fromisoformat(b) - datetime.fromisoformat(a) != timedelta(minutes=5)
        for a, b in pairwise(stamps)
    ):
        raise ValueError(
            "traffic.csv: observations must use consecutive 5-minute steps"
        )
    traffic.sort(key=lambda row: (row["timestamp"], row["station_id"]))
    digest = hashlib.sha256()
    for name, content in (
        ("stations.csv", station_bytes),
        ("links.csv", link_bytes),
        ("traffic.csv", traffic_bytes),
    ):
        digest.update(name.encode())
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return stations, links, traffic, digest.hexdigest()


def _slice(traffic: list[dict], scenario: str) -> tuple[str, list[dict]]:
    snapshots = defaultdict(list)
    for row in traffic:
        snapshots[row["timestamp"]].append(row)
    candidates = list(snapshots)
    if scenario == "event":
        candidates = [
            stamp
            for stamp in candidates
            if any(r["event_flag"] for r in snapshots[stamp])
        ]
    elif scenario == "station_failure":
        candidates = [
            stamp
            for stamp in candidates
            if any(not r["available"] for r in snapshots[stamp])
        ]
    if not candidates:
        raise ValueError("traffic.csv: requested scenario has no observations")
    anchor = (
        max(candidates)
        if scenario == "normal"
        else max(
            candidates,
            key=lambda stamp: (sum(r["demand_mbps"] for r in snapshots[stamp]), stamp),
        )
    )
    return anchor, snapshots[anchor]


def _checks(stations: list, links: list, simulation: dict) -> dict[str, bool]:
    before = {row["station_id"]: row for row in simulation["before"]}
    after = {row["station_id"]: row for row in simulation["after"]}
    limits = {(r["source_id"], r["target_id"]): r["max_transfer_mbps"] for r in links}
    totals = defaultdict(float)
    balances = {key: value["demand_mbps"] for key, value in before.items()}
    available = True
    for transfer in simulation["transfers"]:
        source, target, amount = (
            transfer["source_id"],
            transfer["target_id"],
            transfer["amount_mbps"],
        )
        totals[(source, target)] += amount
        balances[source] -= amount
        balances[target] += amount
        available = available and after[target]["available"]
    recipients = {target for _, target in totals}
    return {
        "demand_conservation": math.isclose(
            sum(r["demand_mbps"] for r in before.values()),
            sum(r["demand_mbps"] for r in after.values()),
            abs_tol=1e-5,
        ),
        "capacity_limits": all(
            0 <= amount <= limits.get(pair, -1) + 1e-5
            for pair, amount in totals.items()
        )
        and all(
            after[key]["demand_mbps"] <= after[key]["capacity_mbps"] * 0.85 + 1e-5
            for key in recipients
        ),
        "unavailable_stations": available,
        "transfer_balance": all(
            math.isclose(balances[key], after[key]["demand_mbps"], abs_tol=1e-5)
            for key in balances
        ),
    }


class CsvTaskRunner:
    def __init__(self, store: TaskStore, context_root: Path) -> None:
        self.store = store
        self.root = Path(context_root)

    def execute(self, task_id: str) -> None:
        with _SLOTS:
            self._execute(task_id)

    def _execute(self, task_id: str) -> None:
        agent = "data_engineer"
        try:
            task = TaskCreate.model_validate(self.store.get_payload(task_id))
            self.store.update_status(task_id, TaskStatus.ANALYZING)
            self.store.update_agent_status(task_id, agent, "running")
            stations, links, traffic, digest = load_network(self.root / "data")
            self.store.save_result(
                task_id, "network", {"stations": stations, "links": links}
            )
            anchor, snapshot = _slice(traffic, task.scenario_id)
            history = [row for row in traffic if row["timestamp"] <= anchor]
            self.store.update_agent_status(task_id, agent, "completed")
            agent = "analyst"
            self.store.update_agent_status(task_id, agent, "running")
            capacity = {row["station_id"]: row["capacity_mbps"] for row in stations}
            overloads = sum(
                row["demand_mbps"] > capacity[row["station_id"]] or not row["available"]
                for row in snapshot
            )
            assumption = f"Симуляция предполагает неизменную прогнозную нагрузку в течение {task.horizon_min} минут."
            self.store.save_result(
                task_id,
                "analysis",
                {
                    "summary": f"Обработано {len(traffic)} наблюдений, {len(stations)} станций. Срез {anchor}; перегруженных или недоступных станций: {overloads}.",
                    "findings": [
                        "Источник: CSV репозитория, синтетическая сеть.",
                        "Прогноз: последнее доступное наблюдение (last-value-v1).",
                    ],
                    "risks": [
                        assumption,
                        "Независимый Sandbox Runner не запускался.",
                    ],
                },
            )
            self.store.save_result(
                task_id,
                "provenance",
                {
                    "source": "data/traffic.csv",
                    "synthetic_data": True,
                    "method": "last-value-v1",
                    "dataset_sha256": digest,
                    "row_count": len(traffic),
                    "history_row_count": len(history),
                    "observation_at": anchor,
                    "period_start": traffic[0]["timestamp"],
                    "period_end": traffic[-1]["timestamp"],
                    "simulation_assumption": assumption,
                },
            )
            cutoff = datetime.fromisoformat(anchor) - timedelta(hours=2)
            self.store.save_result(
                task_id,
                "history",
                [
                    {
                        "station_id": row["station_id"],
                        "timestamp": row["timestamp"],
                        "load_pct": row["demand_mbps"]
                        / capacity[row["station_id"]]
                        * 100,
                    }
                    for row in history
                    if datetime.fromisoformat(row["timestamp"]) >= cutoff
                    and row["available"]
                ],
            )
            self.store.update_agent_status(task_id, agent, "completed")
            self.store.update_status(task_id, TaskStatus.DEVELOPING)
            agent = "ml_engineer"
            self.store.update_agent_status(task_id, agent, "running")
            forecast = forecast_last_value(history, stations, task.horizon_min)
            notes = []
            try:
                measured = evaluate_last_value(history, stations, [task.horizon_min])[0]
                metrics = {
                    "rmse_mbps": measured["rmse_mbps"],
                    "mae_mbps": measured["mae_mbps"],
                    "overload_precision": measured["precision"],
                    "overload_recall": measured["recall"],
                    "sample_count": measured["samples"],
                }
            except ValueError as exc:
                metrics = {}
                notes.append(f"Метрики недоступны: {exc}")
            metrics.update(
                {"model_version": "last-value-v1", "horizon_min": task.horizon_min}
            )
            self.store.save_result(
                task_id, "ml", {"forecast": forecast, "metrics": metrics}
            )
            self.store.update_agent_status(task_id, agent, "completed")
            self.store.update_status(task_id, TaskStatus.TESTING)
            agent = "runner"
            self.store.update_agent_status(task_id, agent, "running")
            simulation = simulate_step(
                stations,
                links,
                {p["station_id"]: p["predicted_demand_mbps"] for p in forecast},
                available={r["station_id"]: r["available"] for r in snapshot},
                step_minutes=task.horizon_min,
            )
            checks = _checks(stations, links, simulation)
            if not all(checks.values()):
                raise ArithmeticError("simulation checks failed")

            def totals(state, minutes):
                return {
                    "overloaded_station_minutes": minutes,
                    "unmet_demand_megabits": round(
                        sum(row["unmet_demand_mbps"] for row in state)
                        * task.horizon_min
                        * 60,
                        6,
                    ),
                }

            simulation["comparison"] = {
                "baseline": totals(
                    simulation["before"],
                    simulation["before_overloaded_station_minutes"],
                ),
                "optimized": totals(
                    simulation["after"], simulation["after_overloaded_station_minutes"]
                ),
            }
            simulation["warnings"].extend(notes)
            self.store.save_result(
                task_id,
                "tests",
                {
                    "simulation": simulation,
                    "metrics": metrics,
                    "review_status": "computed",
                    "summary": "Расчёт и внутренние проверки выполнены. Независимая проверка не запускалась.",
                    "issues": simulation["warnings"],
                    "evidence": {
                        "checks": checks,
                        "required_checks": list(checks),
                        "independent": False,
                    },
                },
            )
            self.store.update_agent_status(task_id, agent, "completed")
            self.store.update_agent_status(task_id, "reviewer", "skipped")
            if task.use_llm:
                from backend.router import review_task
                if not review_task(self.store, task_id, task):
                    return
            if simulation["warnings"]:
                self.store.set_warning(task_id, "; ".join(simulation["warnings"]))
            else:
                self.store.update_status(task_id, TaskStatus.COMPLETED)
        except (ValueError, KeyError, OSError, UnicodeError, csv.Error) as exc:
            self.store.fail(task_id, f"CSV: {exc}", agent=agent)
        except Exception as exc:
            self.store.fail(
                task_id, f"CSV calculation failed ({type(exc).__name__})", agent=agent
            )
            logger.exception("CSV task %s failed", task_id)
