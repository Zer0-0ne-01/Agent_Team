"""Адаптер AI Data Analyst для взаимодействия с оркестратором."""

from backend.schemas import AnalysisResult, TaskCreate

from .analyst import analyze_network
from .result_builder import build_analysis_result


def run_analyst(
    task: TaskCreate,
    context: list[dict[str, str]],
) -> AnalysisResult:
    """
    Выполняет анализ сети и возвращает результат для оркестратора.

    Args:
        task: Задача, полученная от оркестратора.
        context: Дополнительный контекст задачи.

    Returns:
        Валидированный объект AnalysisResult.
    """
    # Анализируем телекоммуникационные данные.
    analysis = analyze_network()

    # Формируем структурированный результат с описанием задачи.
    result_data = build_analysis_result(
        analysis,
        task_description=task.prompt,
    )

    # Преобразуем словарь в модель Pydantic.
    return AnalysisResult.model_validate(result_data)
