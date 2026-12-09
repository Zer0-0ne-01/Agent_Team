"""Independent, trusted evaluation of sandbox artifacts and network constraints."""

import hashlib
import json
import math
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from datetime import timedelta
from typing import Literal

from .network_simulator import (
    Forecast,
    InputError,
    NetworkSimulator,
    SimulationResult,
    Traffic,
    number,
    utc,
)
from .sandbox_runner import RunResult


@dataclass(frozen=True)
class FeatureUse:
    """Feature provenance supplied by the trusted data pipeline."""

    forecast_at: str
    observed_at: str
    available_at: str
    known_in_advance: bool = False
    is_target: bool = False


@dataclass(frozen=True)
class TemporalAudit:
    train_last_target_at: str
    validation_first_issue_at: str
    validation_last_target_at: str
    test_first_issue_at: str
    tuning_last_available_at: str
    features: tuple[FeatureUse, ...]


@dataclass(frozen=True)
class Issue:
    check: str
    description: str
    required_change: str


@dataclass(frozen=True)
class GateResult:
    status: Literal["approved", "changes_requested", "rejected"]
    passed_tests: tuple[str, ...]
    failed_tests: tuple[str, ...]
    issues: tuple[Issue, ...]
    metrics: dict
    evidence: dict

    def to_dict(self) -> dict:
        return asdict(self)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise InputError(message)


def _close(expected: float, actual: float, message: str) -> None:
    _require(math.isclose(expected, actual, rel_tol=1e-10, abs_tol=1e-9), message)


