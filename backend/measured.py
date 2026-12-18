"""Measured sector PRB and hourly HTTP volume. No transfer graph is inferred."""

import csv
import io
import math
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from threading import Lock
from zipfile import ZipFile

import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.neighbors import NearestNeighbors
from threadpoolctl import threadpool_limits

from backend.csv_pipeline import CsvTaskRunner
from backend.schemas import TaskCreate, TaskStatus
from backend.sources import FILES, verify
from ml.lte import metrics, split
from ml.onset import evaluate_onsets

LIMIT = "Физические ёмкости и разрешённые переходы неизвестны. Перераспределение не рассчитывается."
HORIZONS = {"city": (60,), "netdata": (30, 60)}
LOCK = Lock()


def read_city(path):
    with ZipFile(path) as z:

        def rows(name):
            with z.open("traceset/" + name + ".csv") as f:
                yield from csv.DictReader(io.TextIOWrapper(f, encoding="utf8"))

        coords = {}
        for r in rows("topology"):
            loc = float(r["lon"]), float(r["lat"])
            if r["bs"] in coords or not all(map(math.isfinite, loc)):
                raise ValueError("Invalid relative position")
            coords[r["bs"]] = loc
        for r in rows("cellular_traffic"):
            t = int(r["time_hour"])
            if t % 3600:
                raise ValueError("Not an hourly timestamp")
            yield r["bs"], t // 3600, float(r["bytes"]) / 1e6, coords[r["bs"]]


