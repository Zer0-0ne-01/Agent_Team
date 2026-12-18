import math
from pathlib import Path

import httpx
import pytest

from backend.hybrid import run, topology, verify
from backend.lte_data import LTE_FILE, load_lte, select_lte
from backend.router import advise
from backend.schemas import TaskCreate
from backend.simulator import simulate_step


def test_replay_rejects_tampering():
    graph = topology("abcd")
    forecast = [
        {"station_id": i, "predicted_load_pct": v}
        for i, v in zip("abcd", [60, 10, 10, 10], strict=True)
    ]
    for field in ("route", "capacity", "balance", "comparison"):
        result = run(graph, forecast)
        if field == "route":
            result["transfers"][0]["target_id"] = "c"
        if field == "capacity":
            result["after"][1]["capacity_mbps"] = 110
        if field == "balance":
            result["after"][0]["demand_mbps"] = 90
        if field == "comparison":
            result["comparison"]["baseline"]["overloaded_station_minutes"] = 0
        with pytest.raises(ValueError):
            verify(graph, {"a": 120, "b": 20, "c": 20, "d": 20}, result)


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("Фиктивные данные 85%", "unsupported stress claim"),
        ("Проверьте 假设 интервалы", "unexpected language"),
    ],
)
def test_reject_fictitious_measurement_claim(monkeypatch, text, reason):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-placeholder")
    monkeypatch.setenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    monkeypatch.setenv("OPENROUTER_MODEL", "openrouter/free")

    def reply(request):
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"content": '{"recommendation":"' + text + '"}'}}
                ]
            },
        )

    with pytest.raises(RuntimeError, match=reason):
        advise(
            "Data Analyst",
            TaskCreate(prompt="forecast", scenario_id="lte_stress"),
            "context",
            transport=httpx.MockTransport(reply),
        )


def test_real_profile_scenarios():
    if not (Path("real_data") / LTE_FILE).exists():
        pytest.skip("Download the original Zenodo CSV first")
    points, source = load_lte(Path("."))
    assert source["verified_source"]
    _, rows = select_lte(points, "lte_peak")
    base = {p["station_id"]: p["load_pct"] for p in rows}
    graph = topology(base)
    hot = max(base, key=base.get)
    targets = {e["target_id"] for e in graph["links"] if e["source_id"] == hot}
    for name, factor, changes, off in [
        ("normal", 0.5, {}, False),
        ("peak", 1, {}, False),
        ("one", 1, {hot: 110}, False),
        ("many", 2, {}, False),
        ("outage", 1, {}, True),
        ("event", 3, {}, False),
        ("neighbors", 1, {hot: 140}, False),
        ("full", 1, {hot: 120, **dict.fromkeys(targets, 100)}, False),
        ("cascade", 1, {hot: 160, **dict.fromkeys(targets, 83)}, False),
        ("recovery", 1, {}, False),
    ]:
        demand = {k: v * factor for k, v in base.items()} | changes
        res = simulate_step(
            graph["stations"],
            graph["links"],
            demand,
            available={hot: not off},
            step_minutes=15,
        )
        after = {r["station_id"]: r["demand_mbps"] for r in res["after"]}
        assert math.isclose(sum(after.values()), sum(demand.values()), abs_tol=0.0001)
        for move in res["transfers"]:
            target = move["target_id"]
            assert any(
                e["source_id"] == move["source_id"] and e["target_id"] == target
                for e in graph["links"]
            )
            assert not (target == hot and off)
            assert after[target] <= 85 and 0 < move["amount_mbps"] <= 25
        assert all(after[k] <= max(demand[k], 100) for k in base)
        unmet = sum(
            max(0, v - (0 if k == hot and off else 100)) for k, v in after.items()
        )
        assert abs(unmet - res["unmet_demand_mbps"]) < 0.0001
        if name in ("full", "recovery", "normal", "peak"):
            assert not res["transfers"]
        else:
            assert res["transfers"]
        print(
            name,
            res["before_overloaded_station_minutes"],
            res["after_overloaded_station_minutes"],
            len(res["transfers"]),
            round(unmet, 4),
        )
