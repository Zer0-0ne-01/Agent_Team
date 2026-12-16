"""Проверка интеграции AI Data Analyst с HTTP API."""

from fastapi.testclient import TestClient

from backend.main import create_app
from backend.orchestrator import AgentServices
from backend.schemas import DataResult, MLResult, TestResult

from ai_data_analyst.agent import run_analyst


def test_analyst_works_through_http_api(tmp_path):
    """Проверяет выполнение настоящего аналитика через HTTP API."""

    # Подключаем настоящий AI Data Analyst.
    def analyst_service(task, context):
        return run_analyst(task, context)

    # Временно используем заглушку Data Engineer.
    def data_engineer(task, analysis, context):
        assert analysis.findings

        return DataResult(
            summary="Тестовая обработка данных завершена.",
            row_count=86400,
        )

    # Временно используем заглушку ML Engineer.
    def ml_engineer(task, analysis, data, feedback):
        return MLResult(
            summary="Тестовая работа ML Engineer завершена.",
        )

    # Временно используем заглушку Verifier.
    def verifier(task, analysis, data, model):
        return TestResult(
            passed=True,
            independent=True,
            review_status="approved",
            summary="Проверка успешно пройдена.",
            required_checks=["integration"],
            checks={"integration": True},
        )

    # Формируем набор подключённых агентов.
    services = AgentServices(
        analyst=analyst_service,
        data_engineer=data_engineer,
        ml_engineer=ml_engineer,
        verifier=verifier,
    )

    # Создаём настоящее FastAPI-приложение.
    app = create_app(
        database_path=tmp_path / "api.sqlite3",
        services=services,
        context_root=tmp_path,
    )

    # Отправляем HTTP-запросы.
    with TestClient(app) as client:

        # Проверяем доступность API.
        health_response = client.get("/api/health")

        assert health_response.status_code == 200
        assert health_response.json()["status"] == "ok"

        # Отправляем задачу аналитику.
        task_response = client.post(
            "/api/tasks",
            json={
                "prompt": "Найти станции с наибольшей нагрузкой",
                "scenario_id": "peak",
            },
        )

        assert task_response.status_code == 202

        task_id = task_response.json()["task_id"]

        # Получаем состояние задачи.
        status_response = client.get(f"/api/tasks/{task_id}")

        assert status_response.status_code == 200

        task_data = status_response.json()

        # Проверяем успешное выполнение.
        assert task_data["status"] == "completed"
        assert task_data["error"] is None

        # Получаем результат анализа через API.
        result_response = client.get(
            f"/api/tasks/{task_id}/result"
        )

        assert result_response.status_code == 200

        result_data = result_response.json()

        # Проверяем результат настоящего аналитика.
        analysis = result_data["analysis"]

        assert analysis is not None
        assert "AI Data Analyst" in analysis["summary"]
        assert analysis["findings"]
        assert analysis["plan"]
        assert analysis["acceptance_criteria"]
