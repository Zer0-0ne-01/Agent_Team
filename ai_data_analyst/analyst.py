"""Аналитическое ядро для обработки данных о сетевом трафике."""

import csv
import math
from collections import defaultdict
from datetime import datetime
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data"

# Порог для обнаружения резкого скачка нагрузки.
# Скачок должен составлять не менее 50% и не менее 100 Мбит/с.
ANOMALY_PERCENT_THRESHOLD = 50
ANOMALY_ABSOLUTE_THRESHOLD = 100


def read_csv(filename: str, data_dir: Path = DATA_DIR) -> list[dict[str, str]]:
    """Читает CSV-файл из каталога с данными проекта."""
    file_path = data_dir / filename

    if not file_path.is_file():
        raise FileNotFoundError(
            f"Файл с данными не найден: {file_path}"
        )

    with file_path.open("r", encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file)

        if not reader.fieldnames:
            raise ValueError(
                f"В CSV-файле отсутствует заголовок: {filename}"
            )

        return list(reader)


def parse_boolean(value: str, field: str, row_number: int) -> bool:
    """Преобразует строковое значение CSV в логический тип."""
    normalized = value.strip().lower()

    if normalized in {"true", "1"}:
        return True

    if normalized in {"false", "0"}:
        return False

    raise ValueError(
        f"Некорректное значение {field} в строке {row_number}"
    )


def parse_timestamp(value: str, row_number: int) -> datetime:
    """Преобразует временную метку ISO 8601 в объект datetime."""
    try:
        timestamp = datetime.fromisoformat(
            value.strip().replace("Z", "+00:00")
        )
    except ValueError as error:
        raise ValueError(
            f"Некорректная временная метка в строке {row_number}: {value}"
        ) from error

    if timestamp.tzinfo is None:
        raise ValueError(
            f"Временная метка не содержит часовой пояс: {value}"
        )

    return timestamp


