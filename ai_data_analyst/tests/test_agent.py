"""Тесты адаптера AI Data Analyst."""

from backend.schemas import AnalysisResult, TaskCreate

from ai_data_analyst.agent import run_analyst


def test_run_analyst_returns_analysis_result():
    """Проверяет тип результата аналитического агента."""
    task = TaskCreate(
        prompt="Найти проблемные станции",
        scenario_id="network_analysis",
    )

    result = run_analyst(task, [])

    assert isinstance(result, AnalysisResult)


def test_run_analyst_uses_task_prompt():
    """Проверяет передачу описания задачи в результат."""
    task = TaskCreate(
        prompt="Проверить перегрузки сети",
        scenario_id="network_analysis",
    )

    result = run_analyst(task, [])

    assert "Проверить перегрузки сети" in result.summary


def test_run_analyst_returns_findings():
    """Проверяет наличие результатов анализа."""
    task = TaskCreate(
        prompt="Проанализировать нагрузку",
        scenario_id="network_analysis",
    )

    result = run_analyst(task, [])

    assert result.findings
    assert result.plan
    assert result.acceptance_criteria
    assert result.risks
