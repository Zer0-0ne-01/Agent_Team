"""Integration checks against the separately downloaded, unmodified Zenodo CSV."""

from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.lte_data import LTE_FILE
from backend.main import create_app


@pytest.mark.skipif(
    not (Path("real_data") / LTE_FILE).is_file(), reason="Requires real LTE archive"
)
def test_real_lte_without_gigachat(monkeypatch):
    monkeypatch.delenv("GIGACHAT_API_KEY", raising=False)
    monkeypatch.delenv("CLOUD_RU_FOUNDATION_MODELS_API_KEY", raising=False)
    with TestClient(
        create_app(database_path=":memory:", execution_mode="csv")
    ) as client:
        response = client.post(
            "/api/tasks",
            json={
                "prompt": "Check measured load",
                "scenario_id": "lte_latest",
                "use_llm": True,
            },
        )
        path = "/api/tasks/" + response.json()["task_id"]
        task = client.get(path).json()
        result = client.get(path + "/result").json()
        assert task["status"] == "completed_with_warnings"
        assert "ИИ-рекомендации недоступны" in task["error"]
        assert task["agent_statuses"]["llm_analyst"] == "failed"
        assert result["provenance"]["verified_source"]
        assert len(result["forecast"]) == 73 and result["metrics"]["sample_count"] > 0
        assert result["simulation"] is None and result["review"]["status"] == "computed"
        assert result["analysis"]["llm_attempts"] == []


@pytest.mark.skipif(
    not (Path("real_data") / LTE_FILE).is_file(),
    reason="Run python -m backend.lte_data --download",
)
@pytest.mark.parametrize("scenario", ["lte_latest", "lte_peak"])
@pytest.mark.parametrize("minutes", [15, 30, 60])
def test_real_forecast(scenario, minutes):
    with TestClient(
        create_app(database_path=":memory:", execution_mode="csv")
    ) as client:
        response = client.post(
            "/api/tasks",
            json={
                "prompt": "LTE forecast",
                "scenario_id": scenario,
                "horizon_min": minutes,
            },
        )
        assert response.status_code == 202
        url = "/api/tasks/" + response.json()["task_id"]
        assert client.get(url).json()["status"] == "completed_with_warnings"
        result = client.get(url + "/result").json()
        source = result["provenance"]
        assert source["verified_source"] and not source["synthetic_data"]
        assert source["valid_measurements"] == 134429
        assert source["evaluation"]["end"] == source["observation_at"]
        assert result["simulation"] is None and not result["network"]["links"]
        assert len(result["forecast"]) == 73
        for point in result["forecast"]:
            assert point["predicted_demand_mbps"] is None
            assert 0 <= point["predicted_load_pct"] <= 100
            assert datetime.fromisoformat(
                point["forecast_at"]
            ) == datetime.fromisoformat(source["observation_at"]) + timedelta(
                minutes=minutes
            )
