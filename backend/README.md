# Backend

FastAPI service for task intake, SQLite persistence, context search, and bounded
Analyst → Data Engineer → ML Engineer orchestration.

## Run locally

From the repository root, install the backend and ML dependencies and start the API:

```powershell
python -m pip install -r backend/requirements.txt
python -m pip install -r ml/requirements.txt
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
until `data/stations.csv` is provided.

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

## Tests

```powershell
python -m pytest tests/test_backend.py
python -m ruff check backend tests/test_backend.py
```
