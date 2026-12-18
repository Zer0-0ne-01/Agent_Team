"""Separate deterministic validation of measured results. No external approval."""

import math
from datetime import datetime, timedelta

from backend.schemas import TaskStatus


def reference_errors(actual, prediction):
    import numpy as np

    delta = np.subtract(prediction, actual, dtype=float)
    n = delta.size
    return {
        "count": n,
        "mae": float(np.sum(abs(delta)) / n),
        "rmse": math.sqrt(float(np.sum(delta * delta)) / n),
    }


def check_transfers(network, forecast, simulation):
    # Reconstruct the scenario contract without invoking the solver or its verifier.
    ids = sorted(forecast)
    expected = {
        (i, ids[(j + d) % len(ids)]) for j, i in enumerate(ids) for d in (-1, 1)
    }
    links = network["links"]
    if (
        len(links) != len(expected)
        or {(l["source_id"], l["target_id"]) for l in links} != expected
        or any(l["max_transfer_mbps"] != 25 for l in links)
        or any(s["capacity_mbps"] != 100 for s in network["stations"])
    ):
        return False
    balance = {i: round(2 * v, 6) for i, v in forecast.items()}
    used = {}
    for phase, label in (("before", "baseline"), ("after", "optimized")):
        if phase == "after":
            for move in simulation["transfers"]:
                a, b, x = move["source_id"], move["target_id"], move["amount_mbps"]
                used[a, b] = used.get((a, b), 0) + x
                if (
                    (a, b) not in expected
                    or not 0 < x <= 25
                    or used[a, b] > 25.00001
                    or balance[a] - x < 99.99999
                    or balance[b] + x > 85.00001
                ):
                    return False
                balance[a] -= x
                balance[b] += x
        rows = simulation[phase]
        if sorted(r["station_id"] for r in rows) != ids:
            return False
        for row in rows:
            v = balance[row["station_id"]]
            if (
                row["capacity_mbps"] != 100
                or not math.isclose(row["load_pct"], v, abs_tol=0.000501)
                or not math.isclose(row["demand_mbps"], v, abs_tol=1e-5)
                or not math.isclose(
                    row["unmet_demand_mbps"], max(0, v - 100), abs_tol=1e-5
                )
            ):
                return False
        totals = simulation["comparison"][label]
        minutes = 15 * sum(v > 100.00001 for v in balance.values())
        deficit = sum(max(0, v - 100) for v in balance.values())
        if (
            minutes != totals["overloaded_station_minutes"]
            or minutes != simulation[phase + "_overloaded_station_minutes"]
            or not math.isclose(
                deficit * 900, totals["unmet_demand_megabits"], abs_tol=0.01
            )
        ):
            return False
    return simulation["demand_conserved"] is True and math.isclose(
        deficit, simulation["unmet_demand_mbps"], abs_tol=1e-5
    )


def inspect_result(data, task):
    from backend.lte_data import LTE_SHA256
    from backend.measured import FILES

    source, net, ml, tests = (data[k] for k in ("provenance", "network", "ml", "tests"))
    city = task.scenario_id == "city"
    stress = task.scenario_id == "lte_stress"
    anchor = source["observation_at"]
    minutes = task.horizon_min
    if task.scenario_id == "netdata":
        target = (
            datetime.strptime(anchor, "%H:%M") + timedelta(minutes=minutes)
        ).strftime("%H:%M")
    else:
        target = (
            datetime.fromisoformat(anchor) + timedelta(minutes=minutes)
        ).isoformat()
    ids = [s["station_id"] for s in net["stations"]]
    history = data["history"]
    field = "volume_mb" if city else "load_pct"

    def valid(v):
        return (
            type(v) in (int, float)
            and math.isfinite(v)
            and v >= 0
            and (city or v <= 100)
        )

    forecast = ml["forecast"]
    values = {p["station_id"]: p["predicted_" + field] for p in forecast}
    scores = ml["metrics"]
    ref = source["evaluation"]["reference_errors"]
    suffix = "mb" if city else "load_pct"
    return {
        "review_source": source["verified_source"]
        and source["dataset_sha256"]
        == (FILES[task.scenario_id][2] if task.scenario_id in FILES else LTE_SHA256)
        and bool(ids)
        and len(set(ids)) == len(ids)
        and len({(p["station_id"], p["timestamp"]) for p in history}) == len(history)
        and sorted(p["station_id"] for p in history if p["timestamp"] == anchor)
        == sorted(ids)
        and all(valid(p[field]) and p["timestamp"] <= anchor for p in history),
        "review_forecast": len(forecast) == len(ids)
        and set(values) == set(ids)
        and all(valid(v) for v in values.values())
        and all(
            p["forecast_at"] == target
            and p["horizon_min"] == minutes
            and p["model_version"] == source["method"]
            and p["predicted_demand_mbps"] is None
            and p["risk"] is (None if city else values[p["station_id"]] > 85)
            for p in forecast
        ),
        "review_metrics": scores == tests["metrics"]
        and scores["sample_count"] == ref["count"] > 0
        and all(
            math.isfinite(v) for v in scores.values() if isinstance(v, (int, float))
        )
        and all(
            math.isclose(scores[k + "_" + suffix], ref[k], abs_tol=1e-10)
            for k in ("mae", "rmse")
        ),
        "review_constraints": check_transfers(net, values, tests["simulation"])
        if stress
        else tests["simulation"] is None
        and not net["links"]
        and all(s["capacity_mbps"] is None for s in net["stations"]),
    }


def review(store, task_id, task, **agents):
    store.start_stage(task_id, TaskStatus.REVIEWING, reviewer="running", **agents)
    data = store.get_result(task_id)
    tests = data["tests"]
    checks = inspect_result(data, task)
    evidence = tests["evidence"]
    evidence["checks"].update(checks)
    evidence["required_checks"].extend(checks)
    evidence["independent"] = False
    tests["summary"] = (
        "Reviewer локально сверил исходный срез, прогноз, MAE, RMSE и ограничения сценария."
    )
    if not all(checks.values()):
        tests.update(
            review_status="rejected",
            summary="Reviewer обнаружил несоответствие в расчёте.",
        )
    store.save_result(task_id, "tests", tests)
    if not all(checks.values()):
        raise ValueError("Reviewer validation failed")
    store.update_agent_status(task_id, "reviewer", "completed")
