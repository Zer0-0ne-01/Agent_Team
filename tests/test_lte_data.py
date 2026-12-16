import csv
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.lte_data import load_lte
from backend.main import create_app


def test_lte_measurements_are_computed_without_invented_capacity(tmp_path: Path):
    root = tmp_path / "real_data"
    root.mkdir()
    with (root / "Dataset_01_LTE_2100.csv").open(
        "w", encoding="utf-8", newline=""
    ) as stream:
        writer = csv.writer(stream)
        writer.writerow(["Base station", "Sector", "Timestamp", "4G RB utilization"])
        for step in range(48):
            stamp = f"2023-10-25 {step // 4:02d}:{step % 4 * 15:02d}:00"
            writer.writerow(["Site 1", "1", stamp, step])
            writer.writerow(["Site 2", "1", stamp, 0])
        writer.writerow(["Site 3", "1", "2023-10-25 11:45:00", ""])
    with TestClient(
        create_app(database_path=tmp_path / "tasks.db", context_root=tmp_path)
    ) as client:
        scenarios = client.get("/api/scenarios").json()
        assert any(
            row["id"] == "lte_latest" and row["synthetic_data"] is False
            for row in scenarios
        )
        response = client.post(
            "/api/tasks",
            json={
                "prompt": "Check LTE",
                "scenario_id": "lte_latest",
                "horizon_min": 30,
            },
        )
        assert response.status_code == 202
        task_id = response.json()["task_id"]
        task = client.get(f"/api/tasks/{task_id}").json()
        result = client.get(f"/api/tasks/{task_id}/result").json()
        assert task["status"] == "completed_with_warnings"
        assert result["provenance"]["synthetic_data"] is False
        assert result["provenance"]["timezone"] == "unspecified"
        assert result["provenance"]["missing_measurements"] == 1
        assert result["forecast"][0]["predicted_load_pct"] == 47
        assert result["forecast"][1]["predicted_load_pct"] == 0
        assert result["forecast"][0]["predicted_demand_mbps"] is None
        assert result["forecast"][0]["forecast_at"] == "2023-10-25T12:15:00"
        assert result["simulation"] is None
        assert result["metrics"]["mae_load_pct"] == 1
        assert result["review"]["evidence"]["independent"] is False
        network = client.get("/api/scenarios/lte_latest/stations").json()
        assert network["links"] == []
        assert network["stations"][0]["capacity_mbps"] is None


@pytest.mark.parametrize("bad_value", ["NaN", "-1", "101"])
def test_invalid_lte_measurement_is_rejected(tmp_path, bad_value):
    root = tmp_path / "real_data"
    root.mkdir()
    (root / "Dataset_01_LTE_2100.csv").write_text(
        "Base station,Sector,Timestamp,4G RB utilization\nSite 1,1,2023-10-25 09:30:00,"
        + bad_value
        + "\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="between 0 and 100"):
        load_lte(tmp_path)


def test_duplicate_lte_observation_is_rejected(tmp_path):
    root = tmp_path / "real_data"
    root.mkdir()
    row = "Site 1,1,2023-10-25 09:30:00,0\n"
    (root / "Dataset_01_LTE_2100.csv").write_text(
        "Base station,Sector,Timestamp,4G RB utilization\n" + row + row,
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate"):
        load_lte(tmp_path)
