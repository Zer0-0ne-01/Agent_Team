"""Тесты формирования структурированного результата аналитика."""

import pytest

from ai_data_analyst.analyst import analyze_network
from ai_data_analyst.result_builder import (
    build_analysis_result,
    detect_task_type,
)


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


@pytest.mark.parametrize(
    ("prompt", "expected_type"),
    [
        ("Найти станции с наибольшей нагрузкой", "load"),
        ("Обнаружить аномальные скачки трафика", "anomaly"),
        ("Проанализировать недоступность станций", "availability"),
        ("Сравнить нагрузку во время событий", "events"),
        ("Составить общую статистику сети", "general"),
        ("Провести исследование сети", "general"),
        ("Найти АНОМАЛИИ и СКАЧКИ", "anomaly"),
    ],
)
def test_detect_task_type(prompt, expected_type):
    """Проверяет определение типа аналитической задачи."""
    assert detect_task_type(prompt) == expected_type


def test_detect_task_type_without_description():
    """Проверяет выбор общего анализа без описания задачи."""
    assert detect_task_type(None) == "general"


def test_load_task_returns_load_findings(analysis):
    """Проверяет выводы для задачи анализа нагрузки."""
    result = build_analysis_result(
        analysis,
        task_description="Найти станции с наибольшей нагрузкой",
    )

    assert any("перегрузок" in item for item in result["findings"])
    assert (
        "Исследовать станции с наибольшим количеством перегрузок."
        in result["plan"]
    )


def test_anomaly_task_returns_anomaly_findings(analysis):
    """Проверяет выводы для задачи обнаружения аномалий."""
    result = build_analysis_result(
        analysis,
        task_description="Обнаружить аномальные скачки трафика",
    )

    assert any("скачков нагрузки" in item for item in result["findings"])
    assert any("Станция BS_" in item for item in result["findings"])
    assert "обнаружение аномалий" in result["summary"]


def test_availability_task_returns_availability_findings(analysis):
    """Проверяет выводы для задачи анализа доступности."""
    result = build_analysis_result(
        analysis,
        task_description="Проанализировать недоступность станций",
    )

    assert any("недоступностью" in item for item in result["findings"])
    assert any("Станция BS_" in item for item in result["findings"])
    assert "Проверить интервалы недоступности станций." in result["plan"]


def test_events_task_returns_event_findings(analysis):
    """Проверяет выводы для сравнения нагрузки во время событий."""
    result = build_analysis_result(
        analysis,
        task_description="Сравнить нагрузку во время событий и без них",
    )

    assert any("во время событий" in item for item in result["findings"])
    assert any("обычные интервалы" in item for item in result["findings"])
    assert any("Сравнить нагрузку" in item for item in result["plan"])


def test_general_task_returns_general_statistics(analysis):
    """Проверяет формирование общего отчёта."""
    result = build_analysis_result(
        analysis,
        task_description="Составить общую статистику сети",
    )

    assert any("проанализировано" in item.lower() for item in result["findings"])
    assert any("перегрузок" in item for item in result["findings"])
    assert any("скачков нагрузки" in item for item in result["findings"])


def test_different_tasks_return_different_findings(analysis):
    """Проверяет различия результатов для разных типов задач."""
    prompts = [
        "Найти станции с наибольшей нагрузкой",
        "Обнаружить аномальные скачки трафика",
        "Проанализировать недоступность станций",
        "Сравнить нагрузку во время событий и без них",
    ]

    results = [
        build_analysis_result(analysis, task_description=prompt)
        for prompt in prompts
    ]

    findings = [
        tuple(result["findings"])
        for result in results
    ]

    assert len(set(findings)) == len(prompts)
