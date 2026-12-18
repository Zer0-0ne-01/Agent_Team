"""Compare configured Cloud.ru GigaChat routes against computed project tasks."""

import argparse
import json
import os
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

import httpx
from dotenv import load_dotenv
from fastapi.testclient import TestClient

from backend import router
from backend.main import create_app
from backend.schemas import TaskCreate

CASES = (
    (
        "Data Analyst",
        "lte_stress",
        15,
        "Проверь всплески нагрузки и отдели измерения от модельных допущений.",
    ),
    (
        "Data Engineer",
        "netdata",
        30,
        "Проверь пропуски и временные метки измерений перед обучением.",
    ),
    (
        "ML Engineer",
        "city",
        60,
        "Предложи проверку прогноза по сравнению с базовой моделью на отложенном периоде.",
    ),
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--models", nargs="+", default=[router.DEFAULT_MODEL])
    parser.add_argument("--repetitions", type=int, choices=range(2, 4), default=2)
    parser.add_argument("--budgets", nargs="+", type=int, choices=(512, 1024, 2048), default=[512, 1024, 2048])
    parser.add_argument("--max-requests", type=int, default=12)
    parser.add_argument(
        "--output", type=Path, default=Path("artifacts/gigachat-model-probe.json")
    )
    args = parser.parse_args()
    if not 2 <= args.max_requests <= 50:
        parser.error("--max-requests must be between 2 and 50")
    if args.env_file:
        load_dotenv(args.env_file, override=False)
    if not router.api_key():
        parser.error("Set GIGACHAT_API_KEY or supply a local --env-file")
    models = args.models
    if not all(router.gigachat_model(model) for model in models):
        parser.error("Only GigaChat model IDs from Cloud.ru are supported")
    with httpx.Client(timeout=20, trust_env=False) as catalog_client:
        catalog = catalog_client.get(
            router.BASE_URL + "/models",
            headers={"Authorization": "Bearer " + router.api_key()},
        ).raise_for_status().json()["data"]
    available = {model["id"] for model in catalog}
    if not set(models) <= available:
        parser.error("A configured model is absent from the Cloud.ru catalog")
    contexts = []
    with TestClient(
        create_app(database_path=":memory:", execution_mode="csv")
    ) as client:
        for role, scenario, horizon, prompt in CASES:
            task = TaskCreate(prompt=prompt, scenario_id=scenario, horizon_min=horizon)
            response = client.post("/api/tasks", json=task.model_dump())
            response.raise_for_status()
            data = client.app.state.store.get_result(response.json()["task_id"])
            contexts.append((role, task, router.build_context(data)))
    records = []
    report = {"provider": "Cloud.ru", "started_at": datetime.now(UTC).isoformat(), "records": records}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    used = 0
    for repetition in range(args.repetitions):
        for budget in args.budgets:
            for model in models:
                for role, task, context in contexts:
                    if used + 2 > args.max_requests:
                        report["stopped"] = "request budget"
                        args.output.write_text(
                            json.dumps(report, ensure_ascii=False, indent=2),
                            encoding="utf-8",
                        )
                        return
                    prefix = "GIGACHAT_" + next(
                        k.upper() for k, r in router.ROLES if r == role
                    )
                    settings = {
                        "GIGACHAT_BASE_URL": "https://foundation-models.api.cloud.ru/v1",
                        prefix + "_MODEL": model,
                        prefix + "_FALLBACK_MODEL": "",
                        prefix + "_MAX_TOKENS": str(budget),
                    }
                    record = {
                        "repetition": repetition + 1,
                        "role": role,
                        "source": task.scenario_id,
                        "budget": budget,
                        "attempts": [],
                    }
                    daily = False
                    with patch.dict(os.environ, settings):
                        try:
                            record["recommendation"] = router.advise(
                                role, task, context, trace=record["attempts"]
                            )
                        except router.QuotaLimit:
                            daily = True
                            record["error"] = "quota limit"
                        except (RuntimeError, ValueError, httpx.HTTPError) as exc:
                            record["error"] = type(exc).__name__
                    used += len(record["attempts"])
                    records.append(record)
                    report["requests"] = used
                    args.output.write_text(
                        json.dumps(report, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    print(
                        role,
                        model,
                        budget,
                        record.get("error", "validated"),
                        flush=True,
                    )
                    if daily:
                        return


if __name__ == "__main__":
    main()