def _simulation(
    network: NetworkSimulator, traffic: Sequence[Traffic], result: SimulationResult,
    final_step_minutes: float,
) -> None:
    baseline = network.run(traffic, final_step_minutes=final_step_minutes, optimize=False)
    _require(result.before == baseline.before, "Baseline differs from observed inputs")
    _require(result.step_minutes == baseline.step_minutes, "Incorrect step durations")
    before = {(row.timestamp, row.station_id): row for row in baseline.before}
    after = {(row.timestamp, row.station_id): row for row in result.after}
    _require(
        after.keys() == before.keys() and len(result.after) == len(after),
        "After rows must contain every station and time exactly once",
    )
    limits = {(link.source_id, link.target_id): link.max_transfer_mbps for link in network.links}
    inbound: dict[tuple[str, str], list[float]] = defaultdict(list)
    outbound: dict[tuple[str, str], list[float]] = defaultdict(list)
    edge_load: dict[tuple[str, str, str], list[float]] = defaultdict(list)
    for move in result.transfers:
        source = (move.timestamp, move.source_id)
        target = (move.timestamp, move.target_id)
        edge = (move.source_id, move.target_id)
        number(move.mbps, "transfer Mbps")
        _require(move.mbps > 0, f"Zero transfer: {edge}")
        _require(edge in limits and source in before and target in before, f"Unknown transfer: {move}")
        _require(before[source].available and before[target].available, f"Offline endpoint: {move}")
        _require(before[source].overloaded, f"Source lacks overload: {move}")
        inbound[target].append(move.mbps)
        outbound[source].append(move.mbps)
        edge_load[move.timestamp, *edge].append(move.mbps)
    for (stamp, source_id, target_id), values in edge_load.items():
        limit = limits[source_id, target_id]
        excess = max(0.0, math.fsum(values) - limit)
        _close(0, excess, f"Link limit exceeded: {stamp} {source_id} -> {target_id}")
    original_totals: dict[str, list[float]] = defaultdict(list)
    final_totals: dict[str, list[float]] = defaultdict(list)
    unmet, overloaded = [], []
    for key, initial in before.items():
        row = after[key]
        received, sent = math.fsum(inbound[key]), math.fsum(outbound[key])
        _close(0, max(0.0, received - initial.reserve_mbps), f"Receiver reserve exceeded: {key}")
        _close(0, max(0.0, sent - initial.demand_mbps), f"Source demand exceeded: {key}")
        number(row.demand_mbps, "post-transfer demand")
        _close(initial.demand_mbps + received - sent, row.demand_mbps, f"Incorrect demand: {key}")
        _require(row.available == initial.available, f"Availability changed at {key}")
        _close(initial.capacity_mbps, row.capacity_mbps, f"Capacity changed at {key}")
        served = min(row.demand_mbps, initial.capacity_mbps)
        residual = row.demand_mbps - served
        _close(served, row.served_mbps, f"Incorrect served demand: {key}")
        _close(residual, row.unmet_mbps, f"Incorrect unmet demand: {key}")
        _close(max(0.0, row.capacity_mbps - row.demand_mbps), row.reserve_mbps, f"Incorrect reserve: {key}")
        _require(row.overloaded == (residual > 0), f"Incorrect overload marker: {key}")
        _require(row.risk == (row.demand_mbps > 0.85 * row.capacity_mbps), f"Incorrect risk: {key}")
        if row.capacity_mbps:
            _close(row.demand_mbps / row.capacity_mbps * 100, row.load_pct, f"Incorrect load: {key}")
        else:
            _require(row.load_pct is None, f"Expected null load at zero capacity: {key}")
        duration = result.step_minutes[row.timestamp]
        if residual > 0:
            overloaded.append((row.station_id, duration))
        unmet.append(residual * duration * 60)
        original_totals[row.timestamp].append(initial.demand_mbps)
        final_totals[row.timestamp].append(row.demand_mbps)
        _require(
            (row.active_users, row.event_flag) == (initial.active_users, initial.event_flag),
            f"Observed traffic metadata changed at {key}",
        )
    for stamp, demands in original_totals.items():
        _close(
            math.fsum(demands), math.fsum(final_totals[stamp]),
            f"Demand not conserved at {stamp}",
        )
    minutes = math.fsum(duration for _, duration in overloaded)
    traffic_unmet = math.fsum(unmet)
    transferred = math.fsum(move.mbps * result.step_minutes[move.timestamp] * 60
                            for move in result.transfers)
    metrics = result.metrics
    _require(metrics.baseline == baseline.metrics.baseline, "Incorrect baseline metrics")
    _require(metrics.optimized.overloaded_station_count == len({key for key, _ in overloaded}),
             "Incorrect overloaded station count")
    _close(minutes, result.overloaded_station_minutes, "Incorrect overload minutes")
    _close(minutes, metrics.optimized.overloaded_station_minutes, "Incorrect optimized overload minutes")
    _close(traffic_unmet, result.unmet_demand, "Incorrect unmet demand total")
    _close(traffic_unmet, metrics.optimized.unmet_demand_megabits, "Incorrect optimized unmet demand")
    _close(transferred, metrics.optimized.transferred_megabits, "Incorrect transferred volume")
    baseline_minutes = metrics.baseline.overloaded_station_minutes
    _close(baseline_minutes - minutes, metrics.overloaded_station_minutes_saved, "Incorrect minutes saved")
    _close(metrics.baseline.unmet_demand_megabits - traffic_unmet,
           metrics.unmet_demand_megabits_saved, "Incorrect saved unmet demand")
    if baseline_minutes:
        _close((baseline_minutes - minutes) / baseline_minutes * 100, metrics.reduction_pct,
               "Incorrect reduction percentage")
    else:
        _require(metrics.reduction_pct is None, "Reduction is undefined with zero baseline")


def _parse_forecasts(run: RunResult, network: NetworkSimulator) -> tuple[Forecast, ...]:
    _require(run.scenario == "predict", "Provide the recorded result of the predict scenario")
    rows = json.loads(run.stdout)
    _require(isinstance(rows, list) and bool(rows), "Expected a nonempty JSON forecast array")
    forecasts = tuple(Forecast(**row) for row in rows)
    seen = set()
    for row in forecasts:
        _require(row.station_id in network.stations, f"Unknown forecast station: {row.station_id}")
        row.validate(network.stations[row.station_id])
        key = (row.station_id, utc(row.forecast_at), row.horizon_min)
        _require(key not in seen, f"Duplicate forecast: {key}")
        seen.add(key)
    return forecasts


def _check_temporal(audit: TemporalAudit | None, forecasts: tuple[Forecast, ...]) -> None:
    _require(audit is not None, "Missing trusted split and feature provenance")
    test_start = utc(audit.test_first_issue_at)
    validation_start = utc(audit.validation_first_issue_at)
    _require(
        utc(audit.train_last_target_at) < validation_start
        <= utc(audit.validation_last_target_at) < test_start,
        "Train/validation/test windows overlap after including target horizons",
    )
    _require(utc(audit.tuning_last_available_at) < test_start, "Tuning used the holdout window")
    issues = {utc(row.forecast_at) for row in forecasts}
    _require(bool(issues) and min(issues) >= test_start, "Forecast issued before the holdout window")
    covered = set()
    for feature in audit.features:
        issue_at = utc(feature.forecast_at)
        available_at = utc(feature.available_at)
        observed_at = utc(feature.observed_at)
        _require(issue_at in issues, f"Unexpected feature provenance for {issue_at}")
        _require(not feature.is_target, f"Target used as feature at {issue_at}")
        _require(available_at <= issue_at, f"Feature unavailable at issue time {issue_at}")
        _require(
            observed_at <= issue_at or feature.known_in_advance,
            f"Future observation used at {issue_at}",
        )
        covered.add(issue_at)
    _require(covered == issues, "Missing feature provenance for one or more forecast issue times")


