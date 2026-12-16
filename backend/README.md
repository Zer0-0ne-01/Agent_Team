# Backend

FastAPI service for task intake, SQLite persistence, context search, and bounded
Analyst → Data Engineer → ML Engineer orchestration.

## Run locally

From the repository root, install the backend and ML dependencies, generate
the network dataset, and start the API:

```powershell
python -m pip install -r backend/requirements.txt
python -m pip install -r ml/requirements.txt
python -m backend.synthetic_data --output-dir data --seed 2026 --stations 10 --days 30
python -m uvicorn backend.main:app --reload
```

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

For the default seed `2026` (10 stations, 30 days), the current baseline run
produced:

| Horizon | MAE (Mbps) | Precision | Recall |
|---|---:|---:|---:|
| 15 min | 5.329245 | 0.916667 | 0.916667 |
| 30 min | 7.459311 | 0.833333 | 0.833333 |
| 60 min | 11.664478 | 0.666667 | 0.666667 |

The same generated period reduced overloaded station-minutes by 90% in the
capacity simulator while conserving total demand. The 30- and 60-minute recall
targets are not met; these values are synthetic benchmark results, not evidence
of real-network performance.

## Agent and infrastructure integration

Inject `AgentServices` when creating the app. The ML Engineer callable is
available as `ml.agent.run_ml_engineer`; its training and forecast behavior is
documented in `ml/README.md`. The analyst and data-engineer callables return the
Pydantic contracts in `schemas.py`; the verifier
must run the trusted Sandbox Runner, simulator, and Quality Gate, then return
their evidence as a `TestResult`. The default app has no configured agents and
will mark work as failed rather than report a success-shaped placeholder.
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
Analyst/Reviewer providers, a container-backed Sandbox Runner, and a frontend
are not included in this checkout. Proposed source remains untrusted, and the
API does not claim live-agent execution or approve code by default. Configure
trusted services only after an isolated Runner and independent tests are
available.

GitVerse polling/publishing is implemented but was not verified against an
authenticated live repository. Credentials and a repository label must be
configured by the operator. This integration does not make the missing LLM
agents or Runner available.

## Tests

```powershell
python -m pytest tests
python -m ruff check backend tests
```

The new data, forecast, evaluation, and simulator test bodies were executed
manually in the development environment, and Pyflakes reported no issues in the
changed Python files. The full pytest and Ruff commands were not run there
because pytest/Ruff were not available in the selected interpreter. CI installs
the declared requirements and runs both commands.
