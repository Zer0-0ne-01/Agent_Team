import subprocess
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.router import advise
from backend.schemas import MLResult, TaskCreate, TestResult
from backend.services import local_services

TASK = TaskCreate(prompt="Forecast traffic", scenario_id="normal")


@pytest.mark.parametrize("fail", [True, False])
def test_site_llm_context(monkeypatch, fail):
    seen = []

    def fake(role, task, context, previous):
        seen.append((role, previous))
        assert "last-value" in context
        if fail and len(seen) == 2:
            raise RuntimeError("unavailable")
        return "response " + role

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-placeholder")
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
            assert record["status"] == "failed" and len(seen) == 2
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
    monkeypatch.setenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    monkeypatch.setenv(
        "OPENROUTER_MODEL", "openrouter/free" if failure != "paid" else "other"
    )
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-placeholder")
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
    assert len(calls) == {"paid": 0, "429": 1}.get(failure, 2)
