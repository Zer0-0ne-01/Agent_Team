"""Тесты аналитического модуля Data Analyst."""

import csv

import pytest

from ai_data_analyst.analyst import analyze_network, create_report


def create_dataset(directory, stations, traffic):
    """Создаёт временные CSV-файлы для тестирования."""
    directory.mkdir(parents=True, exist_ok=True)

    with (directory / "stations.csv").open(
        "w", encoding="utf-8", newline=""
    ) as file:
        writer = csv.DictWriter(
            file,
            fieldnames=["station_id", "x", "y", "capacity_mbps"],
        )
        writer.writeheader()
        writer.writerows(stations)

    with (directory / "traffic.csv").open(
        "w", encoding="utf-8", newline=""
    ) as file:
        writer = csv.DictWriter(
            file,
            fieldnames=[
                "timestamp",
                "station_id",
                "demand_mbps",
                "active_users",
                "event_flag",
                "available",
            ],
        )
        writer.writeheader()
        writer.writerows(traffic)


@pytest.fixture
def sample_dataset(tmp_path):
    """Создаёт небольшой тестовый набор данных."""
    create_dataset(
        tmp_path,
        stations=[
            {
                "station_id": "BS_01",
                "x": 0,
                "y": 0,
                "capacity_mbps": 100,
            }
        ],
        traffic=[
            {
                "timestamp": "2026-01-01T00:00:00Z",
                "station_id": "BS_01",
                "demand_mbps": 80,
                "active_users": 100,
                "event_flag": "false",
                "available": "true",
            },
            {
                "timestamp": "2026-01-01T00:05:00Z",
                "station_id": "BS_01",
                "demand_mbps": 120,
                "active_users": 150,
                "event_flag": "true",
                "available": "false",
            },
        ],
    )

    return tmp_path


def test_analyze_network_calculates_statistics(sample_dataset):
    """Проверяет правильность расчёта основных показателей."""
    result = analyze_network(sample_dataset)

    assert result["total_stations"] == 1
    assert result["total_records"] == 2
    assert result["total_time_steps"] == 2
    assert result["total_overloads"] == 1
    assert result["total_unavailable_records"] == 1
    assert result["total_event_records"] == 1

    station = result["stations"][0]

    assert station["station_id"] == "BS_01"
    assert station["average_demand_mbps"] == 100
    assert station["max_demand_mbps"] == 120
    assert station["overload_count"] == 1


def test_analyze_network_detects_duplicate_records(tmp_path):
    """Проверяет обнаружение повторяющихся записей."""
    create_dataset(
        tmp_path,
        stations=[
            {
                "station_id": "BS_01",
                "x": 0,
                "y": 0,
                "capacity_mbps": 100,
            }
        ],
        traffic=[
            {
                "timestamp": "2026-01-01T00:00:00Z",
                "station_id": "BS_01",
                "demand_mbps": 80,
                "active_users": 100,
                "event_flag": "false",
                "available": "true",
            },
            {
                "timestamp": "2026-01-01T00:00:00Z",
                "station_id": "BS_01",
                "demand_mbps": 90,
                "active_users": 110,
                "event_flag": "false",
                "available": "true",
            },
        ],
    )

    with pytest.raises(ValueError, match="Повторяющаяся запись"):
        analyze_network(tmp_path)


def test_analyze_network_rejects_unknown_station(tmp_path):
    """Проверяет обнаружение неизвестной базовой станции."""
    create_dataset(
        tmp_path,
        stations=[
            {
                "station_id": "BS_01",
                "x": 0,
                "y": 0,
                "capacity_mbps": 100,
            }
        ],
        traffic=[
            {
                "timestamp": "2026-01-01T00:00:00Z",
                "station_id": "BS_99",
                "demand_mbps": 80,
                "active_users": 100,
                "event_flag": "false",
                "available": "true",
            }
        ],
    )

    with pytest.raises(ValueError, match="Неизвестная станция"):
        analyze_network(tmp_path)


def test_create_report_contains_analysis(sample_dataset):
    """Проверяет формирование текстового отчёта."""
    report = create_report(sample_dataset)

    assert "АНАЛИЗ ТЕЛЕКОММУНИКАЦИОННОЙ СЕТИ" in report
    assert "BS_01" in report
    assert "Потенциальные перегрузки: 1" in report


def test_analyze_network_calculates_utilization(sample_dataset):
    """Проверяет расчёт средней и максимальной утилизации."""
    result = analyze_network(sample_dataset)
    station = result["stations"][0]

    assert station["average_utilization_percent"] == 100
    assert station["max_utilization_percent"] == 120


def test_analyze_network_finds_peak_timestamp(sample_dataset):
    """Проверяет определение времени максимальной нагрузки."""
    result = analyze_network(sample_dataset)
    station = result["stations"][0]

    assert station["peak_timestamp"] == "2026-01-01T00:05:00+00:00"


def test_analyze_network_detects_load_anomaly(tmp_path):
    """Проверяет обнаружение резкого скачка нагрузки."""
    create_dataset(
        tmp_path,
        stations=[
            {
                "station_id": "BS_01",
                "x": 0,
                "y": 0,
                "capacity_mbps": 500,
            }
        ],
        traffic=[
            {
                "timestamp": "2026-01-01T00:00:00Z",
                "station_id": "BS_01",
                "demand_mbps": 100,
                "active_users": 100,
                "event_flag": "false",
                "available": "true",
            },
            {
                "timestamp": "2026-01-01T00:05:00Z",
                "station_id": "BS_01",
                "demand_mbps": 250,
                "active_users": 200,
                "event_flag": "false",
                "available": "true",
            },
        ],
    )

    result = analyze_network(tmp_path)

    assert result["total_anomalies"] == 1

    anomaly = result["anomalies"][0]

    assert anomaly["station_id"] == "BS_01"
    assert anomaly["absolute_change_mbps"] == 150
    assert anomaly["percentage_change"] == 150


def test_analyze_network_compares_event_and_normal_traffic(sample_dataset):
    """Проверяет сравнение нагрузки во время событий и без них."""
    result = analyze_network(sample_dataset)

    assert result["average_event_demand_mbps"] == 120
    assert result["average_normal_demand_mbps"] == 80
    assert result["total_event_records"] == 1
    assert result["total_normal_records"] == 1


def test_analyze_network_ranks_stations_by_overloads(sample_dataset):
    """Проверяет рейтинг станций по числу перегрузок."""
    result = analyze_network(sample_dataset)

    ranking = result["overload_ranking"]

    assert ranking[0]["station_id"] == "BS_01"
    assert ranking[0]["overload_count"] == 1