def analyze_network(data_dir: Path = DATA_DIR) -> dict:
    """Рассчитывает статистику, пики, утилизацию и аномалии сети."""
    stations = read_csv("stations.csv", data_dir)
    traffic = read_csv("traffic.csv", data_dir)

    if not stations or not traffic:
        raise ValueError("Файл со станциями или трафиком пуст")

    required_station_fields = {
        "station_id",
        "capacity_mbps",
    }
    required_traffic_fields = {
        "timestamp",
        "station_id",
        "demand_mbps",
        "active_users",
        "event_flag",
        "available",
    }

    if not required_station_fields.issubset(stations[0]):
        raise ValueError("Некорректная структура stations.csv")

    if not required_traffic_fields.issubset(traffic[0]):
        raise ValueError("Некорректная структура traffic.csv")

    capacities = {}

    for row_number, station in enumerate(stations, start=2):
        station_id = station["station_id"].strip()

        if not station_id:
            raise ValueError(
                f"Пустой идентификатор станции в строке {row_number}"
            )

        if station_id in capacities:
            raise ValueError(
                f"Повторяющийся идентификатор станции: {station_id}"
            )

        try:
            capacity = float(station["capacity_mbps"])
        except (ValueError, TypeError) as error:
            raise ValueError(
                f"Некорректная пропускная способность станции {station_id}"
            ) from error

        if not math.isfinite(capacity) or capacity <= 0:
            raise ValueError(
                f"Некорректная пропускная способность станции {station_id}"
            )

        capacities[station_id] = capacity

    statistics = defaultdict(
        lambda: {
            "records": 0,
            "total_demand": 0.0,
            "max_demand": 0.0,
            "total_users": 0,
            "overloads": 0,
            "unavailable": 0,
            "events": 0,
            "peak_timestamp": None,
            "max_utilization": 0.0,
        }
    )

    timestamps = set()
    seen_records = set()
    time_series = defaultdict(list)

    total_event_demand = 0.0
    total_normal_demand = 0.0
    event_records = 0
    normal_records = 0

    # Читаем и проверяем каждую запись трафика.
    for row_number, row in enumerate(traffic, start=2):
        station_id = row["station_id"].strip()

        if station_id not in capacities:
            raise ValueError(
                f"Неизвестная станция {station_id} в строке {row_number}"
            )

        timestamp = parse_timestamp(row["timestamp"], row_number)
        record_key = (timestamp, station_id)

        if record_key in seen_records:
            raise ValueError(
                f"Повторяющаяся запись для станции {station_id} "
                f"и времени {row['timestamp']}"
            )

        seen_records.add(record_key)
        timestamps.add(timestamp)

        try:
            demand = float(row["demand_mbps"])
            users = float(row["active_users"])
        except (ValueError, TypeError) as error:
            raise ValueError(
                f"Некорректные числовые данные в строке {row_number}"
            ) from error

        if not math.isfinite(demand) or not math.isfinite(users):
            raise ValueError(
                f"Неконечное числовое значение в строке {row_number}"
            )

        if demand < 0 or users < 0 or not users.is_integer():
            raise ValueError(
                f"Некорректные значения трафика в строке {row_number}"
            )

        available = parse_boolean(
            row["available"], "available", row_number
        )
        event = parse_boolean(
            row["event_flag"], "event_flag", row_number
        )

        station = statistics[station_id]
        capacity = capacities[station_id]

        station["records"] += 1
        station["total_demand"] += demand
        station["total_users"] += users

        if demand > station["max_demand"]:
            station["max_demand"] = demand
            station["peak_timestamp"] = timestamp.isoformat()

        utilization = demand / capacity * 100

        station["max_utilization"] = max(
            station["max_utilization"],
            utilization,
        )

        if demand > capacity:
            station["overloads"] += 1

        if not available:
            station["unavailable"] += 1

        if event:
            station["events"] += 1
            total_event_demand += demand
            event_records += 1
        else:
            total_normal_demand += demand
            normal_records += 1

        time_series[station_id].append((timestamp, demand))

    # Рассчитываем статистику каждой станции.
    station_reports = []

    for station_id, values in statistics.items():
        records = values["records"]

        if records == 0:
            continue

        capacity = capacities[station_id]
        average_demand = values["total_demand"] / records

        station_reports.append(
            {
                "station_id": station_id,
                "average_demand_mbps": round(average_demand, 2),
                "max_demand_mbps": round(values["max_demand"], 2),
                "average_users": round(
                    values["total_users"] / records, 2
                ),
                "capacity_mbps": capacity,
                "average_utilization_percent": round(
                    average_demand / capacity * 100, 2
                ),
                "max_utilization_percent": round(
                    values["max_utilization"], 2
                ),
                "overload_count": values["overloads"],
                "overload_percentage": round(
                    values["overloads"] / records * 100, 2
                ),
                "unavailable_count": values["unavailable"],
                "event_count": values["events"],
                "peak_timestamp": values["peak_timestamp"],
            }
        )

    # Сортируем станции по средней нагрузке.
    station_reports.sort(
        key=lambda item: item["average_demand_mbps"],
        reverse=True,
    )

    # Ищем резкие скачки нагрузки между соседними измерениями.
    anomalies = []

    for station_id, records in time_series.items():
        records.sort(key=lambda item: item[0])

        for index in range(1, len(records)):
            previous_timestamp, previous_demand = records[index - 1]
            current_timestamp, current_demand = records[index]

            # Сравниваем только соседние пятиминутные измерения.
            elapsed_seconds = (
                current_timestamp - previous_timestamp
            ).total_seconds()

            if elapsed_seconds != 300:
                continue

            absolute_change = current_demand - previous_demand

            if previous_demand == 0:
                percentage_change = (
                    float("inf") if current_demand > 0 else 0.0
                )
            else:
                percentage_change = (
                    absolute_change / previous_demand * 100
                )

            if (
                absolute_change >= ANOMALY_ABSOLUTE_THRESHOLD
                and percentage_change >= ANOMALY_PERCENT_THRESHOLD
            ):
                anomalies.append(
                    {
                        "station_id": station_id,
                        "timestamp": current_timestamp.isoformat(),
                        "previous_demand_mbps": round(
                            previous_demand, 2
                        ),
                        "current_demand_mbps": round(
                            current_demand, 2
                        ),
                        "absolute_change_mbps": round(
                            absolute_change, 2
                        ),
                        "percentage_change": (
                            round(percentage_change, 2)
                            if math.isfinite(percentage_change)
                            else None
                        ),
                    }
                )

    # Формируем рейтинг по количеству перегрузок.
    overload_ranking = sorted(
        station_reports,
        key=lambda item: item["overload_count"],
        reverse=True,
    )

    # Рассчитываем среднюю нагрузку во время событий и без них.
    average_event_demand = (
        total_event_demand / event_records
        if event_records
        else 0.0
    )

    average_normal_demand = (
        total_normal_demand / normal_records
        if normal_records
        else 0.0
    )

    total_overloads = sum(
        item["overload_count"] for item in station_reports
    )

    total_unavailable = sum(
        item["unavailable_count"] for item in station_reports
    )

    return {
        "total_stations": len(stations),
        "total_records": len(traffic),
        "total_time_steps": len(timestamps),
        "total_overloads": total_overloads,
        "total_unavailable_records": total_unavailable,
        "total_event_records": event_records,
        "total_normal_records": normal_records,
        "average_event_demand_mbps": round(
            average_event_demand, 2
        ),
        "average_normal_demand_mbps": round(
            average_normal_demand, 2
        ),
        "total_anomalies": len(anomalies),
        "anomalies": anomalies,
        "stations": station_reports,
        "overload_ranking": overload_ranking,
    }


