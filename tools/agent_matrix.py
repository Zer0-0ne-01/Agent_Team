"""Run with python -m tools.agent_matrix after installing all three datasets."""

import argparse
import json
import logging
import os
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend import router
from backend.main import create_app
from backend.schemas import TaskCreate

PROMPTS = (
    "Выдели пик нагрузки.",
    "Проверь часы наблюдений.",
    "Оцени число пропусков.",
    "Проверь хронологию срезов.",
    "Объясни источник данных.",
    "Оцени стабильность прогноза.",
    "Можно ли перенести нагрузку?",
    "Сопоставь с базовой моделью.",
    "Разбери ложные тревоги.",
    "Опиши ограничения сети.",
    "Какие данные нужны для handover?",
    "Проверь единицы трафика.",
    "Выбери метрику для пиков.",
    "Оцени резкие скачки.",
    "Проверь полноту истории.",
    "Уточни смысл нулей.",
    "Оцени доступность ёмкостей.",
    "Покажи наиболее занятые секторы.",
    "Проанализируй тренд.",
    "Проверь корректность горизонта.",
    "Чем обусловлена неопределённость?",
    "Оцени прирост спроса.",
    "Проверь пространственные признаки.",
    "Выяви аномальные значения.",
    "Отличи наблюдения от симуляции.",
    "Сравни ошибки моделей.",
    "Можно ли установить отказ?",
    "Проверь доступность топологии.",
    "Найди новые превышения.",
    "Подготовь вывод для инженера.",
)


def main(*, full=False, scenarios=None):
    logging.getLogger("backend.router").setLevel(logging.ERROR)
    model = router.advise
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        body = json.loads(request.content)
        msg = json.loads(body["messages"][1]["content"])
        assert (
            msg["task"] == prompt
            and msg["scenario"] == scenario
            and msg["minutes"] == h
        )
        assert json.loads(msg["documentation"])["source"] == source
        if "Data Analyst" in body["messages"][0]["content"].split(" for mobile")[0]:
            if i % 3 == 0:
                return httpx.Response(
                    429, json={"error": {"message": "upstream provider"}}
                )
            if i % 3 == 1:
                return httpx.Response(
                    200,
                    json={
                        "choices": [
                            {"message": {"content": None}, "finish_reason": "length"}
                        ]
                    },
                )
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": '{"recommendation":"Проверьте интервалы."}'
                        }
                    }
                ]
            },
        )

    def controlled(*args, **kwargs):
        return model(*args, **kwargs, transport=httpx.MockTransport(handler))

    settings = {
        "GIGACHAT_API_KEY": "test-placeholder",
        "GIGACHAT_BASE_URL": "https://foundation-models.api.cloud.ru/v1",
        "GIGACHAT_MODEL": "ai-sage/GigaChat3.5-432B-A28B",
        "GIGACHAT_FALLBACK_MODEL": "ai-sage/GigaChat3-10B-A1.8B",
    }
    total = 0
    with (
        patch.dict(os.environ, settings, clear=False),
        patch.object(router, "advise", controlled),
        patch.object(router.time, "sleep"),
    ):
        app = create_app(database_path=":memory:", execution_mode="csv")
        with TestClient(app) as client:
            available = client.get("/api/scenarios").json()
            assert len(available) == 9
            selected = set(scenarios or (row["id"] for row in available))
            assert selected <= {row["id"] for row in available}
            for row in available:
                scenario = row["id"]
                if scenario not in selected:
                    continue
                for h in (
                    [60]
                    if scenario == "city"
                    else [30, 60]
                    if scenario == "netdata"
                    else [15, 30, 60]
                ):
                    task = TaskCreate(
                        prompt=PROMPTS[0], scenario_id=scenario, horizon_min=h
                    )
                    posted = client.post("/api/tasks", json=task.model_dump())
                    assert posted.status_code == 202
                    key = posted.json()["task_id"]
                    store = app.state.store
                    result = store.get_result(key)
                    source = result["provenance"]["source"]
                    assert result["ml"]["forecast"] and all(
                        result["tests"]["evidence"]["checks"].values()
                    )
                    for i, prompt in enumerate(PROMPTS):
                        payload = TaskCreate(
                            prompt=prompt,
                            scenario_id=scenario,
                            horizon_min=h,
                            use_llm=True,
                        )
                        if full:
                            posted = client.post("/api/tasks", json=payload.model_dump())
                            assert posted.status_code == 202
                            key = posted.json()["task_id"]
                            assert store.get_payload(key)["prompt"] == prompt
                            assert bool(store.get_result(key)["analysis"].get("llm_errors")) == (i % 3 != 2)
                        else:
                            store.save_result(key, "analysis", result["analysis"])
                            assert router.review_task(store, key, payload) == (i % 3 == 2)
                        assert (
                            store.get(key).agent_statuses["llm_ml_engineer"]
                            == "completed"
                        )
                        end = store.get_result(key)
                        for name in ("network", "ml", "tests"):
                            assert result[name] == end[name]
                        total += 1
                    print(scenario, h, total, flush=True)
    print("Controlled calls", calls)
    expected = sum(30 if source == "city" else 60 if source == "netdata" else 90 for source in selected)
    assert len(set(PROMPTS)) == 30 and total == expected


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full", action="store_true", help="Create a task for every prompt")
    parser.add_argument("--scenarios", nargs="+", help="Run only the selected source scenarios")
    args = parser.parse_args()
    main(full=args.full, scenarios=args.scenarios)
