"""Observed LTE resource utilization and a measured last-value forecast."""

import argparse
import csv
import hashlib
import io
import logging
import math
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

from backend import hybrid
from backend.csv_pipeline import CsvTaskRunner, read_csv_file
from backend.schemas import TaskCreate, TaskStatus

logger = logging.getLogger(__name__)

LTE_FILE = "Dataset_01_LTE_2100.csv"
LTE_SHA256 = "295360ceb081973fe34a137177ac64a83ac8d6663b6f8c5b3d215439f286a3fd"
SOURCE_URL = "https://doi.org/10.5281/zenodo.17815388"
ARCHIVE_URL = "https://zenodo.org/records/17815388/files/Dataset_01.zip?download=1"
ARCHIVE_MD5 = "cba4e8c2887c0d9382c6a63736fe5ad5"
LIMITATION = "Источник не содержит ёмкости в Мбит/с и допустимые связи. Оптимизация сети не рассчитывается. Часовой пояс измерений не указан: показаны часы источника."
CITATION = "Lehoczký, P.; Turcsány, M.; Krajčovičová, L.; Zatroch, F.; Kajan, M.; Galinski, M. Performance Management Counters from Live 5G, 4G and 2G Radio Access Network. Zenodo 17815388, CC BY 4.0."


def load_lte(root: Path) -> tuple[list[dict], dict]:
    records, content = read_csv_file(root / "real_data", LTE_FILE)
    required = {"Base station", "Sector", "Timestamp", "4G RB utilization"}
    if not records or not required <= records[0].keys():
        raise ValueError("LTE CSV: missing required measurement columns")
    points = []
    seen = set()
    missing = 0
    for row in records:
        site, sector = row["Base station"].strip(), row["Sector"].strip()
        stamp = datetime.fromisoformat(row["Timestamp"])
        if not site or not sector or stamp.tzinfo is not None:
            raise ValueError("LTE CSV: invalid identity or source clock")
        identity = f"{site} / S{sector}"
        timestamp = stamp.isoformat()
        pair = (identity, timestamp)
        if pair in seen:
            raise ValueError("LTE CSV: duplicate station timestamp")
        seen.add(pair)
        raw = row["4G RB utilization"].strip()
        if not raw:
            missing += 1
            continue
        value = float(raw)
        if not math.isfinite(value) or not 0 <= value <= 100:
            raise ValueError("LTE CSV: RB utilization must be between 0 and 100")
        points.append(
            {"station_id": identity, "timestamp": timestamp, "load_pct": value,
             "site": site, "sector": sector}
        )
    if not points:
        raise ValueError("LTE CSV: no valid measurements")
    points.sort(key=lambda point: (point["timestamp"], point["station_id"]))
    return points, {
        "source": LTE_FILE,
        "columns": {"site": "Base station", "sector": "Sector", "timestamp": "Timestamp",
                    "load_pct": "4G RB utilization"},
        "archive_member": "Dataset_01/Baseband_02/" + LTE_FILE,
        "verified_source": hashlib.sha256(content).hexdigest() == LTE_SHA256,
        "sites_total": len({r["Base station"].strip() for r in records}),
        "sectors_total": len({key for key, _ in seen}),
        "sites_measured": len({p["site"] for p in points}),
        "sectors_measured": len({p["station_id"] for p in points}),
        "source_url": SOURCE_URL,
        "synthetic_data": False,
        "method": "last-value-rb-v1",
        "measurement": "4G RB utilization, %",
        "dataset_sha256": hashlib.sha256(content).hexdigest(),
        "row_count": len(records),
        "valid_measurements": len(points),
        "missing_measurements": missing,
        "timezone": "unspecified",
        "period_start": points[0]["timestamp"],
        "period_end": points[-1]["timestamp"],
        "limitation": LIMITATION,
        "simulation_unavailable_reason": "В измерениях нет ёмкостей в Мбит/с и допустимой топологии связей.",
        "citation": CITATION,
    }


def select_lte(points: list[dict], scenario: str) -> tuple[str, list[dict]]:
    snapshots = defaultdict(list)
    for point in points:
        snapshots[point["timestamp"]].append(point)
    if scenario == "lte_latest":
        anchor = max(snapshots)
    else:
        coverage = max(len(rows) for rows in snapshots.values())
        anchor = max(
            (stamp for stamp, rows in snapshots.items() if len(rows) == coverage),
            key=lambda stamp: (sum(row["load_pct"] for row in snapshots[stamp]), stamp),
        )
    return anchor, snapshots[anchor]


def lte_network(root: Path, scenario: str) -> dict:
    points, _ = load_lte(root)
    _, snapshot = select_lte(points, scenario)
    if scenario == "lte_stress":
        return hybrid.topology(p["station_id"] for p in snapshot)
    return {
        "stations": [
            {
                "station_id": row["station_id"],
                "capacity_mbps": None,
                "x": None,
                "y": None,
            }
            for row in snapshot
        ],
        "links": [],
    }


