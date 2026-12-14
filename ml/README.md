# Network demand forecasting

This package is Dalerzhon Musabekov's AI ML Engineer component. It forecasts
future station demand from the repository's synthetic traffic history and emits
records consumed by the simulator and backend API.

## Run

From the repository root:

```powershell
python -m pip install -r backend/requirements.txt
python -m pip install -r ml/requirements.txt
python -m ml.train --horizon 15
python -c "from ml.predict import predict_forecast; print(predict_forecast('data/traffic.csv', 'data/stations.csv', 'artifacts/network_demand.joblib'))"
```

Training writes the model to `artifacts/network_demand.joblib` and measured
validation/test results to `artifacts/metrics.json`. The artifact is generated
locally and is not committed to the repository.

The mandatory horizon is 15 minutes; 30 and 60 minutes are supported. The
last-value baseline is always measured. A histogram gradient boosting model is
selected only when its validation MAE is lower than the baseline. The final
test period is not used for model selection. Splits are chronological and
purged by the forecast horizon.

`event_flag` is treated as an observation at the current forecast timestamp.
The upstream `events.csv` connector is not present on `main` yet, so the model
does not claim to use future event-calendar information.

`ml.agent.run_ml_engineer` implements the backend agent callable. It uses the
bundled synthetic data unless `DataResult.dataset_reference` points to a file
inside this repository. Optional LLM code proposals require
`AGENT_TEAM_LLM_API_KEY` and `AGENT_TEAM_LLM_MODEL`; the prompt and payload omit
raw traffic rows and final test metrics. Proposed source is untrusted and must
be passed to the independent Sandbox Runner and Quality Gate before acceptance.

The output forecast contract is:

```json
{
  "station_id": "BS_01",
  "forecast_at": "2026-01-31T00:15:00Z",
  "horizon_min": 15,
  "predicted_demand_mbps": 480.5,
  "predicted_load_pct": 96.1,
  "risk": true,
  "model_version": "1.0.0"
}
```

Risk is a warning above 85% of station capacity; it is not an instruction to
change the live network.