def create_report(data_dir: Path = DATA_DIR) -> str:
    """Формирует текстовый аналитический отчёт по статистике сети."""
    result = analyze_network(data_dir)

    lines = [
        "АНАЛИЗ ТЕЛЕКОММУНИКАЦИОННОЙ СЕТИ",
        "=" * 50,
        f"Количество станций: {result['total_stations']}",
        f"Количество записей трафика: {result['total_records']}",
        f"Количество временных шагов: {result['total_time_steps']}",
        f"Потенциальные перегрузки: {result['total_overloads']}",
        f"Недоступные записи: {result['total_unavailable_records']}",
        f"Записи во время событий: {result['total_event_records']}",
        "",
        "СРАВНЕНИЕ НАГРУЗКИ",
        "-" * 50,
        f"Средняя нагрузка во время событий: "
        f"{result['average_event_demand_mbps']} Мбит/с",
        f"Средняя нагрузка без событий: "
        f"{result['average_normal_demand_mbps']} Мбит/с",
        "",
        f"Обнаружено резких скачков нагрузки: "
        f"{result['total_anomalies']}",
        "",
        "СТАТИСТИКА ПО СТАНЦИЯМ",
        "-" * 50,
    ]

    for station in result["stations"]:
        lines.append(
            f"{station['station_id']}: "
            f"средняя нагрузка = "
            f"{station['average_demand_mbps']} Мбит/с, "
            f"максимум = {station['max_demand_mbps']} Мбит/с, "
            f"средняя утилизация = "
            f"{station['average_utilization_percent']}%, "
            f"максимальная утилизация = "
            f"{station['max_utilization_percent']}%, "
            f"перегрузки = {station['overload_count']}, "
            f"пик = {station['peak_timestamp']}"
        )

    lines.extend(
        [
            "",
            "РЕЙТИНГ СТАНЦИЙ ПО ЧИСЛУ ПЕРЕГРУЗОК",
            "-" * 50,
        ]
    )

    for index, station in enumerate(
        result["overload_ranking"], start=1
    ):
        lines.append(
            f"{index}. {station['station_id']}: "
            f"{station['overload_count']} перегрузок"
        )

    lines.extend(
        [
            "",
            "ПРИМЕРЫ ОБНАРУЖЕННЫХ СКАЧКОВ",
            "-" * 50,
        ]
    )

    for anomaly in result["anomalies"][:10]:
        lines.append(
            f"{anomaly['station_id']} в {anomaly['timestamp']}: "
            f"{anomaly['previous_demand_mbps']} -> "
            f"{anomaly['current_demand_mbps']} Мбит/с "
            f"(рост на {anomaly['absolute_change_mbps']} Мбит/с)"
        )

    return "\n".join(lines)