def _evaluate(points: list[dict], horizon: int) -> dict:
    stamps = sorted({point["timestamp"] for point in points})
    test_start = stamps[int(len(stamps) * 0.85)]
    observations = {(p["station_id"], p["timestamp"]): p["load_pct"] for p in points}
    errors = []
    tp = fp = fn = 0
    for point in points:
        if point["timestamp"] < test_start:
            continue
        origin = (
            datetime.fromisoformat(point["timestamp"]) - timedelta(minutes=horizon)
        ).isoformat()
        predicted = observations.get((point["station_id"], origin))
        if predicted is None:
            continue
        actual = point["load_pct"]
        errors.append(abs(actual - predicted))
        tp += int(actual > 85 and predicted > 85)
        fp += int(actual <= 85 and predicted > 85)
        fn += int(actual > 85 and predicted <= 85)
    return {
        "mae_load_pct": round(sum(errors) / len(errors), 6) if errors else None,
        "risk_precision": tp / (tp + fp) if tp + fp else None,
        "risk_recall": tp / (tp + fn) if tp + fn else None,
        "sample_count": len(errors),
        "horizon_min": horizon,
        "model_version": "last-value-rb-v1",
    }


class LteTaskRunner(CsvTaskRunner):
    def _execute(self, task_id: str) -> None:
        agent = "data_engineer"
        try:
            task = TaskCreate.model_validate(self.store.get_payload(task_id))
            self.store.update_status(task_id, TaskStatus.ANALYZING)
            self.store.update_agent_status(task_id, agent, "running")
            points, provenance = load_lte(self.root)
            anchor, snapshot = select_lte(points, task.scenario_id)
            self.store.save_result(
                task_id,
                "network",
                {
                    "stations": [
                        {
                            "station_id": point["station_id"],
                            "capacity_mbps": None,
                            "x": None,
                            "y": None,
                        }
                        for point in snapshot
                    ],
                    "links": [],
                },
            )
            stress = task.scenario_id == "lte_stress"
            warning = hybrid.NOTICE if stress else LIMITATION
            if stress:
                if not provenance["verified_source"]:
                    raise ValueError("Simulation requires verified LTE data")
                network = hybrid.topology(p["station_id"] for p in snapshot)
                self.store.save_result(task_id, "network", network)
                provenance.pop("simulation_unavailable_reason", None)
                provenance.update(simulation_assumption=warning, semi_synthetic=True,
                                  limitation="Часовой пояс источника не указан.")
            history = [point for point in points if point["timestamp"] <= anchor]
            provenance["observation_at"] = anchor
            provenance["history_row_count"] = len(history)
            self.store.save_result(task_id, "provenance", provenance)
            self.store.update_agent_status(task_id, agent, "completed")
            agent = "analyst"
            self.store.update_agent_status(task_id, agent, "running")
            self.store.save_result(
                task_id,
                "analysis",
                {
                    "summary": f"Измерения LTE: {len(points)} валидных наблюдений, {len(snapshot)} секторов в срезе {anchor}.",
                    "findings": [
                        "Показатель: использование радиоресурсов, %.",
                        f"Пропусков измерений: {provenance['missing_measurements']}; нули сохранены.",
                    ],
                    "risks": [
                        warning,
                        "Это исторические измерения, а не поток оператора в реальном времени.",
                    ],
                },
            )
            ranked = sorted(snapshot, key=lambda p: -p["load_pct"])
            previous_at = (datetime.fromisoformat(anchor) - timedelta(minutes=15)).isoformat()
            previous = {p["station_id"]: p["load_pct"] for p in history if p["timestamp"] == previous_at}
            changes = {p["station_id"]: p["load_pct"] - previous[p["station_id"]]
                       for p in snapshot if p["station_id"] in previous}
            stats = {
                "top": {p["station_id"]: p["load_pct"] for p in ranked[:3]},
                "above85": sum(p["load_pct"] > 85 for p in snapshot),
                "mean": sum(p["load_pct"] for p in snapshot) / len(snapshot),
                "jumps20": {k: v for k, v in changes.items() if abs(v) >= 20},
            }
            analysis = self.store.get_result(task_id)["analysis"]
            analysis["statistics"] = stats
            analysis["findings"].extend([
                "Лидеры среза: " + ", ".join(f"{k} {v:.2f}%" for k, v in stats["top"].items()),
                (f"Среднее {stats['mean']:.2f}%. Выше 85%: {stats['above85']}. "
                f"Скачков на 20 п.п. и более за 15 мин: {len(stats['jumps20'])} из {len(changes)} пар."),
            ])
            self.store.save_result(task_id, "analysis", analysis)
            cutoff = datetime.fromisoformat(anchor) - timedelta(hours=2)
            self.store.save_result(
                task_id,
                "history",
                [
                    point
                    for point in history
                    if datetime.fromisoformat(point["timestamp"]) >= cutoff
                ],
            )
            self.store.update_agent_status(task_id, agent, "completed")
            agent = "ml_engineer"
            self.store.update_status(task_id, TaskStatus.DEVELOPING)
            self.store.update_agent_status(task_id, agent, "running")
            if provenance["verified_source"]:
                from ml.lte import train

                predictions, metrics, evaluation = train(history, task.horizon_min)
                analysis = self.store.get_result(task_id)["analysis"]
                onset = evaluation["onset"]["test"]
                analysis["findings"].append(f"Тест новых превышений 85%: {onset['hits']} из {onset['events']}, сигналов {onset['alerts']}.")
                alerts = evaluation["early_warning_ids"]
                analysis["findings"].append("Раннее предупреждение по росту нагрузки: " + (", ".join(alerts) or "нет сигналов"))
                analysis["risks"].append("Сигнал тренда экспериментальный. Порог 85% относится к радиоресурсам.")
                self.store.save_result(task_id, "analysis", analysis)
                provenance.update(method=metrics["model_version"], evaluation=evaluation)
                self.store.save_result(task_id, "provenance", provenance)
            else:
                predictions = {p["station_id"]: p["load_pct"] for p in snapshot}
                metrics = _evaluate(history, task.horizon_min)
            target = (
                datetime.fromisoformat(anchor) + timedelta(minutes=task.horizon_min)
            ).isoformat()
            forecast = [
                {
                    "station_id": point["station_id"],
                    "forecast_at": target,
                    "horizon_min": task.horizon_min,
                    "predicted_load_pct": predictions[point["station_id"]],
                    "predicted_demand_mbps": None,
                    "risk": predictions[point["station_id"]] > 85,
                    "model_version": metrics["model_version"],
                }
                for point in snapshot
            ]
            self.store.save_result(
                task_id, "ml", {"forecast": forecast, "metrics": metrics}
            )
            self.store.update_agent_status(task_id, agent, "completed")
            self.store.update_status(task_id, TaskStatus.REVIEWING)
            checks = {
                "observed_values": all(
                    0 <= point["load_pct"] <= 100 for point in points
                ),
                "temporal_split": all(
                    point["timestamp"] <= anchor for point in history
                ),
            }
            checks["forecast"] = len(forecast) == len(snapshot) and all(
                math.isfinite(p["predicted_load_pct"]) and 0 <= p["predicted_load_pct"] <= 100
                and p["predicted_demand_mbps"] is None for p in forecast)
            if provenance["verified_source"]:
                checks["evaluation"] = evaluation["start"] < evaluation["validation_start"] < evaluation["test_start"] < evaluation["end"] == anchor and metrics["sample_count"] > 0
            simulation = None
            if stress and all(checks.values()):
                self.store.update_agent_status(task_id, "runner", "running")
                simulation = hybrid.run(network, forecast)
                checks["transfer_replay"] = True
            if not all(checks.values()):
                raise ValueError("LTE quality checks failed")
            self.store.save_result(
                task_id,
                "tests",
                {
                    "review_status": "computed",
                    "summary": "Измерения прочитаны, прогноз и его ошибки рассчитаны по временным парам. Независимая проверка не запускалась.",
                    "issues": [warning],
                    "metrics": metrics,
                    "simulation": simulation,
                    "evidence": {
                        "checks": checks,
                        "required_checks": list(checks),
                        "independent": False,
                    },
                },
            )
            self.store.update_agent_status(task_id, "runner", "completed" if stress else "skipped")
            self.store.update_agent_status(task_id, "reviewer", "skipped")
            if task.use_llm:
                from backend.router import review_task
                if not review_task(self.store, task_id, task):
                    return
            self.store.set_warning(task_id, warning)
        except (ValueError, KeyError, OSError, UnicodeError, csv.Error) as exc:
            self.store.fail(task_id, f"LTE CSV: {exc}", agent=agent)
        except Exception as exc:
            self.store.fail(
                task_id, f"LTE calculation failed ({type(exc).__name__})", agent=agent
            )
            logger.exception("LTE task %s failed", task_id)


def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", required=True)
    parser.parse_args()
    destination = Path(__file__).resolve().parents[1] / "real_data" / LTE_FILE
    if destination.exists():
        if hashlib.sha256(destination.read_bytes()).hexdigest() != LTE_SHA256:
            raise SystemExit("Existing LTE CSV checksum mismatch. File preserved.")
        print("Verified", destination)
        return
    with urlopen(ARCHIVE_URL, timeout=30) as response:
        archive = response.read(9_000_001)
    if len(archive) > 9_000_000 or hashlib.md5(archive).hexdigest() != ARCHIVE_MD5:
        raise SystemExit("Dataset_01.zip checksum mismatch")
    with ZipFile(io.BytesIO(archive)) as bundle:
        member = bundle.getinfo("Dataset_01/Baseband_02/" + LTE_FILE)
        if member.file_size > 50_000_000:
            raise SystemExit("LTE source exceeds 50 MB")
        content = bundle.read(member)
    if hashlib.sha256(content).hexdigest() != LTE_SHA256:
        raise SystemExit("LTE CSV checksum mismatch")
    destination.parent.mkdir(exist_ok=True)
    with destination.open("xb") as stream:
        stream.write(content)
    print(destination)


if __name__ == "__main__":
    _main()
