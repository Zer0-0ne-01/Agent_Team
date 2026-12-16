import csv
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app


@pytest.fixture
def network(tmp_path: Path) -> Path:
    data = tmp_path / "data"
    data.mkdir()
    (data / "stations.csv").write_text(
        "station_id,x,y,capacity_mbps\nA,0,0,100\nB,1,1,100\n", encoding="utf-8"
    )
    (data / "links.csv").write_text(
        "source_id,target_id,max_transfer_mbps\nA,B,40\n", encoding="utf-8"
    )
    with (data / "traffic.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            ["timestamp", "station_id", "demand_mbps", "available", "event_flag"]
        )
        for step in range(140):
            stamp = (
                datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=step * 5)
            ).isoformat()
            for station in ("A", "B"):
                demand = (
                    (150 if step == 100 else 135 if step == 110 else 60)
                    if station == "A"
                    else 25
                )
                writer.writerow(
                    [
                        stamp,
                        station,
                        demand,
                        not (step == 120 and station == "A"),
                        step == 110,
                    ]
                )
    return tmp_path


def run(client: TestClient, scenario="normal", horizon=15):
    response = client.post(
        "/api/tasks",
        json={
            "prompt": "Check network",
            "scenario_id": scenario,
            "horizon_min": horizon,
        },
    )
    assert response.status_code == 202
    task_id = response.json()["task_id"]
    return client.get(f"/api/tasks/{task_id}").json(), client.get(
        f"/api/tasks/{task_id}/result"
    ).json()


def test_default_api_computes_and_persists_csv_results(network):
    db = network / "tasks.sqlite3"
    with TestClient(create_app(database_path=db, context_root=network)) as client:
        task, result = run(client)
        assert task["status"] == "completed"
        assert task["execution_kind"] == "csv"
        assert task["input"]["horizon_min"] == 15
        assert task["agent_statuses"]["reviewer"] == "skipped"
        assert result["forecast"][0]["predicted_demand_mbps"] == 60
        assert result["forecast"][0]["forecast_at"] == "2026-01-01T11:50:00Z"
        assert result["history"]
        assert result["provenance"]["synthetic_data"] is True
        assert result["provenance"]["row_count"] == 280
        assert result["metrics"]["mae_mbps"] >= 0
        assert result["review"]["evidence"]["independent"] is False
        assert result["diff"] is None
        assert (
            client.get("/api/scenarios/normal/stations").json()["links"][0]["source_id"]
            == "A"
        )
    with TestClient(create_app(database_path=db, context_root=network)) as client:
        assert client.get(f"/api/tasks/{task['task_id']}/result").json() == result


def test_csv_change_changes_forecast_without_restarting_server(network):
    with TestClient(
        create_app(database_path=network / "tasks.sqlite3", context_root=network)
    ) as client:
        _, before = run(client)
        path = network / "data" / "traffic.csv"
        path.write_text(
            path.read_text(encoding="utf-8").replace(",A,60,", ",A,70,"),
            encoding="utf-8",
        )
        _, after = run(client)
        assert before["forecast"][0]["predicted_demand_mbps"] == 60
        assert after["forecast"][0]["predicted_demand_mbps"] == 70
        assert (
            before["provenance"]["dataset_sha256"]
            != after["provenance"]["dataset_sha256"]
        )


def test_peak_and_failure_use_observed_slices_and_computed_transfers(network):
    with TestClient(
        create_app(database_path=network / "tasks.sqlite3", context_root=network)
    ) as client:
        task, result = run(client, "peak", 30)
        assert task["status"] == "completed_with_warnings"
        assert result["forecast"][0]["predicted_demand_mbps"] == 150
        assert result["simulation"]["transfers"][0]["amount_mbps"] == 40
        assert (
            result["simulation"]["comparison"]["baseline"]["unmet_demand_megabits"]
            == 90000
        )
        assert (
            result["simulation"]["comparison"]["optimized"]["unmet_demand_megabits"]
            == 18000
        )
        assert (
            max(p["timestamp"] for p in result["history"])
            <= result["provenance"]["observation_at"]
        )
        assert all(result["review"]["evidence"]["checks"].values())
        _, failure = run(client, "station_failure")
        assert failure["simulation"]["before"][0]["available"] is False
        assert failure["simulation"]["warnings"]
        _, event = run(client, "event")
        assert event["forecast"][0]["predicted_demand_mbps"] == 135


