import json
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import router
from backend.main import create_app
from backend.schemas import TaskCreate

TASK = TaskCreate(
    prompt="Изучи загрузку сети и её динамику", scenario_id="normal", use_llm=True
)
ANSWER = '{"recommendation":"Проверьте временные метки."}'


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-placeholder")
    monkeypatch.setenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    monkeypatch.setenv("OPENROUTER_MODEL", "openrouter/free")
    monkeypatch.setenv("OPENROUTER_FALLBACK_MODEL", router.FLINT)
    monkeypatch.setattr(router.time, "sleep", lambda seconds: None)


def envelope(content, finish="stop"):
    return httpx.Response(
        200,
        json={
            "model": "actual:free",
            "provider": "Example",
            "usage": {
                "completion_tokens": 20,
                "prompt_tokens": 10,
                "total_tokens": 30,
                "completion_tokens_details": {"reasoning_tokens": 6},
            },
            "choices": [
                {
                    "finish_reason": finish,
                    "message": {"content": content, "reasoning": "DO_NOT_PERSIST"},
                }
            ],
        },
    )


@pytest.mark.parametrize(
    ("content", "finish", "expected"),
    [
        (None, "length", "length"),
        (None, "stop", "empty response"),
        ("  ", "stop", "empty response"),
        ('{"recommendation":', "stop", "invalid JSON"),
        ("{}", "stop", "invalid schema"),
        ('{"recommendation":"English only"}', "stop", "unexpected language"),
        ('{"recommendation":"test-placeholder секрет"}', "stop", "unsafe output"),
    ],
)
def test_utf8_and_envelope(content, finish, expected):
    trace = []

    def handler(request):
        message = json.loads(request.content)["messages"][1]["content"]
        assert json.loads(message)["task"] == TASK.prompt
        return envelope(content, finish)

    with pytest.raises(RuntimeError):
        router.advise(
            "Data Analyst",
            TASK,
            "сеть",
            trace=trace,
            transport=httpx.MockTransport(handler),
        )
    assert trace[0]["outcome"] == expected
    assert trace[0]["reasoning_tokens"] == 6
    assert "DO_NOT_PERSIST" not in str(trace) and "test-placeholder" not in str(trace)


def test_daily_stops_chain_and_retry_reuses_calculations(monkeypatch):
    calls = []

    def respond(request):
        calls.append(json.loads(request.content))
        if len(calls) == 1:
            return httpx.Response(
                429,
                json={"error": {"message": "Rate limit exceeded: free-models-per-day"}},
            )
        return envelope(ANSWER)

    original = router.advise

    def advise(*args, **kwargs):
        return original(*args, **kwargs, transport=httpx.MockTransport(respond))

    monkeypatch.setattr(router, "advise", advise)
    with TestClient(
        create_app(database_path=":memory:", execution_mode="csv")
    ) as client:
        task = client.post("/api/tasks", json=TASK.model_dump()).json()
        path = "/api/tasks/" + task["task_id"]
        before = client.get(path + "/result").json()
        assert len(calls) == 1
        assert before["analysis"]["llm_attempts"][0]["limit"] == "daily"
        assert client.get(path).json()["agent_statuses"]["llm_ml_engineer"] == "skipped"
        assert client.post(path + "/agents/bogus/retry").status_code == 404
        assert client.post(path + "/agents/analyst/retry").status_code == 202
        after = client.get(path + "/result").json()
        assert len(calls) == 2
        for key in (
            "network",
            "simulation",
            "forecast",
            "metrics",
            "history",
            "review",
        ):
            assert before[key] == after[key]
        assert after["analysis"]["llm_attempts"][-1]["actual_model"] == "actual:free"
        assert "Проверьте временные метки" in str(after)
        assert "DO_NOT_PERSIST" not in str(after)


def test_retry_after_and_model_override(monkeypatch):
    assert (
        28
        <= router._retry_after(
            format_datetime(datetime.now(UTC) + timedelta(seconds=30))
        )
        <= 31
    )
    monkeypatch.setenv("OPENROUTER_ANALYST_MAX_TOKENS", "2048")
    monkeypatch.setenv("OPENROUTER_ANALYST_MODEL", router.NANO)
    trace = []

    def respond(request):
        data = json.loads(request.content)
        assert data["max_tokens"] == 2048
        if data["model"] == router.NANO:
            return httpx.Response(
                429,
                headers={"Retry-After": "2"},
                json={"error": {"message": "upstream provider"}},
            )
        assert data["reasoning"]["effort"] == "low"
        return envelope(ANSWER)

    assert (
        router.advise(
            "Data Analyst",
            TASK,
            "сеть",
            trace=trace,
            transport=httpx.MockTransport(respond),
        )
        == "Проверьте временные метки."
    )
    assert trace[0]["limit"] == "provider" and trace[0]["retry_after"] == 2
    assert trace[1]["fallback"] and trace[1]["json"] == "valid"


