# Backend

FastAPI service for task intake, SQLite persistence, context search, and bounded
Analyst → Data Engineer → ML Engineer orchestration.

## Run locally

From the repository root, install the backend and ML dependencies, generate
an optional network dataset, and start the API:

```powershell
python -m pip install -r backend/requirements.txt
python -m pip install -r ml/requirements.txt
python -m uvicorn backend.main:app --reload
```

The repository already includes synthetic CSV data. Regeneration is optional and replaces those files.

The default database is `~/.agent-team/tasks.sqlite3`; override it with
`AGENT_TEAM_DB_PATH`. `GET /api/health` reports service and tracker availability.

The backend exposes these endpoints:

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/tasks` | Create a task and queue orchestration; returns HTTP 202 |
| `GET` | `/api/tasks/{task_id}` | Read task state, agent states, iteration, and errors |
| `GET` | `/api/tasks/{task_id}/result` | Read available analysis, diff, forecast, simulation, review, and metrics |
| `GET` | `/api/scenarios` | List built-in scenarios |
| `GET` | `/api/scenarios/{scenario_id}/stations` | Read `data/stations.csv` for a scenario |
| `GET` | `/api/health` | Check API availability |

Task horizons are 15, 30, or 60 minutes. The station endpoint returns HTTP 503
until `data/stations.csv` exists. To regenerate data with custom dimensions:

```powershell
python -m backend.synthetic_data --output-dir data --seed 2026 --stations 10 --days 30
```

The generator writes `stations.csv`, `links.csv`, `traffic.csv`, and a manifest
with the generator version, seed, and schema; it validates the schemas and row
values before reporting success. Its seed and defaults are stable.
`python -m backend.synthetic_data --help` lists the available options.
The station endpoint returns HTTP 503 until `data/stations.csv` is generated.

## Forecasting and simulation core

`backend.forecasting.forecast_last_value` implements the baseline for 15, 30,
and 60 minute horizons. It forecasts from each station's latest available
observation and reports the 85% warning threshold separately from overload.
`evaluate_last_value` reports MAE, precision, and recall on the chronological
final 15% only; it does not tune the baseline on that period.

`backend.simulator.simulate_step` redistributes only excess demand over declared
directed links, limits transfers by link capacity, and leaves the configured
reserve at receiving stations. `simulate_traffic` compares before/after on the
same observations and reports overload station-minutes, unmet demand, and
demand conservation. This is a simplified capacity model, not a radio-network
or real-network control system.

Reproduce the forecast and simulation report after generating the dataset:

```powershell
python -m backend.evaluate --data-dir data --output reports/baseline.json
```

The report records generator version and seed, MAE/precision/recall at each
horizon, whether the stated forecast targets were met, simulation deltas, and
unmet demand. It evaluates only the chronological final 15%; targets during
station outages are excluded from forecast classification metrics.

Metrics depend on the selected CSV version, observation slice and horizon. The evaluator matches the operational latest-available predictor during outages. Historical benchmark numbers from a different generated dataset should not be substituted for measured task results.

## Default data pipeline

No provider keys are needed. POST /api/tasks reads and validates the three CSV files, selects the latest snapshot (normal), maximum total demand (peak), an event-tagged snapshot (event), or an observed outage (station_failure). Forecasting uses only observations at or before that snapshot. The last-value baseline is evaluated on the chronological final 15% of that history. A forecast is held constant during the selected horizon for capacity simulation; this assumption is returned in provenance.

Tasks and results persist input, execution_kind, history, provenance and an immutable station/link snapshot. File hashes identify the exact input bytes. Replacing source CSV changes new calculations while existing results retain their original network. Internal conservation/transfer checks are calculated from the result; independent is false and reviewer is skipped. Code proposals and patches are not fabricated. Missing, malformed, duplicate or nonconsecutive network observations fail the task.

CSV work is limited to two concurrent calculations. The source schema uses 5-minute timestamped demand observations; true zero demand is valid. The existing GET stations endpoint now includes links. CSV mode does not start GitVerse polling.

## Real LTE observations

From the repository root:

```powershell
python -m backend.lte_data --download
python -m uvicorn backend.main:app --reload
```

The downloader retrieves Dataset_01.zip from the fixed Zenodo record, verifies its published MD5 (cba4e8c2887c0d9382c6a63736fe5ad5), extracts only Dataset_01_LTE_2100.csv and refuses to overwrite an existing file. real_data/ is excluded from Git. Existing copies can be placed at real_data/Dataset_01_LTE_2100.csv. Restart the server after downloading to refresh the frontend scenario list.

Scenarios lte_latest and lte_peak appear when the source exists. They use 4G RB utilization in percent. Missing measurements are counted and omitted; zero remains valid. The last-value forecast and MAE/risk precision/recall are evaluated against exact time pairs in the chronological final 15% (no interpolation over missing observations). No demand in Mbps, physical capacity, geographic coordinates or links are invented; simulation is explicitly unavailable. Source timestamps have no timezone: naive ISO values and timezone=unspecified preserve the source clock in the frontend.

Source: Lehoczký, P.; Turcsány, M.; Krajčovičová, L.; Zatroch, F.; Kajan, M.; Galinski, M. [Performance Management Counters from Live 5G, 4G and 2G Radio Access Network](https://doi.org/10.5281/zenodo.17815388), CC BY 4.0. Related [Data Descriptor](https://doi.org/10.1038/s41597-026-07723-0). The complete citation accompanies exported reports. These are historical anonymized observations, not live operator telemetry.

## Agent and infrastructure integration

Inject `AgentServices` when creating the app. The ML Engineer callable is
available as `ml.agent.run_ml_engineer`; its training and forecast behavior is
documented in `ml/README.md`. The analyst and data-engineer callables return the
Pydantic contracts in `schemas.py`; the verifier
must run the trusted Sandbox Runner, simulator, and Quality Gate, then return
their evidence as a `TestResult`. The default app executes the CSV pipeline described below. An explicitly injected
AgentServices instance, or AGENT_TEAM_EXECUTION_MODE=agents, selects the existing
orchestrator. Without explicit injection, agents mode uses backend.services for CSV validation, last-value forecasting and numeric verification. Incomplete injected services fail closed.
Candidate code is excluded from stored/API results and is only passed to the
trusted verifier in memory.
Agent adapters must enforce their own network/request timeouts; raised
`TimeoutError`s are persisted as failed task states.

The orchestrator allows at most two ML revisions. It marks a task `completed`
only when the independent verifier approves and every declared required check
is explicitly true. A failing check, missing verifier, or exhausted revision
budget leaves the task failed.

To enable automatic GitVerse issue polling, provide `GITVERSE_TOKEN` and
`GITVERSE_REPOSITORY_URL` (for example `https://gitverse.ru/owner/repository`).
Polling runs every 60 seconds by default; configure it with
`GITVERSE_POLL_INTERVAL_SECONDS` (minimum 15). The official GitVerse HTTPS API
is used with redirects disabled. Create the `Готово к проверке` repository
label before enabling publishing.
Successful runs add a comment and apply that label; tracker failures are reported
as `completed_with_warnings`. Tokens are read only from the process environment.
Live GitVerse API/authentication could not be verified in this environment
(the unauthenticated API returned HTTP 429 and no token was configured); verify
the configured repository once credentials are available before enabling polling.

This MVP API is intended for a trusted local/demo environment; it does not
provide user authentication or authorization and must not be exposed publicly.
The ML Engineer adapter can request optional LLM code proposals when configured;
Analyst/Reviewer providers, a container-backed Sandbox Runner, are not included in this checkout. The React frontend is in frontend/. Proposed source remains untrusted, and the
API does not claim live-agent execution or approve code by default. Configure
trusted services only after an isolated Runner and independent tests are
available.

GitVerse polling/publishing is implemented but was not verified against an
authenticated live repository. Credentials and a repository label must be
configured by the operator. Use python -m tools.model_probe --env-file .env for an explicit Cloud.ru GigaChat check. Configuration is documented in ../docs/GIGACHAT.md. The local verifier accepts numeric forecasts only. It cannot sandbox generated code.

## Tests

```powershell
python -m pytest tests
python -m ruff check backend tests
```

The complete tests/ml suite, Ruff, frontend component suite and TypeScript/Vite build were executed locally. Browser acceptance and measured source details are recorded in frontend/docs/data-acceptance.md.
