"""Модуль визуализации результатов анализа сетевого трафика."""

from collections import defaultdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.dates as mdates
import matplotlib.pyplot as plt

from ai_data_analyst.analyst import (
    DATA_DIR,
    analyze_network,
    parse_timestamp,
    read_csv,
)


REPORTS_DIR = Path(__file__).resolve().parent / "reports"


def prepare_visualization_data(data_dir: Path = DATA_DIR) -> dict:
    """Подготавливает временные ряды и данные для тепловой карты."""
    stations = read_csv("stations.csv", data_dir)
    traffic = read_csv("traffic.csv", data_dir)

    capacities = {
        row["station_id"]: float(row["capacity_mbps"])
        for row in stations
    }

    # Группируем нагрузку по временным меткам.
    time_series = defaultdict(list)

    # Группируем утилизацию по станциям и календарным дням.
    daily_utilization = defaultdict(lambda: defaultdict(list))

    for row_number, row in enumerate(traffic, start=2):
        station_id = row["station_id"]
        timestamp = parse_timestamp(row["timestamp"], row_number)
        demand = float(row["demand_mbps"])

        time_series[timestamp].append(demand)

        day = timestamp.date()
        utilization = demand / capacities[station_id] * 100

        daily_utilization[station_id][day].append(utilization)

    # Рассчитываем среднюю нагрузку по всей сети за каждый шаг.
    timestamps = sorted(time_series)

    average_network_demand = [
        sum(time_series[timestamp]) / len(time_series[timestamp])
        for timestamp in timestamps
    ]

    # Рассчитываем среднюю дневную утилизацию каждой станции.
    days = sorted({
        day
        for station_days in daily_utilization.values()
        for day in station_days
    })

    station_ids = sorted(capacities)

    heatmap_data = []

    for station_id in station_ids:
        daily_values = []

        for day in days:
            values = daily_utilization[station_id].get(day, [])

            daily_values.append(
                sum(values) / len(values) if values else 0
            )

        heatmap_data.append(daily_values)

    return {
        "timestamps": timestamps,
        "average_network_demand": average_network_demand,
        "days": days,
        "station_ids": station_ids,
        "heatmap_data": heatmap_data,
    }


def plot_network_demand(data: dict, output_dir: Path) -> Path:
    """Строит график изменения средней нагрузки сети."""
    fig, ax = plt.subplots(figsize=(14, 6))

    ax.plot(
        data["timestamps"],
        data["average_network_demand"],
        linewidth=0.8,
        label="Средняя нагрузка",
    )

    ax.set_title("Изменение средней нагрузки сети")
    ax.set_xlabel("Дата и время")
    ax.set_ylabel("Нагрузка, Мбит/с")
    ax.grid(True, alpha=0.3)
    ax.legend()

    ax.xaxis.set_major_formatter(
        mdates.DateFormatter("%d.%m %H:%M")
    )
    fig.autofmt_xdate()

    path = output_dir / "network_demand.png"
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)

    return path


def plot_station_utilization(result: dict, output_dir: Path) -> Path:
    """Сравнивает среднюю утилизацию пропускной способности станций."""
    stations = sorted(
        result["stations"],
        key=lambda item: item["average_utilization_percent"],
        reverse=True,
    )

    station_ids = [item["station_id"] for item in stations]
    utilization = [
        item["average_utilization_percent"] for item in stations
    ]

    fig, ax = plt.subplots(figsize=(12, 6))

    bars = ax.bar(station_ids, utilization)

    ax.axhline(
        y=100,
        linestyle="--",
        linewidth=1.5,
        label="Предельная пропускная способность (100%)",
    )

    ax.set_title("Средняя утилизация пропускной способности станций")
    ax.set_xlabel("Станция")
    ax.set_ylabel("Утилизация, %")
    ax.grid(axis="y", alpha=0.3)
    ax.legend()

    for bar, value in zip(bars, utilization):
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height(),
            f"{value:.1f}%",
            ha="center",
            va="bottom",
            fontsize=8,
        )

    path = output_dir / "station_utilization.png"
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)

    return path


def plot_utilization_heatmap(data: dict, output_dir: Path) -> Path:
    """Строит тепловую карту средней дневной утилизации станций."""
    fig, ax = plt.subplots(figsize=(15, 7))

    image = ax.imshow(
        data["heatmap_data"],
        aspect="auto",
        interpolation="nearest",
        vmin=0,
    )

    ax.set_title("Тепловая карта утилизации станций по дням")
    ax.set_xlabel("Дата")
    ax.set_ylabel("Станция")

    ax.set_yticks(range(len(data["station_ids"])))
    ax.set_yticklabels(data["station_ids"])

    day_labels = [
        day.strftime("%d.%m") for day in data["days"]
    ]

    tick_positions = list(range(0, len(day_labels), 3))

    ax.set_xticks(tick_positions)
    ax.set_xticklabels(
        [day_labels[index] for index in tick_positions],
        rotation=45,
        ha="right",
    )

    colorbar = fig.colorbar(image, ax=ax)
    colorbar.set_label("Средняя утилизация, %")

    path = output_dir / "utilization_heatmap.png"
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)

    return path


def plot_overload_ranking(result: dict, output_dir: Path) -> Path:
    """Строит рейтинг станций по количеству перегрузок."""
    stations = result["overload_ranking"]

    station_ids = [item["station_id"] for item in stations]
    overloads = [item["overload_count"] for item in stations]

    fig, ax = plt.subplots(figsize=(12, 6))

    bars = ax.bar(station_ids, overloads)

    ax.set_title("Количество перегрузок по станциям")
    ax.set_xlabel("Станция")
    ax.set_ylabel("Количество перегрузок")
    ax.grid(axis="y", alpha=0.3)

    for bar, value in zip(bars, overloads):
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            bar.get_height(),
            str(value),
            ha="center",
            va="bottom",
            fontsize=8,
        )

    path = output_dir / "overload_ranking.png"
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)

    return path


def create_visualizations(
    data_dir: Path = DATA_DIR,
    output_dir: Path = REPORTS_DIR,
) -> list[Path]:
    """Создаёт и сохраняет все четыре графика аналитического отчёта."""
    output_dir.mkdir(parents=True, exist_ok=True)

    result = analyze_network(data_dir)
    visualization_data = prepare_visualization_data(data_dir)

    generated_files = [
        plot_network_demand(visualization_data, output_dir),
        plot_station_utilization(result, output_dir),
        plot_utilization_heatmap(visualization_data, output_dir),
        plot_overload_ranking(result, output_dir),
    ]

    return generated_files


if __name__ == "__main__":
    files = create_visualizations()

    print("Визуализация завершена!")
    print("Созданы следующие графики:")

    for file_path in files:
        print(f"[OK] {file_path}")