RequiredCheck = Callable[[tuple[Forecast, ...]], None]


class QualityGate:
    """Only trusted host code supplies checks, their data and sandbox results."""

    def __init__(self, checks: Mapping[str, RequiredCheck]) -> None:
        self.checks = dict(checks)
        if any(not name.strip() or not callable(check) for name, check in self.checks.items()):
            raise ValueError("Independent checks require a nonempty name and a callable")

    def evaluate(
        self,
        run: RunResult,
        network: NetworkSimulator,
        traffic: Sequence[Traffic],
        simulation: SimulationResult,
        *,
        final_step_minutes: float,
        temporal_audit: TemporalAudit | None,
    ) -> GateResult:
        passed: list[str] = []
        issues: list[Issue] = []
        evidence = {
            "runner_status": run.status,
            "exit_code": run.exit_code,
            "duration_seconds": run.duration_seconds,
            "image_id": run.image_id,
            "request_sha256": run.request_sha256,
            "stdout_sha256": hashlib.sha256(run.stdout.encode("utf-8")).hexdigest(),
            "executed_tests": [],
        }

        def check(name: str, action: Callable[[], object], fix: str) -> bool:
            evidence["executed_tests"].append(name)
            try:
                action()
            except Exception as exc:
                issues.append(Issue(name, f"{type(exc).__name__}: {exc}", fix))
                return False
            passed.append(name)
            return True

        runner_ok = check(
            "sandbox_execution",
            lambda: _require(
                run.status == "ok" and run.exit_code == 0 and bool(run.request_sha256)
                and bool(run.image_id),
                run.error or "Missing successful sandbox execution evidence",
            ),
            "Use the reviewed local sandbox image and resolve the Runner error.",
        )
        inputs_ok = check(
            "input_data",
            lambda: network.run(traffic, final_step_minutes=final_step_minutes, optimize=False),
            "Supply one valid, nonnegative traffic row per station and step.",
        )
        if inputs_ok:
            check(
                "simulation_invariants",
                lambda: _simulation(network, traffic, simulation, final_step_minutes),
                "Recompute transfers against directed links, effective capacity and step durations.",
            )
        if runner_ok:
            forecasts: tuple[Forecast, ...] = ()

            def schema() -> None:
                nonlocal forecasts
                forecasts = _parse_forecasts(run, network)

            if check("forecast_schema", schema, "Return the documented JSON forecast array."):
                def replay() -> None:
                    targets = {utc(row.timestamp) for row in traffic}
                    _require(any(utc(row.forecast_at) + timedelta(minutes=row.horizon_min) in targets
                                 for row in forecasts), "Forecasts do not target the simulated interval")
                    expected = network.run(
                        traffic, final_step_minutes=final_step_minutes, forecasts=forecasts,
                    )
                    _require(expected == simulation, "Simulation differs from replay using Runner forecasts")

                if inputs_ok:
                    check("forecast_replay", replay, "Replay the actual traffic using the Runner forecasts.")
                check(
                    "temporal_provenance", lambda: _check_temporal(temporal_audit, forecasts),
                    "Provide disjoint time windows and observed/available times from the trusted pipeline.",
                )
                if not self.checks:
                    issues.append(Issue(
                        "independent_checks", "No mandatory holdout tests were configured",
                        "Register trusted holdout assertions before evaluating the candidate.",
                    ))
                for name, action in self.checks.items():
                    check(f"holdout/{name}", lambda: action(forecasts),
                          "Correct the candidate so it satisfies the trusted holdout assertion.")
        status = "rejected" if not runner_ok or not inputs_ok else "changes_requested" if issues else "approved"
        return GateResult(
            status, tuple(passed), tuple(issue.check for issue in issues), tuple(issues),
            asdict(simulation.metrics) if "simulation_invariants" in passed else {}, evidence,
        )
