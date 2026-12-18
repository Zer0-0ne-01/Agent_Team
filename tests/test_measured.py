from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.measured import FILES, spatial
from backend.sources import verify
from ml.onset import counts, evaluate_onsets


def test_distance_is_only_a_feature():
    y = np.array([[9.0, 1.0, 2.0, 3.0, 100.0], [8.0, np.nan, np.nan, np.nan, 2.0]])
    feature = spatial(y, [(0, 0), (0, 0), (2, 0), (3, 0), (100, 0)])
    assert feature[0, 0] == 2 and np.isnan(feature[1, 0])


def test_onset_excludes_existing_overload():
    y = np.array([[90], [95], [70], [89], [70], [90]], dtype=float)
    parts = [(np.array([i]), np.array([0])) for i in (0, 2, 4)]
    result = evaluate_onsets(y[:, :, None], y, 1, parts)
    assert result["train_events"] == 0
    assert result["test"]["hits"] == 1
    assert counts(np.array([False]), np.array([False]))["recall"] is None


def test_corruption_and_bad_horizon(tmp_path):
    root = tmp_path / "real_data"
    root.mkdir()
    path = root / FILES["city"][0]
    path.write_bytes(b"broken")
    with pytest.raises(ValueError):
        verify(path, "city")
    with TestClient(
        create_app(database_path=":memory:", context_root=tmp_path)
    ) as client:
        data = {"scenario_id": "city", "prompt": "bytes"}
        assert client.post("/api/tasks", json=data).status_code == 422
        r = client.post("/api/tasks", json={**data, "horizon_min": 60})
        url = "/api/tasks/" + r.json()["task_id"]
        assert client.get(url).json()["status"] == "failed"
        assert not client.get(url + "/result").json()["forecast"]


@pytest.mark.parametrize(
    ("key", "horizon"), [("city", 60), ("netdata", 30), ("netdata", 60)]
)
def test_measured_api(key, horizon):
    if not (Path("real_data") / FILES[key][0]).is_file():
        pytest.skip("Requires python -m backend.sources city netdata")
    with TestClient(
        create_app(database_path=":memory:", execution_mode="csv")
    ) as client:
        payload = {"prompt": "forecast", "scenario_id": key, "horizon_min": horizon}
        assert (
            client.post("/api/tasks", json={**payload, "horizon_min": 15}).status_code
            == 422
        )
        r = client.post("/api/tasks", json=payload)
        url = "/api/tasks/" + r.json()["task_id"]
        assert client.get(url).json()["status"] == "completed_with_warnings"
        result = client.get(url + "/result").json()
        assert (
            result["network"]
            == client.get("/api/scenarios/" + key + "/stations").json()
        )
        assert not result["network"]["links"] and result["simulation"] is None
        assert (
            result["provenance"]["verified_source"]
            and not result["provenance"]["synthetic_data"]
        )
        assert all(result["review"]["evidence"]["checks"].values())
        assert len(result["forecast"]) == 60
        for point in result["forecast"]:
            assert (point["predicted_volume_mb"] is None) == (key == "netdata")
            assert (point["predicted_load_pct"] is None) == (key == "city")
            assert point["predicted_demand_mbps"] is None
