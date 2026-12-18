"""Counterfactual stress test. No physical capacity is inferred from RB usage."""

import math
from collections import defaultdict

from backend.simulator import simulate_step

NOTICE = (
    "Полусинтетическая симуляция. Измерен только профиль LTE. "
    "Модель задаёт 100 Мбит/с на сектор, 1 Мбит/с на процентный пункт прогноза, "
    "рост спроса ×2 и кольцо по ID с двумя соседями по 25 Мбит/с. "
    "Резерв 15%, шаг 15 мин. Это не маршруты оператора."
)


def topology(ids):
    ids = sorted(ids)
    if len(ids) < 3 or len(ids) != len(set(ids)):
        raise ValueError("Expected distinct sectors")
    return {
        "stations": [
            {"station_id": i, "capacity_mbps": 100, "x": None, "y": None} for i in ids
        ],
        "links": [
            {
                "source_id": i,
                "target_id": ids[(j + k) % len(ids)],
                "max_transfer_mbps": 25,
            }
            for j, i in enumerate(ids)
            for k in (-1, 1)
        ],
    }


def verify(network, demand, result):
    """Replay transfers independently of the solver, including cumulative limits."""
    caps = {s["station_id"]: s["capacity_mbps"] for s in network["stations"]}
    limits = {
        (r["source_id"], r["target_id"]): r["max_transfer_mbps"]
        for r in network["links"]
    }
    used = defaultdict(float)
    balance = dict(demand)
    eps = 0.00001
    for move in result["transfers"]:
        a, b, amount = move["source_id"], move["target_id"], move["amount_mbps"]
        used[a, b] += amount
        if not (0 < amount and used[a, b] <= limits.get((a, b), 0) + eps):
            raise ValueError("Forbidden transfer")
        balance[a] -= amount
        balance[b] += amount
        if balance[a] < caps[a] - eps or balance[b] > caps[b] * 0.85 + eps:
            raise ValueError("Invalid transfer capacity")
    for phase, expected in (("before", demand), ("after", balance)):
        rows = result[phase]
        if len(rows) != len(caps) or {r["station_id"] for r in rows} != set(caps):
            raise ValueError("Sector mismatch")
        for row in rows:
            i = row["station_id"]
            pairs = [
                (row["demand_mbps"], expected[i]),
                (row["capacity_mbps"], caps[i]),
                (row["unmet_demand_mbps"], max(0, expected[i] - caps[i])),
            ]
            if not all(math.isclose(a, b, abs_tol=eps) for a, b in pairs):
                raise ValueError("Balance mismatch")
        summary = result["comparison"]["baseline" if phase == "before" else "optimized"]
        unmet = sum(max(0, expected[i] - caps[i]) for i in caps)
        minutes = sum(15 for i in caps if expected[i] > caps[i] + eps)
        if minutes != summary["overloaded_station_minutes"] or not math.isclose(
            unmet * 900, summary["unmet_demand_megabits"], abs_tol=0.01
        ):
            raise ValueError("Invalid comparison")
    if not result["demand_conserved"] or not math.isclose(
        result["unmet_demand_mbps"], unmet, abs_tol=eps
    ):
        raise ValueError("Invalid total")


def run(network, forecast):
    demand = {r["station_id"]: round(2 * r["predicted_load_pct"], 6) for r in forecast}
    result = simulate_step(
        network["stations"], network["links"], demand, step_minutes=15
    )
    result["comparison"] = {
        label: {
            "overloaded_station_minutes": result[phase + "_overloaded_station_minutes"],
            "unmet_demand_megabits": sum(r["unmet_demand_mbps"] for r in result[phase])
            * 900,
        }
        for label, phase in (("baseline", "before"), ("optimized", "after"))
    }
    result["warnings"].insert(0, NOTICE)
    verify(network, demand, result)
    return result
