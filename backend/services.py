"""Repository-only agents and a bounded verifier for numeric forecasts."""

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

from backend.csv_pipeline import _checks, _slice, load_network
from backend.forecasting import evaluate_last_value, forecast_last_value
from backend.orchestrator import AgentServices
from backend.router import advise
from backend.schemas import AnalysisResult, DataResult, MLResult, TestResult
from backend.simulator import simulate_step


def observations(root, scenario):
    stations, links, traffic, digest = load_network(Path(root) / "data")
    anchor, snapshot = _slice(traffic, scenario)
    history = [r for r in traffic if r["timestamp"] <= anchor]
    return stations, links, history, snapshot, digest


def local_services(root, *, llm=False):
    def note(role, task, previous=""):
        if not llm:
            return []
        docs = (Path(root) / "README.md").read_text(encoding="utf8")
        return [advise(role, task, docs, previous)]

    def analyst(task, context):
        stations, _, history, snapshot, _ = observations(root, task.scenario_id)
        return AnalysisResult(
            summary=f"CSV · {len(stations)} станций · {history[-1]['timestamp']}",
            findings=[
                f"Недоступно станций: {sum(not r['available'] for r in snapshot)}"
            ],
            relevant_files=[item["path"] for item in context],
            plan=note("Data Analyst", task),
        )

    def engineer(task, analysis, context):
        _, _, history, _, digest = observations(root, task.scenario_id)
        return DataResult(
            summary=digest,
            row_count=len(history),
            dataset_reference="data/traffic.csv",
            data_schema={k: type(v).__name__ for k, v in history[0].items()},
            notes=note("Data Engineer", task, " ".join(analysis.plan)),
        )

    def forecast(task, analysis, data, feedback):
        stations, _, history, _, digest = observations(root, task.scenario_id)
        if digest != data.summary:
            raise ValueError("Dataset changed")
        points = forecast_last_value(history, stations, task.horizon_min)
        return MLResult(
            summary="last-value-v1",
            forecast=points,
            notes=note("ML Engineer", task, " ".join(data.notes)),
        )

    def verify(task, analysis, data, model):
        if model.source_code or model.diff or model.changed_files:
            raise ValueError("Code execution disabled")
        request = [
            str(Path(root).resolve()),
            task.scenario_id,
            task.horizon_min,
            data.summary,
            model.forecast,
        ]
        try:
            result = subprocess.run(
                [sys.executable, "-m", "backend.services"],
                cwd=Path(__file__).resolve().parents[1],
                timeout=30,
                check=True,
                input=json.dumps(request, allow_nan=False).encode(),
                capture_output=True,
                env={
                    k: v
                    for k, v in os.environ.items()
                    if k.upper()
                    in {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATH", "LANG"}
                },
            )
        except subprocess.TimeoutExpired:
            raise TimeoutError from None
        return TestResult.model_validate_json(result.stdout)

    return AgentServices(analyst, engineer, forecast, verify)


def check(root, scenario, horizon, digest, points):
    stations, links, history, snapshot, actual = observations(root, scenario)
    expected = forecast_last_value(history, stations, horizon)
    if actual != digest or points != expected:
        return TestResult(
            passed=False,
            independent=True,
            review_status="rejected",
            summary="Dataset or forecast mismatch",
        )
    simulation = simulate_step(
        stations,
        links,
        {p["station_id"]: p["predicted_demand_mbps"] for p in points},
        available={r["station_id"]: r["available"] for r in snapshot},
        step_minutes=horizon,
    )
    checks = _checks(stations, links, simulation)
    checks["unmet"] = all(
        abs(
            row["unmet_demand_mbps"]
            - max(
                0,
                row["demand_mbps"] - (row["capacity_mbps"] if row["available"] else 0),
            )
        )
        < 1e-5
        for state in ("before", "after")
        for row in simulation[state]
    )
    latest = {r["station_id"]: r["demand_mbps"] for r in history if r["available"]}
    target = datetime.fromisoformat(history[-1]["timestamp"]) + timedelta(
        minutes=horizon
    )
    checks["forecast"] = len(points) == len(stations) and all(
        p["predicted_demand_mbps"] == latest[p["station_id"]]
        and datetime.fromisoformat(p["forecast_at"]) == target
        for p in points
    )
    simulation["comparison"] = {}
    for state, label in (("before", "baseline"), ("after", "optimized")):
        rows = simulation[state]
        minutes = horizon * sum(r["unmet_demand_mbps"] > 0 for r in rows)
        checks[state + "_overload"] = (
            minutes == simulation[state + "_overloaded_station_minutes"]
        )
        simulation["comparison"][label] = {
            "overloaded_station_minutes": minutes,
            "unmet_demand_megabits": round(
                sum(r["unmet_demand_mbps"] for r in rows) * horizon * 60, 6
            ),
        }
    metrics = evaluate_last_value(history, stations, [horizon])[0]
    passed = all(checks.values())
    return TestResult(
        passed=passed,
        independent=True,
        checks=checks,
        required_checks=list(checks),
        review_status="approved" if passed else "rejected",
        simulation=simulation,
        evidence={"dataset_sha256": digest, "observation_at": history[-1]["timestamp"]},
        metrics={**metrics, "model_version": "last-value-v1"},
        summary="CSV · проверка прогноза и баланса спроса",
        issues=simulation["warnings"],
    )


if __name__ == "__main__":
    sys.stdout.buffer.write(
        check(*json.load(sys.stdin.buffer)).model_dump_json().encode()
    )