def test_embedded_daily_limit_stops_without_fallback():
    trace = []

    def reply(request):
        return httpx.Response(
            200, json={"error": {"code": 429, "message": "daily quota"}}
        )

    with pytest.raises(router.DailyLimit):
        router.advise(
            "Data Engineer",
            TASK,
            "сеть",
            transport=httpx.MockTransport(reply),
            trace=trace,
        )
    assert len(trace) == 1 and trace[0]["limit"] == "daily"
    assert trace[0]["http"] == 200 and trace[0]["outcome"] == "provider 429"


def test_utf8_response_for_legacy_clients():
    with TestClient(
        create_app(database_path=":memory:", execution_mode="csv")
    ) as client:
        response = client.get("/api/scenarios")
        assert response.headers["content-type"] == "application/json; charset=utf-8"
        assert "максимальный спрос" in response.content.decode("utf-8")


def test_overflow_keeps_local_result(monkeypatch):
    from threading import BoundedSemaphore

    monkeypatch.setattr(router, "_QUEUE", BoundedSemaphore(0))
    with TestClient(create_app(database_path=":memory:", execution_mode="csv")) as c:
        path = (
            "/api/tasks/"
            + c.post("/api/tasks", json=TASK.model_dump()).json()["task_id"]
        )
        assert c.get(path).json()["status"] == "completed_with_warnings"
        result = c.get(path + "/result").json()
        assert result["forecast"] and result["simulation"]
        assert result["analysis"]["llm_errors"]["analyst"] == "queue full"


@pytest.mark.parametrize("fallback", ["", router.FLINT])
def test_temporary_limit_waits_and_retries_with_bounded_attempts(monkeypatch, fallback):
    monkeypatch.setenv("OPENROUTER_FALLBACK_MODEL", fallback)
    waits, trace = [], []
    monkeypatch.setattr(router.time, "sleep", waits.append)

    def reply(request):
        return httpx.Response(
            429,
            headers={"Retry-After": "2"},
            json={"error": {"message": "upstream provider rate limited"}},
        )

    with pytest.raises(RuntimeError):
        router.advise("Data Analyst", TASK, "сеть", trace=trace,
                      transport=httpx.MockTransport(reply))
    assert len(trace) == 2
    assert waits == [2]
    assert trace[1]["fallback"] is bool(fallback)


def test_account_minute_limit_retries_same_route(monkeypatch):
    waits, trace = [], []
    monkeypatch.setattr(router.time, "sleep", waits.append)

    def reply(request):
        if not trace:
            return httpx.Response(429, headers={"Retry-After": "1"}, json={
                "error": {"message": "Rate limit exceeded: free-models-per-minute",
                          "metadata": {"provider_name": "Example"}},
            })
        return envelope(ANSWER)

    assert router.advise("Data Analyst", TASK, "сеть", trace=trace,
                         transport=httpx.MockTransport(reply)) == "Проверьте временные метки."
    assert trace[0]["limit"] == "minute"
    assert trace[1]["model"] == router.NANO
    assert not trace[1]["fallback"]
    assert waits == [1]


def test_retry_preserves_primary_flint_token_budget(monkeypatch):
    monkeypatch.setenv("OPENROUTER_ANALYST_MODEL", router.FLINT)
    monkeypatch.setenv("OPENROUTER_ANALYST_MAX_TOKENS", "512")
    monkeypatch.setenv("OPENROUTER_FALLBACK_MODEL", "")
    trace = []

    def reply(request):
        if not trace:
            raise httpx.ReadTimeout("temporary failure")
        return envelope(ANSWER)

    assert router.advise("Data Analyst", TASK, "сеть", trace=trace,
                         transport=httpx.MockTransport(reply)) == "Проверьте временные метки."
    assert [event["max_tokens"] for event in trace] == [512, 512]
