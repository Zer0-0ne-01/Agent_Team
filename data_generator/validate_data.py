import csv
import math
import sys
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path


DATA_DIR = Path(__file__).resolve().parent.parent / "data"

STATION_COLUMNS = {
    "station_id",
    "x",
    "y",
    "capacity_mbps",
}

LINK_COLUMNS = {
    "source_id",
    "target_id",
    "max_transfer_mbps",
}

TRAFFIC_COLUMNS = {
    "timestamp",
    "station_id",
    "demand_mbps",
    "active_users",
    "event_flag",
    "available",
}

EXPECTED_STATIONS = 10
EXPECTED_DAYS = 30
EXPECTED_STEP_MINUTES = 5


def read_csv_file(filename):
    """Читает CSV-файл в кодировке UTF-8 и возвращает заголовки и строки."""
    path = DATA_DIR / filename

    with path.open("r", encoding="utf-8", newline="") as file:
        reader = csv.DictReader(file)
        columns = set(reader.fieldnames or [])
        rows = list(reader)

    return columns, rows


def parse_number(value, field_name, row_number, errors):
    """Преобразует значение в число и проверяет его корректность."""
    try:
        number = float(value)
        if not math.isfinite(number):
            raise ValueError
        return number
    except (ValueError, TypeError):
        errors.append(
            f"{field_name}: некорректное число в строке {row_number}: {value!r}"
        )
        return None


def parse_boolean(value, field_name, row_number, errors):
    """Проверяет CSV-значение логического типа."""
    normalized = str(value).strip().lower()

    if normalized in ("true", "1"):
        return True

    if normalized in ("false", "0"):
        return False

    errors.append(
        f"{field_name}: некорректное булево значение "
        f"в строке {row_number}: {value!r}"
    )
    return None


def parse_timestamp(value, row_number, errors):
    """Преобразует ISO 8601 timestamp в объект datetime."""
    try:
        normalized = value.replace("Z", "+00:00")
        timestamp = datetime.fromisoformat(normalized)

        if timestamp.tzinfo is None:
            raise ValueError

        return timestamp
    except (ValueError, AttributeError):
        errors.append(
            f"Некорректная временная метка в строке {row_number}: {value!r}"
        )
        return None


