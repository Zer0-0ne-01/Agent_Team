from dataclasses import replace
from pathlib import Path

import pytest

from infrastructure.network_simulator import (
    Forecast,
    InputError,
    Link,
    NetworkSimulator,
    load_csv,
)

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def scenario():
    return load_csv(FIXTURES)


def test_required_three_station_case_is_repeatable(scenario):
    stations, links, traffic = scenario
    simulator = NetworkSimulator(stations, links)
    result = simulator.run(traffic, final_step_minutes=5)
    assert result == simulator.run(reversed(traffic), final_step_minutes=5)
    assert [item.mbps for item in result.transfers] == [10, 10]
    assert [row.demand_mbps for row in result.after] == [95, 75, 65]
    assert sum(row.demand_mbps for row in result.before) == 235
    assert sum(row.demand_mbps for row in result.after) == 235
    assert result.metrics.reduction_pct == 100
    assert result.metrics.baseline.unmet_demand_megabits == 4500
    assert result.metrics.optimized.unmet_demand_megabits == 0
    baseline = simulator.run(traffic, final_step_minutes=5, optimize=False)
    assert baseline.before == baseline.after == result.before
    assert baseline.transfers == ()


def test_normal_load_and_risk_threshold(scenario):
    stations, links, traffic = scenario
    rows = [replace(row, demand_mbps=85) for row in traffic]
    rows[0] = replace(rows[0], demand_mbps=85.01)
    result = NetworkSimulator(stations, links).run(rows, final_step_minutes=5)
    assert [row.risk for row in result.after] == [True, False, False]
    assert result.transfers == ()
    assert result.metrics.reduction_pct is None


def test_event_and_unequal_intervals(scenario):
    stations, links, traffic = scenario
    during_event = [replace(row, demand_mbps=130) for row in traffic]
    following = [
        replace(row, timestamp="2026-01-01T12:07:00Z", demand_mbps=60, event_flag=False)
        for row in traffic
    ]
    result = NetworkSimulator(stations, links).run(
        during_event + following, final_step_minutes=3,
    )
    assert result.overloaded_station_minutes == 21
    assert list(result.step_minutes.values()) == [7, 3]
    assert result.unmet_demand == 3 * 30 * 7 * 60
    assert result.transfers == ()
    assert all(row.event_flag for row in result.after[:3])


def test_outage_and_zero_capacity(scenario):
    stations, links, traffic = scenario
    stations[2] = replace(stations[2], capacity_mbps=0)
    traffic[1] = replace(traffic[1], available=False)
    result = NetworkSimulator(stations, links).run(traffic, final_step_minutes=5)
    assert not result.transfers
    assert len(result.warnings) == 3
    for row in result.after[1:]:
        assert row.served_mbps == 0
        assert row.unmet_mbps == row.demand_mbps
        assert row.load_pct is None


def test_transfer_limits_and_residual_overload(scenario):
    stations, links, traffic = scenario
    links[0] = replace(links[0], max_transfer_mbps=3)
    traffic[2] = replace(traffic[2], demand_mbps=98)
    result = NetworkSimulator(stations, links).run(traffic, final_step_minutes=5)
    assert [item.mbps for item in result.transfers] == [3, 2]
    assert result.after[0].demand_mbps == 110
    assert result.after[0].served_mbps == 100
    assert result.after[0].unmet_mbps == 10


@pytest.mark.parametrize("bad_demand", [-1, float("inf"), float("nan")])
def test_bad_input(scenario, bad_demand):
    stations, links, traffic = scenario
    traffic[0] = replace(traffic[0], demand_mbps=bad_demand)
    with pytest.raises(InputError, match="demand_mbps"):
        NetworkSimulator(stations, links).run(traffic, final_step_minutes=5)


def test_forecast_does_not_use_later_issue_or_target(scenario):
    stations, links, traffic = scenario
    simulator = NetworkSimulator(stations, links)
    valid = Forecast("BS-01", "2026-01-01T11:45:00Z", 15, 80, 80, False, "demo")
    later = replace(valid, forecast_at="2026-01-01T12:01:00Z", predicted_demand_mbps=120,
                    predicted_load_pct=120, risk=True)
    no_forecast = simulator.run(traffic, final_step_minutes=5)
    assert simulator.run(traffic, final_step_minutes=5, forecasts=[later]) == no_forecast
    assert not simulator.run(traffic, final_step_minutes=5, forecasts=[valid, later]).transfers


def test_receivers_share_finite_reserve_across_multiple_senders(scenario):
    stations, _, traffic = scenario
    links = [Link("BS-02", "BS-03", 15), Link("BS-01", "BS-03", 15)]
    traffic[1] = replace(traffic[1], demand_mbps=120)
    traffic[2] = replace(traffic[2], demand_mbps=95)
    result = NetworkSimulator(stations, links).run(traffic, final_step_minutes=5)
    assert [(move.source_id, move.target_id, move.mbps) for move in result.transfers] == [
        ("BS-01", "BS-03", 5),
    ]
    assert [row.demand_mbps for row in result.after] == [110, 120, 100]


def test_incomplete_or_duplicate_step_is_rejected(scenario):
    stations, links, traffic = scenario
    simulator = NetworkSimulator(stations, links)
    with pytest.raises(InputError, match="Incomplete step"):
        simulator.run(traffic[:-1], final_step_minutes=5)
    with pytest.raises(InputError, match="duplicate traffic"):
        simulator.run([*traffic, traffic[0]], final_step_minutes=5)
