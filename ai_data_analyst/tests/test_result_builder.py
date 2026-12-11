"""Тесты формирования структурированного результата аналитика."""

import pytest

from ai_data_analyst.analyst import analyze_network
from ai_data_analyst.result_builder import build_analysis_result


@pytest.fixture
def analysis():
    """Возвращает результаты анализа тестового датасета."""
    return analyze_network()


def test_result_contains_all_required_fields(analysis):
    """Проверяет наличие всех полей AnalysisResult."""
    result = build_analysis_result(analysis)

    expected_fields = {
        "summary",
        "relevant_files",
        "findings",
        "plan",
        "acceptance_criteria",
        "risks",
    }

    assert set(result.keys()) == expected_fields


def test_result_contains_network_statistics(analysis):
    """Проверяет наличие основных показателей в отчёте."""
    result = build_analysis_result(analysis)

    assert str(analysis["total_stations"]) in result["summary"]
    assert str(analysis["total_records"]) in result["summary"]
    assert any("перегрузок" in item for item in result["findings"])


def test_result_contains_anomalies(analysis):
    """Проверяет передачу информации об аномалиях."""
    result = build_analysis_result(analysis)

    assert any("скачков нагрузки" in item for item in result["findings"])


def test_result_contains_relevant_files(analysis):
    """Проверяет список исходных файлов и графиков."""
    result = build_analysis_result(analysis)

    assert "data/stations.csv" in result["relevant_files"]
    assert "data/traffic.csv" in result["relevant_files"]


def test_result_contains_task_description(analysis):
    """Проверяет передачу описания исходной задачи."""
    description = "Найти станции с повышенной нагрузкой"

    result = build_analysis_result(
        analysis,
        task_description=description,
    )

    assert description in result["summary"]


def test_result_rejects_incomplete_analysis():
    """Проверяет обработку неполных результатов анализа."""
    with pytest.raises(ValueError):
        build_analysis_result({})
