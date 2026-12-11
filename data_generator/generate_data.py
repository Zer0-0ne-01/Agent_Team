"""Генерация воспроизводимого набора телекоммуникационных данных."""

import csv
import math
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path


SEED = 42
STATION_COUNT = 10
DAYS = 30
INTERVAL_MINUTES = 5

START_DATE = datetime(2026, 1, 1, tzinfo=timezone.utc)

PROJECT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_DIR / "data"


def create_stations():
    """Создаёт описание десяти базовых станций."""

    stations = []

    for number in range(1, STATION_COUNT + 1):
        stations.append({
            "station_id": f"BS_{number:02d}",
            "x": round((number - 1) % 5 * 1.5, 2),
            "y": round((number - 1) // 5 * 2.0, 2),
            "capacity_mbps": random.choice([500, 600, 700, 800, 1000]),
        })

    return stations


def create_links(stations):
    """Создаёт направленные связи между станциями."""

    links = []

    for index in range(len(stations)):
        next_index = (index + 1) % len(stations)

        links.append({
            "source_id": stations[index]["station_id"],
            "target_id": stations[next_index]["station_id"],
            "max_transfer_mbps": random.choice([250, 300, 400, 500]),
        })

    # Дополнительные связи между некоторыми станциями.
    extra_pairs = [(0, 5), (1, 6), (2, 7), (3, 8), (4, 9)]

    for source_index, target_index in extra_pairs:
        links.append({
            "source_id": stations[source_index]["station_id"],
            "target_id": stations[target_index]["station_id"],
            "max_transfer_mbps": random.choice([300, 400, 500]),
        })

    return links


def daily_load(hour):
    """Возвращает коэффициент обычной суточной нагрузки."""

    morning_peak = 0.35 * math.exp(-((hour - 9) / 2.0) ** 2)
    evening_peak = 0.55 * math.exp(-((hour - 19) / 3.0) ** 2)

    night_load = 0.12
    return night_load + morning_peak + evening_peak


def generate_traffic(stations):
    """Создаёт временной ряд нагрузки для каждой станции."""

    rows = []
    total_steps = DAYS * 24 * 60 // INTERVAL_MINUTES

    for step in range(total_steps):
        timestamp = START_DATE + timedelta(
            minutes=step * INTERVAL_MINUTES
        )

        hour = timestamp.hour + timestamp.minute / 60
        day_of_week = timestamp.weekday()

        # В выходные дни нагрузка немного ниже.
        weekday_factor = 0.85 if day_of_week >= 5 else 1.0

        # Массовое мероприятие проводится на 15-й день.
        event_start = START_DATE + timedelta(days=14, hours=18)
        event_end = event_start + timedelta(hours=3)

        event_active = event_start <= timestamp < event_end

        for station_index, station in enumerate(stations):
            station_id = station["station_id"]
            capacity = station["capacity_mbps"]

            base_factor = 0.35 + station_index * 0.025

            load_factor = (
                base_factor
                + daily_load(hour) * weekday_factor
            )

            # Мероприятие увеличивает спрос в пяти соседних станциях.
            affected_stations = {2, 3, 4, 5, 6}

            if event_active and station_index in affected_stations:
                load_factor *= 1.65

            noise = random.uniform(0.94, 1.06)

            demand = capacity * load_factor * noise
            demand = max(0.0, demand)

            # Небольшой учебный пример недоступности станции.
            unavailable = (
                station_index == 7
                and timestamp == START_DATE + timedelta(days=20, hours=12)
            )

            if unavailable:
                demand = 0.0
                active_users = 0
            else:
                active_users = int(demand * random.uniform(1.5, 2.5))

            rows.append({
                "timestamp": timestamp.isoformat().replace("+00:00", "Z"),
                "station_id": station_id,
                "demand_mbps": round(demand, 2),
                "active_users": active_users,
                "event_flag": str(
                    event_active and station_index in affected_stations
                ).lower(),
                "available": str(not unavailable).lower(),
            })

    return rows


def save_csv(filename, rows, columns):
    """Сохраняет записи в CSV с кодировкой UTF-8."""

    path = DATA_DIR / filename

    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)

    print(f"Создан файл: {path} ({len(rows)} строк)")


def main():
    """Создаёт все три CSV-файла."""

    random.seed(SEED)
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    stations = create_stations()
    links = create_links(stations)
    traffic = generate_traffic(stations)

    save_csv(
        "stations.csv",
        stations,
        ["station_id", "x", "y", "capacity_mbps"],
    )

    save_csv(
        "links.csv",
        links,
        ["source_id", "target_id", "max_transfer_mbps"],
    )

    save_csv(
        "traffic.csv",
        traffic,
        [
            "timestamp",
            "station_id",
            "demand_mbps",
            "active_users",
            "event_flag",
            "available",
        ],
    )

    print("\nГенерация завершена!")
    print(f"Станций: {len(stations)}")
    print(f"Связей: {len(links)}")
    print(f"Записей трафика: {len(traffic)}")


if __name__ == "__main__":
    main()
