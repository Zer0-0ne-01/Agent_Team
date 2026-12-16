from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("pydantic")

from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.context_search import search_context
from backend.database import TaskStore
from backend.main import _import_open_issues, create_app
from backend.orchestrator import AgentServices, TaskOrchestrator, classify_task
from backend.schemas import (
    AnalysisResult,
    DataResult,
    MLResult,
    TaskClassification,
    TaskCreate,
    TaskStatus,
    TestResult,
)
from backend.task_tracker import GitVerseTaskTracker


def _create_task(store: TaskStore, prompt: str = "Analyze overloaded stations") -> str:
    task = store.create(
        TaskCreate(prompt=prompt, scenario_id="peak"),
        classify_task(prompt),
    )
    assert task is not None
    return task.task_id


def test_task_store_persists_status_and_intermediate_results(tmp_path: Path) -> None:
    store = TaskStore(tmp_path / "tasks.sqlite3")
    store.initialize()
    task_id = _create_task(store)

    store.update_status(task_id, TaskStatus.ANALYZING)
    store.update_agent_status(task_id, "analyst", "completed")
    store.update_iteration(task_id, 1)
    store.save_result(task_id, "analysis", {"summary": "done"})

    task = store.get(task_id)
    assert task.status == TaskStatus.ANALYZING
    assert task.agent_statuses["analyst"] == "completed"
    assert task.iteration == 1
    assert store.get_result(task_id) == {"analysis": {"summary": "done"}}


def test_task_store_supports_in_memory_database() -> None:
    store = TaskStore(":memory:")
    store.initialize()
    task_id = _create_task(store)

    assert store.get(task_id).status == TaskStatus.CREATED


def test_task_classification_and_allowed_forecast_horizons() -> None:
    assert classify_task("Провести анализ статистики") == TaskClassification.ANALYSIS
    assert classify_task("Очистить данные и улучшить модель") == TaskClassification.COMPLEX
    with pytest.raises(ValidationError):
        TaskCreate(prompt="forecast", scenario_id="peak", horizon_min=20)


def test_context_search_ranks_partial_matches_and_skips_environment_files(
    tmp_path: Path,
) -> None:
    (tmp_path / "guide.md").write_text(
        "Overloaded station forecast operations", encoding="utf-8"
    )
    (tmp_path / "other.md").write_text("Forecast details", encoding="utf-8")
    (tmp_path / ".env").write_text("overloaded station forecast", encoding="utf-8")

    hits = search_context(tmp_path, "How to forecast overloaded station?")

    assert [hit["path"] for hit in hits] == ["guide.md", "other.md"]


def test_orchestrator_retries_at_most_twice_and_requires_verified_approval(
    tmp_path: Path,
) -> None:
    store = TaskStore(tmp_path / "tasks.sqlite3")
    store.initialize()
    task_id = _create_task(store)
    revisions: list[TestResult | None] = []
    checks = [
        TestResult(
            passed=False,
            independent=True,
            review_status="changes_requested",
            summary="Failed first run",
            required_checks=["unit"],
            checks={"unit": False},
        ),
        TestResult(
            passed=False,
            independent=True,
            review_status="changes_requested",
            summary="Failed second run",
            required_checks=["unit"],
            checks={"unit": False},
        ),
        TestResult(
            passed=True,
            independent=True,
            review_status="approved",
            summary="All required checks passed",
            required_checks=["unit", "quality_gate"],
            checks={"unit": True, "quality_gate": True},
            metrics={"mae": 0.1},
            simulation={"before": [], "after": []},
            evidence={"executed_tests": ["unit", "quality_gate"]},
        ),
    ]

    def ml_engineer(
        task: TaskCreate,
        analysis: AnalysisResult,
        data: DataResult,
        feedback: TestResult | None,
    ) -> MLResult:
        revisions.append(feedback)
        return MLResult(summary="model", diff="diff", source_code="candidate source")

    def verifier(
        task: TaskCreate,
        analysis: AnalysisResult,
        data: DataResult,
        model: MLResult,
    ) -> TestResult:
        return checks.pop(0)

    services = AgentServices(
        analyst=lambda task, context: AnalysisResult(summary="analysis"),
        data_engineer=lambda task, analysis, context: DataResult(summary="data"),
        ml_engineer=ml_engineer,
        verifier=verifier,
    )
    orchestrator = TaskOrchestrator(
        store, services, context_root=tmp_path, max_revisions=2
    )
    orchestrator.execute(task_id)

    task = store.get(task_id)
    result = store.get_result(task_id)
    assert task.status == TaskStatus.COMPLETED
    assert task.iteration == 2
    assert len(revisions) == 3
    assert revisions[0] is None
    assert revisions[1] is not None and revisions[2] is not None
    assert "source_code" not in result["ml"]
    assert result["tests"]["evidence"]["executed_tests"] == ["unit", "quality_gate"]


