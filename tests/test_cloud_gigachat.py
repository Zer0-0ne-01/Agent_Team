import json

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import router
from backend.main import create_app
from backend.schemas import TaskCreate

MODEL = "GigaChat/GigaChat-4-708B-A41"
SMALL_MODEL = "ai-sage/GigaChat3-10B-A1.8B"
TASK = TaskCreate(prompt="Проверь ёмкость сети и пропуски измерений", scenario_id="normal")


@pytest.fixture(autouse=True)
def settings(monkeypatch):
    for name in tuple(router.os.environ):
        if name.startswith(("GIGACHAT_", "CLOUD_RU_", "OPENROUTER_")):
            monkeypatch.delenv(name)
    monkeypatch.setenv("GIGACHAT_API_KEY", "cloud-test-placeholder")
    monkeypatch.setattr(router.time, "sleep", lambda seconds: None)


def answer():
    return httpx.Response(200, json={
        "model": MODEL,
        "choices": [{"finish_reason": "stop", "message": {
            "content": '{"recommendation":"Проверьте временные метки."}',
            "reasoning": "DO_NOT_PERSIST",
        }}],
        "usage": {"prompt_tokens": 30, "completion_tokens": 12, "total_tokens": 42},
    })


@pytest.mark.parametrize("role", ["Data Analyst", "Data Engineer", "ML Engineer"])
def test_cloud_endpoint_key_and_russian_payload(role):
    trace = []

    def reply(request):
        assert str(request.url) == "https://foundation-models.api.cloud.ru/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer cloud-test-placeholder"
        body = json.loads(request.content)
        assert body["model"] == MODEL
        assert body["max_tokens"] == 512
        assert body["temperature"] == 0
        assert body["stream"] is False
        assert body["response_format"] == {"type": "json_object"}
        assert "reasoning" not in body
        assert json.loads(body["messages"][1]["content"])["task"] == TASK.prompt
        return answer()

    assert router.advise(role, TASK, "измерения", trace=trace,
                         transport=httpx.MockTransport(reply)) == "Проверьте временные метки."
    assert trace[0]["provider"] == "Cloud.ru"
    assert trace[0]["actual_model"] == MODEL
    assert trace[0]["json"] == "valid"
    assert "cloud-test-placeholder" not in str(trace) and "DO_NOT_PERSIST" not in str(trace)


def test_cloud_gigachat4_disables_reasoning_with_supported_parameter(monkeypatch):
    monkeypatch.setenv("GIGACHAT_MODEL", "GigaChat/GigaChat-4-37B-A3")

    def reply(request):
        body = json.loads(request.content)
        assert body["chat_template_kwargs"] == {"reasoning": False}
        assert "reasoning_effort" not in body and "reasoning" not in body
        return answer()

    router.advise("Data Analyst", TASK, "измерения", transport=httpx.MockTransport(reply))


def test_cloud_account_rate_limit_does_not_switch_models(monkeypatch):
    monkeypatch.setenv("GIGACHAT_FALLBACK_MODEL", SMALL_MODEL)
    trace, waits = [], []
    monkeypatch.setattr(router.time, "sleep", waits.append)

    def reply(request):
        if not trace:
            return httpx.Response(429, headers={"Retry-After": "2"},
                                  json={"error": {"message": "Too many requests"}})
        return answer()

    router.advise("Data Analyst", TASK, "измерения", trace=trace,
                  transport=httpx.MockTransport(reply))
    assert len(trace) == 2 and trace[1]["model"] == MODEL
    assert not trace[1]["fallback"] and waits == [2]


@pytest.mark.parametrize("status", [402, 429])
def test_cloud_quota_does_not_try_fallback(monkeypatch, status):
    monkeypatch.setenv("GIGACHAT_FALLBACK_MODEL", SMALL_MODEL)
    trace = []

    def reply(request):
        return httpx.Response(status, json={"error": {
            "code": "insufficient_quota", "message": "Token budget exceeded",
        }})

    with pytest.raises(RuntimeError):
        router.advise("Data Analyst", TASK, "измерения", trace=trace,
                      transport=httpx.MockTransport(reply))
    assert len(trace) == 1 and trace[0]["limit"] == "quota"
    assert trace[0]["outcome"] == f"HTTP {status}"


def test_cloud_never_uses_old_openrouter_credentials(monkeypatch):
    monkeypatch.delenv("GIGACHAT_API_KEY")
    monkeypatch.setenv("OPENROUTER_API_KEY", "old-key-placeholder")

    def reply(request):
        pytest.fail("A request was made without a Cloud.ru key")

    with pytest.raises(ValueError):
        router.advise("Data Analyst", TASK, "измерения", transport=httpx.MockTransport(reply))


@pytest.mark.parametrize("base", ["https://openrouter.ai/api/v1", "https://example.test/v1"])
def test_cloud_key_is_not_sent_to_another_service(monkeypatch, base):
    monkeypatch.setenv("GIGACHAT_BASE_URL", base)

    def reply(request):
        pytest.fail("The Cloud.ru key was sent to an unapproved endpoint")

    with pytest.raises(ValueError):
        router.advise("Data Analyst", TASK, "измерения", transport=httpx.MockTransport(reply))


def test_cloud_supports_service_specific_key_alias(monkeypatch):
    monkeypatch.delenv("GIGACHAT_API_KEY")
    monkeypatch.setenv("CLOUD_RU_FOUNDATION_MODELS_API_KEY", "cloud-alias-placeholder")

    def reply(request):
        assert request.headers["Authorization"] == "Bearer cloud-alias-placeholder"
        return answer()

    router.advise("Data Analyst", TASK, "измерения", transport=httpx.MockTransport(reply))


def test_cloud_quota_preserves_local_results_and_stops_other_roles(monkeypatch):
    calls = []

    def reply(request):
        calls.append(request)
        return httpx.Response(429, json={"error": {"code": "insufficient_quota"}})

    original = router.advise

    def advise(*args, **kwargs):
        return original(*args, **kwargs, transport=httpx.MockTransport(reply))

    monkeypatch.setattr(router, "advise", advise)
    with TestClient(create_app(database_path=":memory:", execution_mode="csv")) as client:
        posted = client.post("/api/tasks", json={**TASK.model_dump(), "use_llm": True}).json()
        path = "/api/tasks/" + posted["task_id"]
        task = client.get(path).json()
        data = client.get(path + "/result").json()
        assert len(calls) == 1
        assert task["status"] == "completed_with_warnings"
        assert task["agent_statuses"]["llm_analyst"] == "failed"
        assert task["agent_statuses"]["llm_data_engineer"] == "skipped"
        assert task["agent_statuses"]["llm_ml_engineer"] == "skipped"
        assert data["analysis"]["llm_errors"] == {
            "analyst": "quota", "data_engineer": "quota", "ml_engineer": "quota",
        }
        assert len(data["network"]["stations"]) == len(data["forecast"]) == 10
        assert len(data["network"]["links"]) == 15 and data["simulation"]
