"""Offline tests using the installed SDK with HTTP intercepted before the network."""

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from backend import hybrid, router, sber
from backend.main import create_app
from backend.reviewer import check_transfers, inspect_result
from backend.schemas import TaskCreate

TASK = TaskCreate(prompt="Check load", scenario_id="normal", use_llm=True)


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("AGENT_TEAM_LLM_PROVIDER", "gigachat")
    monkeypatch.setenv("GIGACHAT_CREDENTIALS", "dGVzdA==")
    monkeypatch.setenv("GIGACHAT_SCOPE", "GIGACHAT_API_CORP")
    monkeypatch.delenv("GIGACHAT_ACCESS_TOKEN", raising=False)
    monkeypatch.delenv("GIGACHAT_CA_BUNDLE_FILE", raising=False)
    monkeypatch.setattr(
        sber,
        "time",
        SimpleNamespace(monotonic=sber.time.monotonic, sleep=lambda _: None),
    )
    calls = []
    codes = []
    monkeypatch.setenv("GIGACHAT_MODEL", "GigaChat")
    for role, _ in router.ROLES:
        monkeypatch.delenv(f"GIGACHAT_{role.upper()}_MODEL", raising=False)

    def intercept(self, request):
        if request.url.host == "ngw.devices.sberbank.ru":
            assert b"GIGACHAT_API_CORP" in request.content
            return httpx.Response(
                200, json={"access_token": "fixture-token", "expires_at": 4102444800000}
            )
        assert (
            request.url.host == "api.giga.chat"
            and request.url.path == "/v1/chat/completions"
        )
        assert request.headers["authorization"] == "Bearer fixture-token"
        calls.append(json.loads(request.content)["model"])
        code = codes.pop(0)
        if code == 0:
            raise httpx.ReadTimeout("fixture-token")
        content = json.dumps({"recommendation": "Проверьте данные."})
        finish = "stop"
        if isinstance(code, tuple):
            content, finish = code
            code = 200
        if code != 200:
            return httpx.Response(code, content=b"fixture-token")
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": finish,
                        "message": {
                            "role": "assistant",
                            "content": content,
                        },
                    }
                ],
                "model": calls[-1],
                "created": 1,
                "object": "chat.completion",
                "usage": {
                    "prompt_tokens": 4,
                    "completion_tokens": 2,
                    "total_tokens": 6,
                },
            },
        )

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", intercept)
    yield codes, calls


@pytest.mark.parametrize("code", [400, 401, 403, 429, 500, 503, 0])
def test_error_policy(api, code, caplog):
    codes, calls = api
    codes.extend([code, 200])
    trace = []
    if code in (400, 401, 403):
        with pytest.raises(RuntimeError):
            router.advise("Data Analyst", TASK, "{}", trace=trace)
        assert len(calls) == 1
    else:
        assert (
            router.advise("Data Analyst", TASK, "{}", trace=trace)
            == "Проверьте данные."
        )
        assert len(calls) == 2
    assert len(trace) == len(calls)
    assert "fixture-token" not in str(trace) + caplog.text


def test_isolation(api, monkeypatch):
    codes, calls = api
    codes.extend([200, 403, 200])
    monkeypatch.setenv("GIGACHAT_DATA_ENGINEER_MODEL", "GigaChat-Pro")
    with TestClient(
        create_app(database_path=":memory:", execution_mode="csv")
    ) as client:
        key = client.post("/api/tasks", json=TASK.model_dump()).json()["task_id"]
        url = "/api/tasks/" + key
        task = client.get(url).json()
        result = client.get(url + "/result").json()
        monkeypatch.setenv("AGENT_TEAM_LLM_PROVIDER", "openrouter")
        assert client.post(url + "/agents/data_engineer/retry").status_code == 409
    assert calls == ["GigaChat", "GigaChat-Pro", "GigaChat"]
    assert result["forecast"] and "fixture-token" not in str(result)
    for name, _ in router.ROLES:
        info = result["analysis"]["llm_diagnostics"][name]
        assert (
            info["status"]
            == task["agent_statuses"]["llm_" + name]
            == ("failed" if name == "data_engineer" else "completed")
        )
        assert info["provider"] == "GigaChat" and info["attempts"] == 1