def validate_data():
    """Проверяет структуру, значения и временную согласованность CSV."""
    errors = []

    print("Проверка датасета Agent_Team")
    print("=" * 50)

    try:
        station_columns, stations = read_csv_file("stations.csv")
        link_columns, links = read_csv_file("links.csv")
        traffic_columns, traffic = read_csv_file("traffic.csv")
    except (OSError, UnicodeError, csv.Error) as error:
        print(f"Не удалось прочитать CSV-файлы: {error}")
        return False

    # 1. Проверка столбцов

    for filename, actual, required in [
        ("stations.csv", station_columns, STATION_COLUMNS),
        ("links.csv", link_columns, LINK_COLUMNS),
        ("traffic.csv", traffic_columns, TRAFFIC_COLUMNS),
    ]:
        missing = required - actual

        if missing:
            errors.append(
                f"{filename}: отсутствуют столбцы {sorted(missing)}"
            )

    if errors:
        print_errors(errors)
        return False

    print("[OK] Заголовки CSV соответствуют контракту")

    # 2. Проверка станций

    station_ids = set()
    capacities = {}

    for index, row in enumerate(stations, start=2):
        station_id = row["station_id"].strip()

        if not station_id:
            errors.append(f"stations.csv: пустой station_id в строке {index}")
            continue

        if station_id in station_ids:
            errors.append(f"Повторяется станция {station_id}")

        station_ids.add(station_id)

        for field in ("x", "y", "capacity_mbps"):
            value = parse_number(row[field], field, index, errors)

            if value is not None and field == "capacity_mbps":
                if value <= 0:
                    errors.append(
                        f"{station_id}: capacity_mbps должна быть больше нуля"
                    )
                capacities[station_id] = value

    if len(stations) != EXPECTED_STATIONS:
        errors.append(
            f"Ожидалось {EXPECTED_STATIONS} станций, найдено {len(stations)}"
        )

    print(f"[OK] Станции: {len(stations)}")

    # 3. Проверка связей

    for index, row in enumerate(links, start=2):
        source = row["source_id"].strip()
        target = row["target_id"].strip()

        if source not in station_ids:
            errors.append(
                f"links.csv, строка {index}: неизвестная станция {source}"
            )

        if target not in station_ids:
            errors.append(
                f"links.csv, строка {index}: неизвестная станция {target}"
            )

        transfer = parse_number(
            row["max_transfer_mbps"],
            "max_transfer_mbps",
            index,
            errors,
        )

        if transfer is not None and transfer < 0:
            errors.append(
                f"links.csv, строка {index}: отрицательная пропускная способность"
            )

    print(f"[OK] Связи: {len(links)}")

    # 4. Проверка трафика

    timestamps_by_station = {station: set() for station in station_ids}
    rows_per_timestamp = Counter()
    seen_pairs = set()
    timestamps = set()
    overload_count = 0

    for index, row in enumerate(traffic, start=2):
        station_id = row["station_id"].strip()

        if station_id not in station_ids:
            errors.append(
                f"traffic.csv, строка {index}: неизвестная станция {station_id}"
            )
            continue

        timestamp = parse_timestamp(row["timestamp"], index, errors)

        if timestamp is not None:
            if timestamp.utcoffset() != timedelta(0):
                errors.append(
                    f"traffic.csv, строка {index}: ожидалось время UTC"
                )
            else:
                timestamps.add(timestamp)
                timestamps_by_station[station_id].add(timestamp)
                rows_per_timestamp[timestamp] += 1

                pair = (timestamp, station_id)

                if pair in seen_pairs:
                    errors.append(
                        f"Дубликат timestamp + station_id в строке {index}"
                    )

                seen_pairs.add(pair)

        demand = parse_number(
            row["demand_mbps"], "demand_mbps", index, errors
        )
        users = parse_number(
            row["active_users"], "active_users", index, errors
        )

        if demand is not None and demand < 0:
            errors.append(
                f"Отрицательный demand_mbps в строке {index}"
            )

        if users is not None and users < 0:
            errors.append(
                f"Отрицательный active_users в строке {index}"
            )

        event_flag = parse_boolean(
            row["event_flag"], "event_flag", index, errors
        )
        available = parse_boolean(
            row["available"], "available", index, errors
        )

        # Перегрузка — диагностический показатель, а не ошибка.
        if (
            demand is not None
            and station_id in capacities
            and demand > capacities[station_id]
        ):
            overload_count += 1

        # Переменные используются для проверки формата значений.
        _ = event_flag, available

    # 5. Проверка количества строк и временных шагов

    expected_rows = (
        EXPECTED_STATIONS
        * EXPECTED_DAYS
        * 24
        * 60
        // EXPECTED_STEP_MINUTES
    )

    if len(traffic) != expected_rows:
        errors.append(
            f"Ожидалось {expected_rows} записей трафика, "
            f"найдено {len(traffic)}"
        )

    if len(timestamps) != EXPECTED_DAYS * 24 * 60 // EXPECTED_STEP_MINUTES:
        errors.append(
            f"Ожидалось 8640 временных шагов, найдено {len(timestamps)}"
        )

    for timestamp, count in rows_per_timestamp.items():
        if count != EXPECTED_STATIONS:
            errors.append(
                f"{timestamp.isoformat()}: ожидалось "
                f"{EXPECTED_STATIONS} станций, найдено {count}"
            )

    for station_id, station_timestamps in timestamps_by_station.items():
        if station_timestamps != timestamps:
            errors.append(
                f"{station_id}: временные метки отличаются "
                f"от общего набора"
            )

    sorted_timestamps = sorted(timestamps)

    for previous, current in zip(
        sorted_timestamps,
        sorted_timestamps[1:],
    ):
        difference = current - previous

        if difference != timedelta(minutes=EXPECTED_STEP_MINUTES):
            errors.append(
                f"Нарушен шаг времени между "
                f"{previous.isoformat()} и {current.isoformat()}"
            )

    print(f"[OK] Записи трафика: {len(traffic)}")
    print(f"[OK] Временных шагов: {len(timestamps)}")
    print(f"[INFO] Записей с нагрузкой выше capacity: {overload_count}")

    # 6. Итог

    print("=" * 50)

    if errors:
        print(f"Проверка не пройдена. Ошибок: {len(errors)}")
        print_errors(errors)
        return False

    print("Проверка пройдена!")
    print("Все три CSV-файла соответствуют проверяемым ограничениям.")
    return True


def print_errors(errors):
    """Выводит список найденных ошибок."""
    for error in errors:
        print(f"[ERROR] {error}")


if __name__ == "__main__":
    success = validate_data()
    sys.exit(0 if success else 1)