def test_passed_but_non_independent_test_cannot_complete_task(tmp_path: Path) -> None:
    store = TaskStore(tmp_path / "tasks.sqlite3")
    store.initialize()
    task_id = _create_task(store)
    services = AgentServices(
        analyst=lambda task, context: AnalysisResult(summary="analysis"),
        data_engineer=lambda task, analysis, context: DataResult(summary="data"),
        ml_engineer=lambda task, analysis, data, feedback: MLResult(summary="model"),
        verifier=lambda task, analysis, data, model: TestResult(
            passed=True,
            independent=False,
            review_status="approved",
            summary="Unverified",
            required_checks=["unit"],
            checks={"unit": True},
        ),
    )

    TaskOrchestrator(
        store, services, context_root=tmp_path, max_revisions=0
    ).execute(task_id)

    task = store.get(task_id)
    assert task.status == TaskStatus.FAILED
    assert "Quality Gate did not approve" in (task.error or "")


def test_api_creates_tasks_and_exposes_unconfigured_agents_as_failure(
    tmp_path: Path,
) -> None:
    app = create_app(database_path=tmp_path / "tasks.sqlite3", context_root=tmp_path, services=AgentServices())
    with TestClient(app) as client:
        assert client.get("/api/health").json()["status"] == "ok"
        assert {item["id"] for item in client.get("/api/scenarios").json()} == {
            "normal",
            "peak",
            "event",
            "station_failure",
        }
        response = client.post(
            "/api/tasks",
            json={"prompt": "Analyze network demand", "scenario_id": "peak"},
        )
        assert response.status_code == 202
        assert (
            client.post(
                "/api/tasks",
                json={"prompt": "Analyze network demand", "scenario_id": "unknown"},
            ).status_code
            == 422
        )
        task_id = response.json()["task_id"]
        task = client.get(f"/api/tasks/{task_id}").json()
        assert task["status"] == "failed"
        assert "not configured" in task["error"]
        assert client.get("/api/tasks/unknown").status_code == 404
        assert client.get("/api/scenarios/unknown/stations").status_code == 404
        assert client.get("/api/scenarios/peak/stations").status_code == 503


def test_station_endpoint_reads_data_and_tracker_import_is_deduplicated(
    tmp_path: Path,
) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "stations.csv").write_text(
        "station_id,x,y,capacity_mbps\ns1,0,0,100\n", encoding="utf-8"
    )
    store = TaskStore(tmp_path / "tasks.sqlite3")
    store.initialize()
    payload = TaskCreate(
        prompt="Analyze peak",
        scenario_id="normal",
        repository_url="https://gitverse.ru/example/network",
    )

    class FakeTracker:
        def fetch_open_issues(self, repository_url: str) -> list[dict]:
            return [
                {"number": 7, "title": "Analyze demand", "body": "Check traffic"},
                {"number": 7, "title": "Analyze demand", "body": "Check traffic"},
            ]

    app = create_app(database_path=tmp_path / "api.sqlite3", context_root=tmp_path)
    with TestClient(app) as client:
        response = client.get("/api/scenarios/normal/stations")
        assert response.json()["stations"][0]["station_id"] == "s1"

    imported = _import_open_issues(
        FakeTracker(), str(payload.repository_url), store
    )
    assert len(imported) == 1
    assert _import_open_issues(
        FakeTracker(), str(payload.repository_url), store
    ) == []


def test_tracker_rejects_non_gitverse_hosts() -> None:
    tracker = GitVerseTaskTracker("token")
    with pytest.raises(ValueError):
        tracker.fetch_open_issues("https://example.com/owner/repository")
