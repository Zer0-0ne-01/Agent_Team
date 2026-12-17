from __future__ import annotations

import json

import httpx
import pytest

from backend.schemas import AnalysisResult, DataResult, TaskCreate
from ml.agent import (
    MLAgentConfigurationError,
    _patch_files_from_response,
    _request_patch,
    run_ml_engineer,
)
from ml.tests.test_forecasting import _write_dataset


def test_llm_patch_contract_rejects_files_outside_ml_allowlist():
    with pytest.raises(ValueError, match="disallowed"):
        _patch_files_from_response(
            {"summary": "change CI", "files": {".github/workflows/ci.yml": "unsafe"}}
        )


def test_llm_patch_request_sends_only_validation_metrics_and_no_dataset_rows(
    monkeypatch,
):
    monkeypatch.setenv("AGENT_TEAM_LLM_API_KEY", "test-key")
    monkeypatch.setenv("AGENT_TEAM_LLM_MODEL", "test-model")
    sent = {}

    def handle(request):
        sent["body"] = json.loads(request.content)
        sent["authorization"] = request.headers["Authorization"]
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {"summary": "No safe change", "files": {}}
                            )
                        }
                    }
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        summary, files = _request_patch(
            task=TaskCreate(prompt="forecast", scenario_id="normal"),
            analysis=AnalysisResult(summary="Check lag features"),
            data=DataResult(summary="traffic", schema={"demand_mbps": "float"}),
            validation_metrics={"candidate_mae_mbps": 4.2},
            client=client,
        )

    body = sent["body"]
    user_message = body["messages"][1]["content"]
    assert sent["authorization"] == "Bearer test-key"
    assert body["model"] == "test-model"
    assert summary == "No safe change"
    assert files == {}
    assert "validation_metrics_only" in user_message
    assert "source_files" in user_message
    assert "2026-01-01T00:00:00Z" not in user_message


def test_gigachat_patch_request_uses_oauth_and_chat(monkeypatch):
    monkeypatch.setenv("GIGACHAT_AUTH_KEY", "test-key")
    monkeypatch.setenv("GIGACHAT_MODEL", "GigaChat-Test")
    sent = {}

    def handle(request):
        if request.url.path == "/api/v1/tokens":
            sent["token_authorization"] = request.headers["Authorization"]
            sent["scope"] = request.content
            return httpx.Response(200, json={"access_token": "test-access-token"})
        sent["chat_authorization"] = request.headers["Authorization"]
        sent["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {"summary": "No safe change", "files": {}}
                            )
                        }
                    }
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        summary, files = _request_patch(
            task=TaskCreate(prompt="forecast", scenario_id="normal"),
            analysis=AnalysisResult(summary="Check lag features"),
            data=DataResult(summary="traffic", schema={"demand_mbps": "float"}),
            validation_metrics={"candidate_mae_mbps": 4.2},
            client=client,
        )

    assert sent["token_authorization"] == "Basic test-key"
    assert sent["chat_authorization"] == "Bearer test-access-token"
    assert sent["body"]["model"] == "GigaChat-Test"
    assert summary == "No safe change"
    assert files == {}


def test_llm_patch_requires_both_configuration_values(monkeypatch):
    monkeypatch.setenv("AGENT_TEAM_LLM_API_KEY", "test-key")
    monkeypatch.delenv("AGENT_TEAM_LLM_MODEL", raising=False)
    with pytest.raises(MLAgentConfigurationError, match="both"):
        _request_patch(
            task=TaskCreate(prompt="forecast", scenario_id="normal"),
            analysis=AnalysisResult(summary="analysis"),
            data=DataResult(summary="data"),
            validation_metrics={},
        )


def test_backend_callable_returns_forecast_without_claiming_unconfigured_llm(
    tmp_path, monkeypatch
):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    _traffic, _stations = _write_dataset(data_dir)
    monkeypatch.setattr("ml.agent.REPOSITORY_ROOT", tmp_path)
    monkeypatch.delenv("AGENT_TEAM_LLM_API_KEY", raising=False)
    monkeypatch.delenv("AGENT_TEAM_LLM_MODEL", raising=False)

    result = run_ml_engineer(
        TaskCreate(prompt="forecast demand", scenario_id="peak", horizon_min=15),
        AnalysisResult(summary="Use recent demand history"),
        DataResult(
            summary="Synthetic traffic dataset",
            dataset_reference="data/traffic.csv",
            schema={"demand_mbps": "float"},
        ),
    )

    assert result.forecast
    assert result.metrics["horizon_min"] == 15
    assert result.changed_files == []
    assert any("LLM patch generation is disabled" in note for note in result.notes)
