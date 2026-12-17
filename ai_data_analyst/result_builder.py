"""Формирование структурированного результата работы AI Data Analyst."""

from pathlib import Path
from typing import Any

from .analyst import DATA_DIR


def detect_task_type(task_description: str | None) -> str:
    """
    Определяет тип аналитической задачи по её описанию.

    Args:
        task_description: Текст запроса пользователя.

    Returns:
        Тип задачи: load, anomaly, availability, events или general.
    """
    if not task_description:
        return "general"

    prompt = task_description.lower().replace("ё", "е")

    keywords = {
        "availability": [
            "недоступ",
            "доступност",
            "отключен",
            "отказ",
            "доступна",
            "доступны",
            "недоступна",
        ],
        "events": [
            "событи",
            "мероприят",
            "мероприяти",
            "во время",
            "без событий",
            "обычных интервал",
        ],
        "anomaly": [
            "аномал",
            "скач",
            "резк",
            "изменени",
            "всплеск",
            "скачк",
        ],
        "load": [
            "нагруз",
            "перегруз",
            "загруж",
            "capacity",
            "утилизац",
        ],
    }

    for task_type, words in keywords.items():
        if any(word in prompt for word in words):
            return task_type

    return "general"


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

    task_type = detect_task_type(task_description)

    total_stations = analysis["total_stations"]
    total_records = analysis["total_records"]
    total_overloads = analysis["total_overloads"]
    total_anomalies = analysis["total_anomalies"]
    unavailable = analysis["total_unavailable_records"]

    findings = []
    plan = []
    risks = []

    # Общая информация о наборе данных.
    general_finding = (
        f"Проанализировано {total_stations} станций, "
        f"{total_records} записей трафика и "
        f"{analysis['total_time_steps']} временных шагов."
    )

    # Формирование выводов по типу задачи.
    if task_type == "load":
        findings.append(
            f"Обнаружено {total_overloads} записей, "
            "в которых нагрузка превышает пропускную способность станции."
        )

        for station in analysis["overload_ranking"][:5]:
            findings.append(
                f"Станция {station['station_id']}: "
                f"{station['overload_count']} перегрузок "
                f"({station['overload_percentage']}% интервалов)."
            )

        if analysis["overload_ranking"]:
            top_station = analysis["overload_ranking"][0]
            findings.append(
                f"Наибольшее количество перегрузок у станции "
                f"{top_station['station_id']}."
            )

        plan.extend(
            [
                "Исследовать станции с наибольшим количеством перегрузок.",
                "Проверить максимальную и среднюю утилизацию пропускной способности.",
                "Сопоставить периоды перегрузки с временными событиями.",
            ]
        )

    elif task_type == "anomaly":
        findings.append(f"Обнаружено резких скачков нагрузки: {total_anomalies}.")

        for anomaly in analysis["anomalies"][:10]:
            findings.append(
                f"Станция {anomaly['station_id']}: "
                f"{anomaly['timestamp']}, "
                f"нагрузка изменилась с "
                f"{anomaly['previous_demand_mbps']} до "
                f"{anomaly['current_demand_mbps']} Мбит/с "
                f"(изменение на {anomaly['percentage_change']}%)."
            )

        if total_anomalies == 0:
            findings.append(
                "Скачков нагрузки, соответствующих заданным порогам, не обнаружено."
            )

        plan.extend(
            [
                "Исследовать временные интервалы с резкими изменениями нагрузки.",
                "Сопоставить обнаруженные скачки с событиями и доступностью станций.",
                "Отделить восстановление нагрузки после недоступности от других аномалий.",
            ]
        )

    elif task_type == "availability":
        findings.append(f"Обнаружено записей с недоступностью станций: {unavailable}.")

        unavailable_stations = [
            station
            for station in analysis["stations"]
            if station["unavailable_count"] > 0
        ]

        if unavailable_stations:
            for station in unavailable_stations:
                findings.append(
                    f"Станция {station['station_id']}: "
                    f"{station['unavailable_count']} записей с недоступностью."
                )
        else:
            findings.append("В анализируемом наборе не обнаружено недоступных станций.")

        plan.extend(
            [
                "Проверить интервалы недоступности станций.",
                "Сопоставить недоступность с изменениями нагрузки до и после события.",
                "Отделить проблемы доступности от обычных скачков трафика.",
            ]
        )

    elif task_type == "events":
        event_records = analysis["total_event_records"]
        normal_records = analysis["total_normal_records"]

        findings.append(
            f"Записей во время событий: {event_records}; "
            f"обычных записей: {normal_records}."
        )

        if event_records and normal_records:
            event_demand = analysis["average_event_demand_mbps"]
            normal_demand = analysis["average_normal_demand_mbps"]

            findings.append(
                f"Средняя нагрузка во время событий: {event_demand} Мбит/с."
            )
            findings.append(
                f"Средняя нагрузка в обычные интервалы: {normal_demand} Мбит/с."
            )

            if normal_demand > 0:
                ratio = round(event_demand / normal_demand, 2)
                findings.append(
                    f"Отношение средней нагрузки во время событий "
                    f"к обычной нагрузке: {ratio}."
                )
        else:
            findings.append(
                "Недостаточно данных для сравнения событий и обычных интервалов."
            )

        plan.extend(
            [
                "Сравнить нагрузку на одинаковых станциях во время событий и вне их.",
                "Исследовать станции с наибольшим изменением нагрузки.",
                "Проверить влияние временных и территориальных особенностей событий.",
            ]
        )

    else:
        findings.append(general_finding)

        findings.append(
            f"Обнаружено {total_overloads} записей с превышением "
            "пропускной способности станций."
        )

        if analysis["overload_ranking"]:
            top_station = analysis["overload_ranking"][0]
            findings.append(
                f"Наибольшее количество перегрузок у станции "
                f"{top_station['station_id']}: "
                f"{top_station['overload_count']} случаев."
            )

        findings.append(f"Обнаружено резких скачков нагрузки: {total_anomalies}.")

        findings.append(f"Записей с недоступностью станций: {unavailable}.")

        if analysis["total_event_records"] and analysis["total_normal_records"]:
            findings.append(
                f"Средняя нагрузка во время событий: "
                f"{analysis['average_event_demand_mbps']} Мбит/с; "
                f"в обычные интервалы: "
                f"{analysis['average_normal_demand_mbps']} Мбит/с."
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

        plan.extend(
            [
                "Исследовать станции с наибольшим количеством перегрузок.",
                "Проверить временные интервалы с резкими скачками нагрузки.",
                "Отдельно исследовать интервалы недоступности станций.",
                "Передать результаты анализа ML Engineer для дальнейшего исследования.",
                "Проверить выявленные закономерности на дополнительных данных.",
            ]
        )

    # Общая информация добавляется в начало тематических выводов.
    if task_type != "general":
        findings.insert(0, general_finding)

    # Риски, которые важно учитывать независимо от типа задачи.
    risks.append(
        "Используемый набор данных синтетический и не отражает "
        "реальную телеметрию оператора связи."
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

    # Формирование списка файлов, относящихся к анализу.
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
            relevant_files.append(file_path.relative_to(project_root).as_posix())

    task_names = {
        "load": "анализ нагрузки станций",
        "anomaly": "обнаружение аномалий",
        "availability": "анализ доступности станций",
        "events": "сравнение нагрузки во время событий",
        "general": "общий анализ сети",
    }

    summary = (
        f"AI Data Analyst выполнил задачу: {task_names[task_type]}. "
        f"Исследовано станций: {total_stations}; "
        f"записей трафика: {total_records}; "
        f"перегрузок: {total_overloads}; "
        f"резких скачков нагрузки: {total_anomalies}."
    )

    if task_description:
        summary = f"Запрос: {task_description}\n{summary}"

    acceptance_criteria = {
        "load": [
            "Рассчитано количество превышений пропускной способности.",
            "Определены станции с наибольшим количеством перегрузок.",
            "Сформирован рейтинг проблемных станций.",
        ],
        "anomaly": [
            "Проверены резкие изменения нагрузки.",
            "Определены станции и временные интервалы скачков.",
            "Сформированы выводы по обнаруженным аномалиям.",
        ],
        "availability": [
            "Определено количество записей с недоступностью.",
            "Выявлены станции с такими записями.",
            "Сформирован план отдельного исследования доступности.",
        ],
        "events": [
            "Подсчитано количество записей во время событий и вне их.",
            "Рассчитана средняя нагрузка для обеих групп.",
            "Выполнено описательное сравнение нагрузки.",
        ],
        "general": [
            "Исходные CSV-файлы успешно обработаны.",
            "Рассчитана статистика сетевой нагрузки.",
            "Определены станции с наибольшим количеством перегрузок.",
            "Проверены резкие изменения нагрузки.",
            "Результат содержит все обязательные поля AnalysisResult.",
        ],
    }[task_type]

    return {
        "summary": summary,
        "relevant_files": relevant_files,
        "findings": findings,
        "plan": plan,
        "acceptance_criteria": acceptance_criteria,
        "risks": risks,
    }
