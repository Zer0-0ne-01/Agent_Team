"""Сквозные тесты интеграции AI Data Analyst с оркестратором."""

from backend.database import TaskStore
from backend.orchestrator import (
    AgentServices,
    TaskOrchestrator,
    classify_task,
)
from backend.schemas import (
    DataResult,
    MLResult,
    TaskCreate,
    TaskStatus,
    TestResult,
)

from ai_data_analyst.agent import run_analyst


def test_real_analyst_works_inside_orchestrator(tmp_path):
    """Проверяет работу настоящего аналитика в полном цикле оркестрации."""

    # Создаём временное хранилище задач.
    store = TaskStore(tmp_path / "tasks.sqlite3")
    store.initialize()

    # Создаём задачу для аналитика.
    prompt = "Провести анализ нагрузки станций"

    task_payload = TaskCreate(
        prompt=prompt,
        scenario_id="network_analysis",
    )

    task = store.create(
        task_payload,
        classify_task(prompt),
    )

    assert task is not None

    # Фиксируем последовательность вызовов агентов.
    calls = []

    # Используем настоящий AI Data Analyst.
    def analyst_service(task, context):
        calls.append("analyst")
        return run_analyst(task, context)

    # Временно заменяем Data Engineer тестовой заглушкой.
    def data_engineer(task, analysis, context):
        calls.append("data_engineer")

        assert analysis.summary
        assert analysis.findings

        return DataResult(
            summary="Тестовая обработка данных завершена.",
            row_count=86400,
        )

    # Временно заменяем ML Engineer тестовой заглушкой.
    def ml_engineer(task, analysis, data, feedback):
        calls.append("ml_engineer")

        assert analysis.summary
        assert data.summary

        return MLResult(
            summary="Тестовая работа ML Engineer завершена.",
        )

    # Создаём успешный результат независимой проверки.
    def verifier(task, analysis, data, model):
        calls.append("verifier")

        assert analysis.summary
        assert data.summary
        assert model.summary

        return TestResult(
            passed=True,
            independent=True,
            review_status="approved",
            summary="Сквозная проверка успешно пройдена.",
            required_checks=["integration"],
            checks={"integration": True},
        )

    # Подключаем сервисы к оркестратору.
    services = AgentServices(
        analyst=analyst_service,
        data_engineer=data_engineer,
        ml_engineer=ml_engineer,
        verifier=verifier,
    )

    orchestrator = TaskOrchestrator(
        store,
        services,
        context_root=tmp_path,
        max_revisions=2,
    )

    # Запускаем полный цикл выполнения задачи.
    orchestrator.execute(task.task_id)

    # Получаем итоговое состояние задачи.
    final_task = store.get(task.task_id)
    results = store.get_result(task.task_id)

    # Проверяем успешное завершение.
    assert final_task.status == TaskStatus.COMPLETED
    assert final_task.error is None

    # Проверяем последовательность работы агентов.
    assert calls == [
        "analyst",
        "data_engineer",
        "ml_engineer",
        "verifier",
    ]

    # Проверяем сохранение результата настоящего аналитика.
    assert "analysis" in results

    analysis_result = results["analysis"]

    assert prompt in analysis_result["summary"]
    assert analysis_result["findings"]
    assert analysis_result["plan"]
    assert analysis_result["acceptance_criteria"]

    # Проверяем сохранение результатов остальных этапов.
    assert results["data"]["row_count"] == 86400
    assert results["ml"]["summary"]

    # Проверяем статусы агентов.
    assert final_task.agent_statuses["analyst"] == "completed"
    assert final_task.agent_statuses["data_engineer"] == "completed"
    assert final_task.agent_statuses["ml_engineer"] == "completed"
    assert final_task.agent_statuses["runner"] == "completed"
    assert final_task.agent_statuses["reviewer"] == "completed"
