"""Integration checks against the separately downloaded, unmodified Zenodo CSV."""

from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.lte_data import LTE_FILE
from backend.main import create_app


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
