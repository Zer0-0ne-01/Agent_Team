"""Explicit live checks. No credentials, raw responses or prompts in output."""

import argparse
import os

from backend.router import ROLES, model_for, provider
from backend.sber import request_advice


def smoke():
    role = ROLES[0][1]
    model = model_for(role)
    if not model:
        raise SystemExit("Invalid GigaChat model")
    trace = []
    try:
        request_advice(
            role,
            {
                "model": model,
                "max_tokens": 128,
                "messages": [
                    {
                        "role": "user",
                        "content": 'Предложи одну проверку данных на русском. Верни только JSON {"recommendation":"..."}.',
                    }
                ],
            },
            trace,
            False,
            retry=False,
        )
    except Exception:  # noqa: BLE001 - do not expose SDK exceptions
        raise SystemExit(
            trace[-1]["outcome"] if trace else "Check credentials, SDK and CA bundle"
        ) from None
    print(trace[0])


def stress():
    from fastapi.testclient import TestClient

    from backend.main import create_app

    with TestClient(
        create_app(database_path=":memory:", execution_mode="csv")
    ) as client:
        response = client.post(
            "/api/tasks",
            json={
                "scenario_id": "lte_stress",
                "horizon_min": 15,
                "prompt": "Проверьте прогноз LTE, данные и ограничения переносов в модели.",
                "use_llm": True,
            },
        )
        url = "/api/tasks/" + response.raise_for_status().json()["task_id"]
        task = client.get(url).raise_for_status().json()
        result = client.get(url + "/result").raise_for_status().json()
    print(task["status"], task["agent_statuses"])
    diagnostics = (result.get("analysis") or {}).get("llm_diagnostics", {})
    print(diagnostics)
    print((result.get("simulation") or {}).get("comparison"))
    checks = ((result.get("review") or {}).get("evidence") or {}).get("checks", {})
    if not (
        task["status"].startswith("completed")
        and checks
        and all(checks.values())
        and all(
            task["agent_statuses"].get(k) == "completed" for k in ("runner", "reviewer")
        )
        and all(diagnostics.get(k, {}).get("status") == "completed" for k, _ in ROLES)
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["smoke", "stress"])
    args = parser.parse_args()
    if provider() != "GigaChat" or not os.getenv("GIGACHAT_CREDENTIALS"):
        raise SystemExit(
            "Set AGENT_TEAM_LLM_PROVIDER=gigachat and GIGACHAT_CREDENTIALS"
        )
    (smoke if args.mode == "smoke" else stress)()