@pytest.mark.parametrize("corruption", ["negative", "duplicate", "gap", "missing"])
def test_invalid_csv_fails_without_result_substitution(network, corruption):
    path = network / "data" / "traffic.csv"
    text = path.read_text(encoding="utf-8")
    if corruption == "negative":
        path.write_text(text.replace(",A,60,", ",A,-1,", 1), encoding="utf-8")
    elif corruption == "duplicate":
        path.write_text(text + text.splitlines()[1] + "\n", encoding="utf-8")
    elif corruption == "gap":
        path.write_text(
            "\n".join(text.splitlines()[:3] + text.splitlines()[5:]) + "\n",
            encoding="utf-8",
        )
    else:
        path.unlink()
    with TestClient(
        create_app(database_path=network / "tasks.sqlite3", context_root=network)
    ) as client:
        task, result = run(client)
        assert task["status"] == "failed"
        assert "CSV" in task["error"]
        assert result["forecast"] == []
        assert result["simulation"] is None


def test_missing_event_is_reported_instead_of_fabricated(network):
    path = network / "data" / "traffic.csv"
    path.write_text(
        path.read_text(encoding="utf-8").replace(",True\n", ",False\n"),
        encoding="utf-8",
    )
    with TestClient(
        create_app(database_path=network / "tasks.sqlite3", context_root=network)
    ) as client:
        task, result = run(client, "event")
        assert "requested scenario has no observations" in task["error"]
        assert task["status"] == "failed"
        assert result["forecast"] == []


def test_persisted_result_keeps_its_original_topology(network):
    with TestClient(
        create_app(database_path=network / "tasks.sqlite3", context_root=network)
    ) as client:
        task, result = run(client)
        assert result["network"]["stations"][0]["capacity_mbps"] == 100
        (network / "data" / "stations.csv").write_text(
            "station_id,x,y,capacity_mbps\nC,0,0,50\n", encoding="utf-8"
        )
        restored = client.get(f"/api/tasks/{task['task_id']}/result").json()
        assert restored["network"] == result["network"]


def test_malformed_empty_links_header_is_rejected(network):
    (network / "data" / "links.csv").write_text("unexpected_column\n", encoding="utf-8")
    with TestClient(
        create_app(database_path=network / "tasks.sqlite3", context_root=network)
    ) as client:
        task, result = run(client)
        assert task["status"] == "failed"
        assert "links.csv" in task["error"]
        assert result["forecast"] == []


def test_warning_calculation_does_not_publish_an_intermediate_success(
    network, monkeypatch
):
    from backend.csv_pipeline import CsvTaskRunner
    from backend.database import TaskStore
    from backend.orchestrator import classify_task
    from backend.schemas import TaskCreate, TaskStatus

    store = TaskStore(network / "tasks.sqlite3")
    store.initialize()
    payload = TaskCreate(prompt="Check", scenario_id="peak")
    task = store.create(payload, classify_task(payload.prompt))
    store.save_result(task.task_id, "execution", {"kind": "csv"})
    observed = []
    original = store.update_status

    def poll_after_update(task_id, status):
        original(task_id, status)
        observed.append(store.get(task_id).status)

    monkeypatch.setattr(store, "update_status", poll_after_update)
    CsvTaskRunner(store, network).execute(task.task_id)
    assert store.get(task.task_id).status == TaskStatus.COMPLETED_WITH_WARNINGS
    assert TaskStatus.COMPLETED not in observed
