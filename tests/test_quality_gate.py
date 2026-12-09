import json
from dataclasses import asdict, replace
from pathlib import Path

import pytest

from infrastructure.network_simulator import Forecast, NetworkSimulator, load_csv
from infrastructure.quality_gate import FeatureUse, QualityGate, TemporalAudit
from infrastructure.sandbox_runner import RunResult


@pytest.fixture
def demo():
    stations, links, traffic = load_csv(Path(__file__).parent / "fixtures")
    network = NetworkSimulator(stations, links)
    forecast = Forecast("BS-01", "2026-01-01T11:45:00Z", 15, 115, 115, True, "demo")
    run = RunResult(
        "ok", 0, json.dumps([asdict(forecast)]), "", 0.1,
        request_sha256="b" * 64, image_id="sha256:" + "a" * 64, scenario="predict",
    )
    audit = TemporalAudit(
        "2026-01-01T09:00:00Z", "2026-01-01T09:15:00Z", "2026-01-01T10:00:00Z",
        "2026-01-01T11:00:00Z", "2026-01-01T10:30:00Z",
        (FeatureUse(forecast.forecast_at, "2026-01-01T11:40:00Z", "2026-01-01T11:41:00Z"),),
    )
    result = network.run(traffic, final_step_minutes=5, forecasts=[forecast])
    return run, network, traffic, result, audit


def evaluate(demo, checks):
    run, network, traffic, result, audit = demo
    return QualityGate(checks).evaluate(
        run, network, traffic, result, final_step_minutes=5, temporal_audit=audit,
    )


def test_trusted_checks_execute_and_are_reported(demo):
    checked = []

    def holdout(forecasts):
        checked.extend(forecasts)
        assert abs(forecasts[0].predicted_demand_mbps - 115) <= 5

    result = evaluate(demo, {"demand_tolerance": holdout})
    assert result.status == "approved"
    assert len(checked) == 1
    assert "holdout/demand_tolerance" in result.passed_tests
    assert result.evidence["executed_tests"] == list(result.passed_tests)


def test_failed_mandatory_test_blocks_approval(demo):
    def holdout(forecasts):
        assert forecasts[0].predicted_demand_mbps < 100, "holdout demand error"

    result = evaluate(demo, {"accuracy": holdout})
    assert result.status == "changes_requested"
    assert result.failed_tests == ("holdout/accuracy",)
    assert "holdout demand error" in result.issues[0].description


def test_missing_mandatory_tests_blocks_approval(demo):
    result = evaluate(demo, {})
    assert result.status == "changes_requested"
    assert "independent_checks" in result.failed_tests
    assert "independent_checks" not in result.evidence["executed_tests"]


def test_failed_runner_rejected(demo):
    run, *remaining = demo
    result = evaluate((replace(run, status="timeout", exit_code=None), *remaining), {})
    assert result.status == "rejected"
    assert "forecast_schema" not in result.evidence["executed_tests"]


def test_future_availability_detected(demo):
    *remaining, audit = demo
    feature = replace(audit.features[0], available_at="2026-01-01T11:46:00Z")
    result = evaluate((*remaining, replace(audit, features=(feature,))), {})
    assert "temporal_provenance" in result.failed_tests


def test_split_overlap_detected(demo):
    *remaining, audit = demo
    audit = replace(audit, train_last_target_at=audit.validation_first_issue_at)
    assert "temporal_provenance" in evaluate((*remaining, audit), {}).failed_tests


def test_corrupt_link_transfer_detected(demo):
    run, network, traffic, simulation, audit = demo
    move = replace(simulation.transfers[0], mbps=11)
    simulation = replace(simulation, transfers=(move, simulation.transfers[1]))
    result = evaluate((run, network, traffic, simulation, audit), {})
    assert "simulation_invariants" in result.failed_tests
    assert any("Link limit exceeded" in issue.description for issue in result.issues)


def test_invalid_forecast_json_detected(demo):
    run, *remaining = demo
    result = evaluate((replace(run, stdout='{"passed":true}'), *remaining), {})
    assert result.status == "changes_requested"
    assert "forecast_schema" in result.failed_tests
