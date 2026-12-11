"""Формирование структурированного результата работы AI Data Analyst."""

from pathlib import Path
from typing import Any

from .analyst import DATA_DIR


def build_analysis_result(
    analysis: dict[str, Any],
    data_dir: Path = DATA_DIR,
    task_description: str | None = None,
) -> dict[str, Any]:
    """
    Преобразует результаты сетевой аналитики в структуру AnalysisResult.

    Args:
        analysis: Словарь, возвращённый функцией analyze_network.
        data_dir: Путь к каталогу с исходными CSV-файлами.
        task_description: Исходное описание задачи пользователя.

    Returns:
        Словарь с полями, совместимыми с backend.schemas.AnalysisResult.
    """
    required_keys = {
        "total_stations",
        "total_records",
        "total_time_steps",
        "total_overloads",
        "total_unavailable_records",
        "total_event_records",
        "total_normal_records",
        "average_event_demand_mbps",
        "average_normal_demand_mbps",
        "total_anomalies",
        "anomalies",
        "stations",
        "overload_ranking",
    }

    missing_keys = required_keys - analysis.keys()

    if missing_keys:
        raise ValueError(
            f"В результатах анализа отсутствуют поля: {sorted(missing_keys)}"
        )

    findings = []
    risks = []
    plan = []

    total_stations = analysis["total_stations"]
    total_records = analysis["total_records"]
    total_overloads = analysis["total_overloads"]
    total_anomalies = analysis["total_anomalies"]
    unavailable = analysis["total_unavailable_records"]

    findings.append(
        f"Проанализировано {total_stations} станций, "
        f"{total_records} записей трафика и "
        f"{analysis['total_time_steps']} временных шагов."
    )

    findings.append(
        f"Обнаружено {total_overloads} записей, "
        "в которых нагрузка превышает пропускную способность станции."
    )

    if analysis["overload_ranking"]:
        top_station = analysis["overload_ranking"][0]

        findings.append(
            f"Наибольшее количество перегрузок у станции "
            f"{top_station['station_id']}: "
            f"{top_station['overload_count']} случаев "
            f"({top_station['overload_percentage']}% интервалов)."
        )

    if total_anomalies:
        findings.append(
            f"Обнаружено резких скачков нагрузки: {total_anomalies}."
        )

        for anomaly in analysis["anomalies"][:5]:
            findings.append(
                f"Станция {anomaly['station_id']}: "
                f"{anomaly['timestamp']}, "
                f"нагрузка выросла с "
                f"{anomaly['previous_demand_mbps']} до "
                f"{anomaly['current_demand_mbps']} Мбит/с "
                f"(рост на {anomaly['percentage_change']}%)."
            )

    if analysis["total_event_records"] and analysis["total_normal_records"]:
        event_demand = analysis["average_event_demand_mbps"]
        normal_demand = analysis["average_normal_demand_mbps"]

        findings.append(
            f"Средняя нагрузка во время событий: {event_demand} Мбит/с; "
            f"в обычные интервалы: {normal_demand} Мбит/с."
        )

    if unavailable:
        findings.append(
            f"Обнаружено записей с недоступностью станций: {unavailable}."
        )

    if analysis["overload_ranking"]:
        plan.append(
            "В первую очередь исследовать станции с наибольшим "
            "количеством перегрузок."
        )

    if total_anomalies:
        plan.append(
            "Проверить временные интервалы с резкими скачками нагрузки "
            "и сопоставить их с событиями."
        )

    if unavailable:
        plan.append(
            "Отдельно исследовать интервалы недоступности станций."
        )

    plan.append(
        "Передать результаты анализа ML Engineer для дальнейшего "
        "исследования и построения прогнозных моделей."
    )

    plan.append(
        "Проверить выявленные закономерности на дополнительных данных."
    )

    risks.append(
        "Используемый в текущем проекте набор данных синтетический "
        "и не отражает реальную телеметрию оператора связи."
    )

    if total_anomalies:
        risks.append(
            "Резкие скачки нагрузки не обязательно означают неисправность: "
            "они могут быть связаны с мероприятиями или другими событиями."
        )

    if analysis["total_event_records"]:
        risks.append(
            "Разница между нагрузкой во время событий и обычными "
            "интервалами сама по себе не доказывает причинную связь."
        )

    if unavailable:
        risks.append(
            "Недоступность станции необходимо анализировать отдельно "
            "от обычных скачков нагрузки."
        )

    relevant_files = []

    project_root = Path(data_dir).resolve().parent

    source_files = [
        Path(data_dir) / "stations.csv",
        Path(data_dir) / "links.csv",
        Path(data_dir) / "traffic.csv",
    ]

    report_files = [
        project_root / "ai_data_analyst" / "reports" / "network_demand.png",
        project_root / "ai_data_analyst" / "reports" / "station_utilization.png",
        project_root / "ai_data_analyst" / "reports" / "utilization_heatmap.png",
        project_root / "ai_data_analyst" / "reports" / "overload_ranking.png",
    ]

    for file_path in source_files + report_files:
        if file_path.exists():
            relevant_files.append(
                file_path.relative_to(project_root).as_posix()
            )

    summary = (
        f"AI Data Analyst завершил анализ телекоммуникационной сети. "
        f"Исследовано станций: {total_stations}; "
        f"записей трафика: {total_records}; "
        f"перегрузок: {total_overloads}; "
        f"резких скачков нагрузки: {total_anomalies}."
    )

    if task_description:
        summary = (
            f"Задача: {task_description}\n"
            f"{summary}"
        )

    return {
        "summary": summary,
        "relevant_files": relevant_files,
        "findings": findings,
        "plan": plan,
        "acceptance_criteria": [
            "Исходные CSV-файлы успешно обработаны.",
            "Рассчитана статистика сетевой нагрузки.",
            "Определены станции с наибольшим количеством перегрузок.",
            "Проверены резкие изменения нагрузки.",
            "Результат содержит все обязательные поля AnalysisResult.",
        ],
        "risks": risks,
    }