def read_net(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        # Resolve the header once for the 2.3M rows in the verified source.
        reader = csv.reader(f)
        header = next(reader)
        clock, usage, station, cell = (
            header.index(name)
            for name in ("Timestamp", "PRB Usage Ratio (%)", "Base Station ID", "Cell ID")
        )
        slots = {}
        for row in reader:
            stamp = row[clock]
            if stamp not in slots:
                h, m = map(int, stamp.split(":"))
                if not 0 <= h < 24 or m not in (0, 30):
                    raise ValueError("Invalid half-hour clock")
                slots[stamp] = h * 2 + m // 30
            raw = row[usage].strip()
            yield (
                row[station] + "/" + row[cell],
                slots[stamp],
                float(raw) if raw else math.nan,
                (None, None),
            )


@lru_cache(maxsize=2)
def load(path, key, mtime):
    verify(path, key)
    city = key == "city"
    n = 192 if city else 48
    start = 1345305600 // 3600 if city else 0
    series = {}
    coords = {}
    missing = invalid = 0
    count = 0
    for station, time, value, xy in (read_city if city else read_net)(path):
        count += 1
        i = time - start
        if not 0 <= i < n or not station:
            raise ValueError("Unexpected time range or station")
        if station not in series:
            series[station] = [None] * n
            coords[station] = xy
        if series[station][i] is not None:
            raise ValueError("Duplicate station and timestamp")
        if math.isnan(value):
            missing += 1
        elif not math.isfinite(value) or value < 0 or (not city and value > 100):
            invalid += 1
            value = math.nan
        series[station][i] = value
    ids = sorted(series)
    y = np.array([series[s] for s in ids], dtype=float).T
    del series
    meta = {
        "row_count": count,
        "missing": missing,
        "invalid": invalid,
        "absent_slots": int(y.size - count),
        "stations": len(ids),
        "valid_measurements": int(np.isfinite(y).sum()),
    }
    # Fixed strides bound CPU and avoid selecting stations by future activity.
    stride = 8 if city else 4
    keep = np.flatnonzero(np.isfinite(y[: n * 70 // 100]).any(axis=0))[::stride]
    return [ids[i] for i in keep], y[:, keep].copy(), coords, meta


def timestamp(city, t):
    if city:
        return datetime.fromtimestamp(
            1345305600 + t * 3600, timezone(timedelta(hours=8))
        ).isoformat()
    return f"{(t // 2) % 24:02d}:{(t % 2) * 30:02d}"


def spatial(y, positions):
    # Relative positions only. Exclude self even for duplicate coordinate pairs.
    neighbors = (
        NearestNeighbors(n_neighbors=4)
        .fit(positions)
        .kneighbors(positions, return_distance=False)
    )
    indices = [[j for j in row if j != i][:3] for i, row in enumerate(neighbors)]
    values = y[:, indices]
    count = np.isfinite(values).sum(axis=2)
    return np.divide(
        np.nansum(values, axis=2), count, out=np.full_like(y, np.nan), where=count > 0
    )


def evaluate(y, steps, positions):
    city = positions is not None
    cols = []
    for lag in [0, 1, 2, 24] if city else [0, 1, 2, 4]:
        x = np.full_like(y, np.nan)
        x[lag:] = y[: len(y) - lag]
        cols.append(x)
    if city:
        cols.append(spatial(y, positions))
    x = np.stack(cols, axis=-1)
    train, val, test = parts = tuple(split(y, steps))

    def target(idx):
        r, c = idx
        return y[r + steps, c]

    def stats(idx, pred):
        if not city:
            return metrics(target(idx), pred)
        err = target(idx) - pred
        return {
            "mae_mb": float(np.mean(abs(err))),
            "rmse_mb": float(np.sqrt(np.mean(err**2))),
            "sample_count": len(err),
        }

    models = {}
    for name, num in [("temporal", 4), ("spatial", 5)] if city else [("temporal", 4)]:
        models[name] = HistGradientBoostingRegressor(
            max_iter=60, max_leaf_nodes=15, random_state=42, early_stopping=False
        ).fit(x[train][:, :num], target(train))

    def predict(name, idx):
        if name == "baseline":
            return y[idx]
        model = models[name]
        return np.clip(
            model.predict(x[idx][:, : model.n_features_in_]), 0, None if city else 100
        )

    validation = {
        name: stats(val, predict(name, val)) for name in ["baseline", *models]
    }
    winner = min(
        validation, key=lambda k: validation[k]["mae_mb" if city else "mae_load_pct"]
    )
    from backend.reviewer import reference_errors
    predictions_test = {name: predict(name, test) for name in validation}
    tests = {name: stats(test, pred) for name, pred in predictions_test.items()}
    # Limit visual payload only, after evaluation on all sampled series.
    indices = np.flatnonzero(np.isfinite(y[-1]))[:60]
    predictions = predict(winner, (len(y) - 1, indices))
    detail = {
        "validation": validation,
        "reference_errors": reference_errors(target(test), predictions_test[winner]),
        "test": tests,
        "selected": winner,
        "train_pairs": len(train[0]),
        "validation_slot": len(y) * 70 // 100,
        "test_slot": len(y) * 85 // 100,
    }
    if not city:
        detail["onset"] = evaluate_onsets(x, y, steps, parts)
    return indices, predictions, detail


def dataset(root, key):
    path = Path(root) / "real_data" / FILES[key][0]
    stat = path.stat()
    return path, (stat.st_mtime_ns, stat.st_size, stat.st_ino)


@lru_cache(maxsize=3)
def compute(path, mtime, key, horizon):
    if horizon not in HORIZONS[key]:
        raise ValueError("Unsupported source horizon")
    ids, y, coords, meta = load(path, key, mtime)
    city = key == "city"
    step = 60 if city else 30
    steps = horizon // step
    with threadpool_limits(limits=1):
        indices, pred, detail = evaluate(
            y, steps, [coords[s] for s in ids] if city else None
        )
    method = detail["selected"]
    scores = dict(detail["test"][method], model_version=method, horizon_min=horizon)
    name, _, digest, url = FILES[key]
    source = dict(
        meta,
        source=name,
        source_url=url + name,
        dataset_sha256=digest,
        verified_source=True,
        synthetic_data=False,
        method=method,
        evaluation=detail,
        sampled_series=len(ids),
        measurement="HTTP · МБ за час" if city else "PRB Usage Ratio (%)",
        observation_at=timestamp(city, len(y) - 1),
        timezone="GMT+8" if city else "unspecified",
        limitation=LIMIT,
        simulation_unavailable_reason=LIMIT,
    )
    stations = []
    forecast = []
    history = []
    for j, value in zip(indices, pred, strict=True):
        identity = ids[j]
        lon, lat = coords[identity]
        stations.append(
            {"station_id": identity, "x": lon, "y": lat, "capacity_mbps": None}
        )
        forecast.append(
            {
                "station_id": identity,
                "horizon_min": horizon,
                "model_version": method,
                "forecast_at": timestamp(city, len(y) - 1 + steps),
                "day_offset": 0 if city else 1,
                "predicted_volume_mb": float(value) if city else None,
                "predicted_load_pct": None if city else float(value),
                "predicted_demand_mbps": None,
                "risk": None if city else bool(value > 85),
            }
        )
        for t in range(len(y) - 24, len(y)):
            if np.isfinite(y[t, j]):
                history.append(
                    dict(
                        station_id=identity,
                        timestamp=timestamp(city, t),
                        slot=t,
                        **{"volume_mb" if city else "load_pct": float(y[t, j])},
                    )
                )
    checks = {
        "valid_forecast": bool(
            len(pred)
            and np.isfinite(pred).all()
            and (pred >= 0).all()
            and (city or (pred <= 100).all())
        ),
        "temporal_split": detail["validation_slot"] < detail["test_slot"] < len(y),
        "measured_only": all(s["capacity_mbps"] is None for s in stations),
        "valid_metrics": all(
            math.isfinite(v) for v in scores.values() if isinstance(v, (int, float))
        ),
    }
    if not all(checks.values()):
        raise ValueError("Measured quality checks failed")
    findings = [
        f"Для оценки выбрано рядов: {len(ids)}. На графике доступно: {len(indices)}.",
        "Относительные координаты. Близость не подтверждает возможность переключения."
        if city
        else "Один будний день. Дата и часовой пояс не опубликованы. Прогноз на следующие сутки.",
    ]
    if not city:
        onset = detail["onset"]["test"]
        findings.append(
            f"Новые превышения 85%: {onset['hits']} из {onset['events']}. Сигналов: {onset['alerts']}."
        )
    return {
        "network": {"stations": stations, "links": []},
        "provenance": source,
        "history": history,
        "analysis": {
            "summary": f"{name} · {source['measurement']} · {method}",
            "findings": findings,
            "risks": [LIMIT],
        },
        "ml": {"forecast": forecast, "metrics": scores},
        "tests": {
            "metrics": scores,
            "review_status": "computed",
            "summary": "Проверены прогноз, шкала и разбиение по времени.",
            "issues": [LIMIT],
            "simulation": None,
            "evidence": {
                "checks": checks,
                "required_checks": list(checks),
                "independent": False,
            },
        },
    }


def network(root, key):
    with LOCK:
        path, stamp = dataset(root, key)
        ids, y, coords, _ = load(path, key, stamp)
        return {
            "stations": [
                {
                    "station_id": ids[i],
                    "x": coords[ids[i]][0],
                    "y": coords[ids[i]][1],
                    "capacity_mbps": None,
                }
                for i in np.flatnonzero(np.isfinite(y[-1]))[:60]
            ],
            "links": [],
        }


class MeasuredRunner(CsvTaskRunner):
    def _execute(self, task_id):

        from backend.router import review_task

        agent = "data_engineer"
        try:
            task = TaskCreate.model_validate(self.store.get_payload(task_id))
            self.store.start_stage(task_id, TaskStatus.ANALYZING, data_engineer="running")
            with LOCK:
                args = dataset(self.root, task.scenario_id)
                load(args[0], task.scenario_id, args[1])
                agent = "ml_engineer"
                self.store.start_stage(
                    task_id, TaskStatus.DEVELOPING, data_engineer="completed",
                    analyst="running", ml_engineer="running",
                )
                # The shared snapshot is serialized read-only. Reviewer loads its own copy.
                result = compute(*args, task.scenario_id, task.horizon_min)
            self.store.save_results(task_id, result)
            from backend.reviewer import review

            agent = "reviewer"
            review(self.store, task_id, task, analyst="completed", ml_engineer="completed", runner="skipped")
            if task.use_llm and not review_task(self.store, task_id, task):
                return
            self.store.set_warning(task_id, LIMIT)
        except Exception as exc:  # noqa: BLE001 - persist terminal task failures
            self.store.fail(
                task_id,
                f"Measurement processing failed ({type(exc).__name__})",
                agent=agent,
            )
