import subprocess
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.router import advise
from backend.schemas import MLResult, TaskCreate, TestResult
from backend.services import local_services
from start_site import check_task_contract

TASK = TaskCreate(prompt="Forecast traffic", scenario_id="normal")


def test_launcher_detects_previous_contract():
    schema = create_app(database_path=":memory:").openapi()
    check_task_contract(schema)
    del schema["components"]["schemas"]["TaskCreate"]["properties"]["use_llm"]
    with pytest.raises(SystemExit, match="use_llm"):
        check_task_contract(schema)


@pytest.mark.parametrize(
    "extra", [{"use_llm": "true"}, {"use_llm": 1}, {"unexpected": False}]
)
def test_post_rejects_non_boolean_and_unknown_options(extra):
    with TestClient(create_app(database_path=":memory:")) as client:
        response = client.post(
            "/api/tasks",
            json={
                "prompt": "LTE",
                "scenario_id": "lte_latest",
                "horizon_min": 15,
                **extra,
            },
        )
        assert response.status_code == 422
        assert response.json()["detail"][0]["loc"] == ["body", next(iter(extra))]


@pytest.mark.parametrize("fail", [True, False])
def test_site_llm_context(monkeypatch, fail):
    seen = []

    def fake(role, task, context, previous, *, trace):
        seen.append((role, previous))
        assert "last-value" in context
        if fail and len(seen) == 2:
            raise RuntimeError("unavailable")
        return "response " + role

    monkeypatch.setenv("GIGACHAT_API_KEY", "test-placeholder")
    monkeypatch.setattr("backend.router.advise", fake)
    with TestClient(
        create_app(database_path=":memory:", execution_mode="csv")
    ) as client:
        response = client.post(
            "/api/tasks", json={**TASK.model_dump(), "use_llm": True}
        )
        url = "/api/tasks/" + response.json()["task_id"]
        record = client.get(url).json()
        assert seen[:2] == [
            ("Data Analyst", ""),
            ("Data Engineer", "response Data Analyst"),
        ]
        if fail:
            assert record["status"] == "completed_with_warnings" and len(seen) == 3
            assert seen[2] == ("ML Engineer", "response Data Analyst")
            assert record["agent_statuses"]["llm_data_engineer"] == "failed"
            assert record["agent_statuses"]["llm_ml_engineer"] == "completed"
            assert "GigaChat" in record["error"]
        else:
            assert seen[2] == ("ML Engineer", "response Data Engineer")
            assert record["agent_statuses"]["llm_ml_engineer"] == "completed"
        result = client.get(url + "/result").json()
        assert result["review"]["status"] == "computed"


def test_agents_and_reopen(tmp_path):
    db = tmp_path / "сеть 1.sqlite3"
    with TestClient(create_app(database_path=db, execution_mode="agents")) as client:
        response = client.post("/api/tasks", json=TASK.model_dump())
        path = "/api/tasks/" + response.json()["task_id"]
        assert client.get(path).json()["status"] == "completed"
        result = client.get(path + "/result").json()
        assert result["review"]["status"] == "approved"
        assert result["review"]["evidence"]["checks"]["unmet"]
        assert result["metrics"]["rmse_mbps"] >= result["metrics"]["mae_mbps"]
    with TestClient(create_app(database_path=db)) as client:
        assert client.get(path + "/result").json() == result


def test_reject_code_and_timeout(monkeypatch):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("runner", 30)

    monkeypatch.setattr(subprocess, "run", timeout)
    verify = local_services(Path.cwd()).verifier
    with pytest.raises(ValueError):
        verify(TASK, None, None, MLResult(summary="proposal", source_code="untrusted"))
    with pytest.raises(TimeoutError):
        verify(TASK, None, MLResult(summary="digest"), MLResult(summary="test"))


def test_gate_veto():
    assert not TestResult(
        passed=True,
        independent=True,
        summary="conflict",
        review_status="approved",
        required_checks=["unit"],
        checks={"unit": True, "simulation": False},
    ).approved


@pytest.mark.parametrize("failure", ["invalid", "timeout", "429", "paid"])
def test_router_errors(failure, monkeypatch):
    monkeypatch.setenv("GIGACHAT_BASE_URL", "https://foundation-models.api.cloud.ru/v1")
    monkeypatch.setenv(
        "GIGACHAT_MODEL", "ai-sage/GigaChat3.5-432B-A28B" if failure != "paid" else "other"
    )
    monkeypatch.setenv("GIGACHAT_API_KEY", "test-placeholder")
    monkeypatch.setenv("GIGACHAT_FALLBACK_MODEL", "ai-sage/GigaChat3-10B-A1.8B")
    calls = []

    def handler(request):
        calls.append(1)
        if failure == "timeout":
            raise httpx.ReadTimeout("timeout")
        if failure == "429":
            return httpx.Response(429)
        return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

    with pytest.raises((RuntimeError, ValueError)):
        advise("Analyst", TASK, "docs", transport=httpx.MockTransport(handler))
    assert len(calls) == {"paid": 0}.get(failure, 2)


@pytest.mark.parametrize("role", ["Data Analyst", "Data Engineer", "ML Engineer"])
@pytest.mark.parametrize(
    "failure", ["length", "invalid schema", "HTTP 503", "HTTP 429", "ReadTimeout"]
)
def test_gigachat_model_failover(monkeypatch, role, failure):
    import json

    monkeypatch.setenv("GIGACHAT_BASE_URL", "https://foundation-models.api.cloud.ru/v1")
    monkeypatch.setenv("GIGACHAT_MODEL", "ai-sage/GigaChat3.5-432B-A28B")
    monkeypatch.setenv("GIGACHAT_API_KEY", "test-placeholder")
    monkeypatch.setenv("GIGACHAT_FALLBACK_MODEL", "ai-sage/GigaChat3-10B-A1.8B")
    models = []
    trace = []

    def reply(request):
        models.append(json.loads(request.content)["model"])
        if len(models) == 1:
            if failure == "ReadTimeout":
                raise httpx.ReadTimeout("timeout")
            if failure.startswith("HTTP"):
                return httpx.Response(int(failure[-3:]), headers={"Retry-After": "1"})
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {"finish_reason": "length" if failure == "length" else "stop", "message": {"content": "{}"}}
                    ]
                },
            )
        content = [{"type": "text", "text": '{"recommendation":"Проверьте время"}'}]
        return httpx.Response(
            200, json={"choices": [{"message": {"content": content}}]}
        )

    assert (
        advise(role, TASK, "context", transport=httpx.MockTransport(reply), trace=trace)
        == "Проверьте время"
    )
    assert all(model.startswith("ai-sage/GigaChat") for model in models)
    assert (models[0] == models[1]) == (failure == "HTTP 429")
    assert [item["outcome"] for item in trace] == [failure, "validated"]
    assert "test-placeholder" not in str(trace)


def test_missing_key_preserves_local_result(monkeypatch):
    monkeypatch.delenv("GIGACHAT_API_KEY", raising=False)
    with TestClient(
        create_app(database_path=":memory:", execution_mode="csv")
    ) as client:
        response = client.post(
            "/api/tasks", json={**TASK.model_dump(), "use_llm": True}
        )
        assert response.status_code == 202
        url = "/api/tasks/" + response.json()["task_id"]
        record = client.get(url).json()
        result = client.get(url + "/result").json()
        assert record["status"] == "completed_with_warnings"
        assert "configuration" in record["error"]
        assert result["forecast"] and result["metrics"] and result["simulation"]
        assert result["analysis"]["llm_attempts"] == []
        assert not any("GigaChat" in f for f in result["analysis"]["findings"])