def test_no_fallback(api, monkeypatch):
    monkeypatch.setenv("AGENT_TEAM_LLM_PROVIDER", "openrouter")
    assert router.provider() == "OpenRouter"
    monkeypatch.setenv("AGENT_TEAM_LLM_PROVIDER", "typo")
    with pytest.raises(ValueError):
        router.advise("Data Analyst", TASK, "{}")
    monkeypatch.setenv("AGENT_TEAM_LLM_PROVIDER", "gigachat")
    monkeypatch.delenv("GIGACHAT_CREDENTIALS")
    with pytest.raises(ValueError):
        router.advise("Data Analyst", TASK, "{}")
    assert not api[1]


def test_review_rejects_invalid_transfer():
    values = {"a": 70, "b": 15, "c": 15}
    net = hybrid.topology(values)
    simulation = hybrid.run(
        net, [{"station_id": i, "predicted_load_pct": v} for i, v in values.items()]
    )
    assert check_transfers(net, values, simulation)
    simulation["transfers"][0]["amount_mbps"] = 26
    assert not check_transfers(net, values, simulation)


@pytest.mark.skipif(
    not Path("real_data/Dataset_01_LTE_2100.csv").exists(),
    reason="Requires measured LTE data",
)
@pytest.mark.parametrize("minutes", [15, 30, 60])
def test_stress_review(minutes):
    task = TaskCreate(
        prompt="Check load", scenario_id="lte_stress", horizon_min=minutes
    )
    with TestClient(
        create_app(database_path=":memory:", execution_mode="csv")
    ) as client:
        key = client.post("/api/tasks", json=task.model_dump()).json()["task_id"]
        path = "/api/tasks/" + key
        status = client.get(path).json()
        result = client.get(path + "/result").json()
    assert status["status"] == "completed_with_warnings"
    assert all(
        status["agent_statuses"][role] == "completed" for role in ("reviewer", "runner")
    )
    assert result["review"]["evidence"]["independent"] is False
    assert all(result["review"]["evidence"]["checks"].values())
    assert len(result["forecast"]) == 73
    metrics = result["metrics"]
    data = {
        **result,
        "ml": {"forecast": result["forecast"], "metrics": metrics},
        "tests": {"metrics": metrics, "simulation": result["simulation"]},
    }
    metrics["mae_load_pct"] += 1
    result["history"][0]["load_pct"] = -1
    result["forecast"][0]["forecast_at"] = "invalid"
    checks = inspect_result(data, task)
    assert not any(
        checks[k] for k in ("review_source", "review_metrics", "review_forecast")
    )


def test_token_expiry_and_tls(api, monkeypatch):
    credentials = "dGVzdA=="
    auth, _ = sber.clients(credentials, "GIGACHAT_API_CORP", None)
    original = auth.get_token()
    assert auth.get_token() is original
    original.expires_at = 1
    assert auth.get_token() is not original
    assert auth._settings.ssl_context.check_hostname
    assert auth._settings.ssl_context.verify_mode == sber.ssl.CERT_REQUIRED
    monkeypatch.setenv("GIGACHAT_CA_BUNDLE_FILE", "missing-bundle.pem")
    with pytest.raises(OSError):
        router.advise("Data Analyst", TASK, "{}")
    assert not api[1]


def test_reject_credentials_before_persistence(api):
    with TestClient(
        create_app(database_path=":memory:", execution_mode="csv")
    ) as client:
        response = client.post(
            "/api/tasks", json={**TASK.model_dump(), "prompt": "Check dGVzdA=="}
        )
        assert response.status_code == 422
        assert "dGVzdA==" not in response.text


@pytest.mark.parametrize("code", [400, 401, 403])
def test_openrouter_permanent_failure(monkeypatch, code):
    monkeypatch.setenv("AGENT_TEAM_LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1")
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-placeholder")
    trace = []
    with pytest.raises(RuntimeError):
        router.advise(
            "Data Analyst",
            TASK,
            "{}",
            trace=trace,
            transport=httpx.MockTransport(lambda _: httpx.Response(code)),
        )
    assert len(trace) == 1 and trace[0]["http"] == code


STRESS = TASK.model_copy(update={"scenario_id": "lte_stress", "horizon_min": 15})


def answer(text):
    return json.dumps({"recommendation": text}, ensure_ascii=False)


