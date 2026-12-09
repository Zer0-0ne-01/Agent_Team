import json
import os
from dataclasses import replace
from pathlib import Path

import pytest

from infrastructure.network_simulator import Forecast, NetworkSimulator, load_csv
from infrastructure.quality_gate import FeatureUse, QualityGate, TemporalAudit
from infrastructure.sandbox_runner import RunResult, SandboxRunner

FIXTURES = Path(__file__).parent / "fixtures"


def _exercise(run: RunResult):
    stations, links, traffic = load_csv(FIXTURES)
    forecasts = [Forecast(**row) for row in json.loads(run.stdout)]
    network = NetworkSimulator(stations, links)
    result = network.run(traffic, final_step_minutes=5, forecasts=forecasts)
    issue = forecasts[0].forecast_at
    audit = TemporalAudit(
        "2026-01-01T09:00:00Z", "2026-01-01T09:15:00Z", "2026-01-01T10:00:00Z",
        "2026-01-01T11:00:00Z", "2026-01-01T10:30:00Z",
        (FeatureUse(issue, "2026-01-01T11:40:00Z", "2026-01-01T11:41:00Z"),),
    )

    def assert_holdout(rows):
        assert all(abs(row.predicted_demand_mbps - 115) <= 10 for row in rows)

    gate = QualityGate({"held_out_demand": assert_holdout})
    verdict = gate.evaluate(run, network, traffic, result, final_step_minutes=5, temporal_audit=audit)
    return verdict, json.loads(json.dumps(result.to_dict(), allow_nan=False))


def test_demo_transport_contract_and_revision():
    # Transport fixture only. This test does not execute agent code or Docker.
    forecast = (FIXTURES / "demo-forecast.json").read_text(encoding="utf-8")
    demo_run = RunResult(
        "ok", 0, forecast, "", 0.1, request_sha256="b" * 64,
        image_id="sha256:" + "a" * 64, scenario="predict",
    )
    incorrect = json.loads(forecast)
    incorrect[0].update(predicted_demand_mbps=150, predicted_load_pct=150)
    rejected, _ = _exercise(replace(demo_run, stdout=json.dumps(incorrect)))
    assert rejected.status == "changes_requested"
    approved, simulation = _exercise(demo_run)
    assert approved.status == "approved"
    assert simulation["metrics"]["overloaded_station_minutes_saved"] == 5


@pytest.mark.docker
def test_real_runner_gate_and_simulator_on_demo():
    image = os.environ.get("SANDBOX_IMAGE_ID")
    if not image:
        if os.environ.get("REQUIRE_SANDBOX_DOCKER") == "1":
            pytest.fail("SANDBOX_IMAGE_ID is required for Docker integration")
        pytest.skip("Set SANDBOX_IMAGE_ID to run on a local Linux Docker daemon")
    payload = json.loads((FIXTURES / "demo-forecast.json").read_text(encoding="utf-8"))
    # Synthetic predictor implements the documented contract while ML is unavailable.
    run = SandboxRunner(image).run("predict", "def predict(payload): return payload", payload)
    assert run.status == "ok", run.to_dict()
    verdict, simulation = _exercise(run)
    assert verdict.status == "approved", verdict.to_dict()
    assert simulation["metrics"]["optimized"]["overloaded_station_minutes"] == 0