@pytest.mark.parametrize(
    ("body", "finish", "reason", "rule", "repair"),
    [
        ("{", "stop", "invalid JSON", "json_syntax", True),
        ("{}", "stop", "invalid schema", "recommendation_contract", True),
        (" ", "stop", "empty response", "missing_content", True),
        (
            answer("Check load."),
            "stop",
            "unexpected language",
            "russian_required",
            True,
        ),
        (
            answer("Проверьте missing data."),
            "stop",
            "unexpected language",
            "russian_required",
            True,
        ),
        (
            answer("<b>Проверить данные</b>"),
            "stop",
            "invalid markup",
            "plain_text_required",
            True,
        ),
        ("{", "length", "length", "truncated", True),
        ("", "content_filter", "content filter", "provider_filter", False),
        ("", "other", "unfinished", "finish_reason", False),
        (
            answer("Нагрузка вырастет на 85%."),
            "stop",
            "unsupported numeric claim",
            "unverified_quantity",
            False,
        ),
        (
            answer("Проверьте прогноз на 30 минут."),
            "stop",
            "unsupported numeric claim",
            "unverified_quantity",
            False,
        ),
        (
            answer("Ошибка MAE составила 15."),
            "stop",
            "unsupported numeric claim",
            "unverified_quantity",
            False,
        ),
        (
            answer("Синтетические измерения LTE."),
            "stop",
            "unsupported stress claim",
            "measured_history",
            False,
        ),
        (
            answer("Ключ dGVzdA=="),
            "stop",
            "security violation",
            "credential_match",
            False,
        ),
        (
            "invalid fixture-token",
            "stop",
            "security violation",
            "credential_match",
            False,
        ),
        (
            answer("Ключ fixture-token"),
            "length",
            "security violation",
            "credential_match",
            False,
        ),
        (
            answer("Ключ Bearer abc"),
            "stop",
            "security violation",
            "authorization_header",
            False,
        ),
        (
            answer("Ключ " + "x" * 35),
            "stop",
            "security violation",
            "token_pattern",
            False,
        ),
    ],
)
def test_response_rules(api, body, finish, reason, rule, repair, caplog):
    codes, calls = api
    codes.extend([(body, finish), 200])
    trace = []
    if repair:
        assert (
            router.advise("Data Analyst", STRESS, "{}", trace=trace)
            == "Проверьте данные."
        )
    else:
        with pytest.raises(RuntimeError):
            router.advise("Data Analyst", STRESS, "{}", trace=trace)
    assert len(calls) == 1 + int(repair)
    assert (trace[0]["outcome"], trace[0]["rule"]) == (reason, rule)
    for secret in ("fixture-token", "dGVzdA==", "Bearer abc"):
        assert secret not in str(trace) + caplog.text


@pytest.mark.parametrize("role", [role for _, role in router.ROLES])
@pytest.mark.parametrize(
    "text",
    [
        "Проверьте прогноз на 15 мин.",
        "Сверьте горизонт прогноза: 15 минут.",
        "Проверьте пропуски в измерениях LTE.",
    ],
)
def test_valid_recommendations(api, role, text):
    codes, calls = api
    codes.append(("\x60\x60\x60JSON\n" + answer(text) + "\n\x60\x60\x60", "stop"))
    assert router.advise(role, STRESS, "{}") == text
    assert len(calls) == 1


def test_repair_shares_budget_with_http(api):
    codes, calls = api
    codes.extend([503, ("invalid", "stop"), 200])
    with pytest.raises(RuntimeError):
        router.advise("Data Analyst", STRESS, "{}")
    assert len(calls) == 2


def test_validation_failure_keeps_other_roles(api):
    codes, calls = api
    codes.extend([(answer("Токен fixture-token"), "stop"), 200, 200])
    with TestClient(
        create_app(database_path=":memory:", execution_mode="csv")
    ) as client:
        key = client.post("/api/tasks", json=TASK.model_dump()).json()["task_id"]
        result = client.get("/api/tasks/" + key + "/result").json()
    assert len(calls) == 3 and "fixture-token" not in str(result)
    analysis = result["analysis"]
    assert analysis["llm_errors"] == {"analyst": "security violation"}
    assert analysis["llm_attempts"][0]["rule"] == "credential_match"
    for role in ("data_engineer", "ml_engineer"):
        assert analysis["llm_diagnostics"][role]["status"] == "completed"


def test_spelled_out_metric():
    with pytest.raises(router.Rejection, match="unsupported numeric claim"):
        router.validate_advice(answer("Значение MAE равно пять."), True, 15)
