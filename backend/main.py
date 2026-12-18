"""FastAPI application for the Agent Team orchestration API."""

import asyncio
import csv
import logging
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Protocol

from fastapi import BackgroundTasks, FastAPI, HTTPException, status

from backend.csv_pipeline import CsvTaskRunner, read_csv_file
from backend.database import TaskNotFoundError, TaskStore
from backend.lte_data import LTE_FILE, LteTaskRunner, lte_network
from backend.measured import HORIZONS, MeasuredRunner
from backend.orchestrator import AgentServices, TaskOrchestrator, classify_task
from backend.schemas import (
    Scenario,
    TaskCreate,
    TaskResponse,
    TaskResultResponse,
    TaskStatus,
    TestResult,
)
from backend.sources import FILES
from backend.task_tracker import GitVerseTaskTracker

logger = logging.getLogger(__name__)
_REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
_SCENARIOS = (
    Scenario(
        id="normal",
        name="CSV: последний срез",
        description="Последние наблюдения синтетической сети из CSV.",
    ),
    Scenario(
        id="peak",
        name="CSV: максимальный спрос",
        description="Срез синтетического архива с максимальным суммарным спросом.",
    ),
    Scenario(
        id="event",
        name="CSV: событие в архиве",
        description="Срез с отметкой события из синтетического CSV.",
    ),
    Scenario(
        id="station_failure",
        name="CSV: отказ в архиве",
        description="Срез с фактически отмеченным отказом в синтетическом CSV.",
    ),
)
_SCENARIO_IDS = {scenario.id for scenario in _SCENARIOS}


class IssueSource(Protocol):
    def fetch_open_issues(self, repository_url: str) -> list[dict]: ...


def create_app(
    *,
    database_path: str | Path | None = None,
    services: AgentServices | None = None,
    context_root: str | Path = _REPOSITORY_ROOT,
    tracker: GitVerseTaskTracker | None = None,
    repository_url: str | None = None,
    poll_interval_seconds: int | None = None,
    execution_mode: str | None = None,
) -> FastAPI:
    if poll_interval_seconds is None:
        poll_interval_seconds = int(
            os.environ.get("GITVERSE_POLL_INTERVAL_SECONDS", "60")
        )
    if poll_interval_seconds < 15:
        raise ValueError("poll_interval_seconds must be at least 15 seconds")
    db_path = database_path or os.environ.get(
        "AGENT_TEAM_DB_PATH", str(Path.home() / ".agent-team" / "tasks.sqlite3")
    )
    store = TaskStore(db_path)
    mode = execution_mode or ("agents" if services is not None else os.environ.get("AGENT_TEAM_EXECUTION_MODE", "csv"))
    if mode not in {"csv", "agents"}:
        raise ValueError("execution_mode must be csv or agents")
    if mode == "agents" and services is None:
        from backend.services import local_services
        services = local_services(context_root)
    measured_runner = MeasuredRunner(store, Path(context_root))
    csv_runner = CsvTaskRunner(store, Path(context_root))
    lte_runner = LteTaskRunner(store, Path(context_root))
    active_tracker = tracker if tracker is not None else GitVerseTaskTracker.from_environment()
    if mode == "csv":
        active_tracker = None
    tracker_repository = repository_url or os.environ.get("GITVERSE_REPOSITORY_URL")
    if active_tracker is not None and not tracker_repository:
        logger.warning(
            "GitVerse task polling is disabled because GITVERSE_REPOSITORY_URL is unset"
        )
        active_tracker = None
    orchestrator = TaskOrchestrator(
        store,
        services or AgentServices(),
        context_root=context_root,
        tracker=active_tracker,
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None, None]:
        store.initialize()
        poll_task = None
        if active_tracker is not None and tracker_repository:
            poll_task = asyncio.create_task(
                _poll_issues(
                    active_tracker,
                    tracker_repository,
                    store,
                    orchestrator,
                    poll_interval_seconds,
                )
            )
        try:
            yield
        finally:
            if poll_task is not None:
                poll_task.cancel()
                try:
                    await poll_task
                except asyncio.CancelledError:
                    pass

    app = FastAPI(
        title="Agent Team Backend",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.store = store
    app.state.tracker_active = active_tracker is not None

    @app.middleware("http")
    async def json_charset(request, call_next):
        # Windows PowerShell 5.1 otherwise decodes UTF-8 JSON using a legacy code page.
        response = await call_next(request)
        if response.headers.get("content-type") == "application/json":
            response.headers["content-type"] = "application/json; charset=utf-8"
        return response

    @app.get("/api/health")
    def health() -> dict[str, object]:
        return {"status": "ok", "task_tracker_active": app.state.tracker_active, "execution_kind": mode}

    @app.get("/api/scenarios", response_model=list[Scenario])
    def list_scenarios() -> list[Scenario]:
        scenarios = list(_SCENARIOS)
        if mode == "csv" and (Path(context_root) / "real_data" / LTE_FILE).is_file():
            scenarios.extend([
                Scenario(id="lte_latest", name="LTE: последний срез измерений", description="Реальные исторические измерения радиоресурсов. Без симуляции топологии.", synthetic_data=False),
                Scenario(id="lte_stress", name="LTE · полусинтетическая симуляция", description="Пиковый срез Zenodo. Модельные ёмкости и связи, спрос ×2.", synthetic_data=False),
                Scenario(id="lte_peak", name="LTE: максимальная загрузка архива", description="Реальные измерения при максимальной суммарной загрузке секторов.", synthetic_data=False),
            ])
        if mode == "csv":
            for key, name, description in (
                ("netdata","NetData · 4G, будний день","Загрузка PRB. Шаг 30 минут, время суток без календарной даты."),
                ("city","City Cellular Traffic Map","HTTP-трафик в МБ за час. Координаты относительные. Переходы между станциями неизвестны."),
            ):
                if (Path(context_root)/"real_data"/FILES[key][0]).is_file():
                    scenarios.append(Scenario(id=key,name=name,description=description,synthetic_data=False))
        return scenarios

    @app.get("/api/scenarios/{scenario_id}/stations")
    def get_scenario_stations(scenario_id: str) -> dict[str, object]:
        if scenario_id in HORIZONS and scenario_id in {s.id for s in list_scenarios()}:
            from backend.measured import network
            try:
                return network(context_root,scenario_id)
            except (ValueError,OSError) as exc:
                raise HTTPException(status_code=503,detail="Invalid source data") from exc
        if scenario_id in {"lte_latest", "lte_peak", "lte_stress"} and mode == "csv":
            try:
                return lte_network(Path(context_root), scenario_id)
            except (OSError, ValueError, UnicodeError, KeyError, csv.Error) as exc:
                raise HTTPException(status_code=503, detail="LTE measurement data could not be read") from exc
        if scenario_id not in _SCENARIO_IDS:
            raise HTTPException(status_code=404, detail="Scenario not found")
        root = Path(context_root).resolve()
        data_dir = root / "data"
        stations_path = data_dir / "stations.csv"
        if not stations_path.is_file():
            raise HTTPException(
                status_code=503,
                detail="Station data is not available; provide data/stations.csv",
            )
        resolved_stations = stations_path.resolve()
        if (
            data_dir.is_symlink()
            or stations_path.is_symlink()
            or not resolved_stations.is_relative_to(root)
        ):
            raise HTTPException(status_code=503, detail="Station data path is invalid")
        try:
            with resolved_stations.open(encoding="utf-8", newline="") as stream:
                stations = list(csv.DictReader(stream))
        except (OSError, UnicodeDecodeError, csv.Error) as exc:
            raise HTTPException(
                status_code=503, detail="Station data could not be read"
            ) from exc
        links = []
        if (data_dir / "links.csv").exists():
            try:
                links, _ = read_csv_file(data_dir, "links.csv")
            except (OSError, ValueError, UnicodeError, csv.Error) as exc:
                raise HTTPException(status_code=503, detail="Link data could not be read") from exc
        return {"scenario_id": scenario_id, "stations": stations, "links": links}

    @app.post(
        "/api/tasks",
        response_model=TaskResponse,
        status_code=status.HTTP_202_ACCEPTED,
    )
    def create_task(
        payload: TaskCreate, background_tasks: BackgroundTasks
    ) -> TaskResponse:
        from backend.router import unsafe

        if unsafe(payload.prompt):
            raise HTTPException(status_code=422, detail="Удалите ключ доступа из текста задачи")
        if payload.scenario_id not in {scenario.id for scenario in list_scenarios()}:
            raise HTTPException(status_code=422, detail="Unknown scenario_id")
        if payload.scenario_id in HORIZONS and payload.horizon_min not in HORIZONS[payload.scenario_id]:
            raise HTTPException(status_code=422,detail="Недоступный горизонт для этого источника")
        if payload.use_llm and mode != "csv":
            raise HTTPException(status_code=503, detail="LLM unavailable in this configuration")
        task = store.create(payload, classify_task(payload.prompt))
        if task is None:
            raise RuntimeError("Task was not persisted")
        store.save_result(task.task_id, "execution", {"kind": mode})
        runner = lte_runner if payload.scenario_id.startswith("lte_") else csv_runner
        if payload.scenario_id in HORIZONS:
            runner = measured_runner
        background_tasks.add_task(runner.execute if mode == "csv" else orchestrator.execute, task.task_id)
        return store.get(task.task_id)

    @app.get("/api/tasks/{task_id}", response_model=TaskResponse)
    def get_task(task_id: str) -> TaskResponse:
        try:
            return store.get(task_id)
        except TaskNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Task not found") from exc

    @app.post("/api/tasks/{task_id}/agents/{agent}/retry", status_code=202)
    def retry_agent(task_id: str, agent: str, background_tasks: BackgroundTasks) -> TaskResponse:
        from backend.router import ROLES, provider, review_task

        task = get_task(task_id)
        if agent not in dict(ROLES):
            raise HTTPException(status_code=404, detail="Unknown agent")
        if mode != "csv" or task.execution_kind != "csv" or not task.input or not task.input.use_llm:
            raise HTTPException(status_code=409, detail="ИИ не включён для этой задачи")
        data = store.get_result(task_id)
        analysis = data.get("analysis") or {}
        providers = {info["provider"] for info in analysis.get("llm_diagnostics", {}).values()}
        if not providers and "llm_attempts" in analysis:
            providers.add("OpenRouter")  # historical tasks predate provider selection
        if providers and providers != {provider()}:
            raise HTTPException(status_code=409, detail="Провайдер изменился. Создайте новую задачу.")
        if not all(data.get(k) for k in ("analysis", "tests", "ml", "provenance")) or not store.begin_retry(task_id):
            raise HTTPException(status_code=409, detail="Дождитесь завершения расчёта")
        store.update_agent_status(task_id, "llm_" + agent, "pending")
        background_tasks.add_task(review_task,store,task_id,task.input,only=agent)
        return store.get(task_id)

    @app.get("/api/tasks/{task_id}/result", response_model=TaskResultResponse)
    def get_task_result(task_id: str) -> TaskResultResponse:
        try:
            result = store.get_result(task_id)
        except TaskNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Task not found") from exc
        tests = result.get("tests")
        review = None
        if tests is not None:
            verdict = tests.get("review_status")
            summary = tests.get("summary")
            if verdict == "approved":
                try:
                    verified = TestResult.model_validate(tests).approved
                except ValueError:
                    verified = False
                if not verified or store.get(task_id).status != TaskStatus.COMPLETED:
                    verdict = "changes_requested"
                    summary = "Independent approval unavailable"
            review = {
                "status": verdict,
                "summary": summary,
                "issues": tests.get("issues", []),
                "evidence": tests.get("evidence", {}),
            }
        return TaskResultResponse(
            network=result.get("network"),
            execution_kind=result.get("execution", {}).get("kind"),
            provenance=result.get("provenance"),
            history=result.get("history", []),
            analysis=result.get("analysis"),
            diff=(result.get("ml") or {}).get("diff"),
            forecast=(result.get("ml") or {}).get("forecast", []),
            simulation=(tests or {}).get("simulation"),
            review=review,
            metrics=(tests or {}).get("metrics")
            or (result.get("ml") or {}).get("metrics", {}),
        )

    return app


async def _poll_issues(
    tracker: IssueSource,
    repository_url: str,
    store: TaskStore,
    orchestrator: TaskOrchestrator,
    interval_seconds: int,
) -> None:
    semaphore = asyncio.Semaphore(2)
    task_runs: set[asyncio.Task] = set()

    async def run_task(task_id: str) -> None:
        async with semaphore:
            await asyncio.to_thread(orchestrator.execute, task_id)

    while True:
        try:
            task_ids = await asyncio.to_thread(
                _import_open_issues, tracker, repository_url, store
            )
            for task_id in task_ids:
                task = asyncio.create_task(run_task(task_id))
                task_runs.add(task)
                task.add_done_callback(task_runs.discard)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - keep the periodic poller alive
            logger.error("GitVerse polling failed (%s)", type(exc).__name__)
        await asyncio.sleep(interval_seconds)


def _import_open_issues(
    tracker: IssueSource,
    repository_url: str,
    store: TaskStore,
) -> list[str]:
    imported: list[str] = []
    for issue in tracker.fetch_open_issues(repository_url):
        if "pull_request" in issue:
            continue
        issue_id = issue.get("number", issue.get("index"))
        title = issue.get("title")
        body = issue.get("body") or ""
        if type(issue_id) is not int or not isinstance(title, str) or not title.strip():
            raise ValueError("GitVerse returned an issue without a valid ID and title")
        if not isinstance(body, str):
            raise TypeError(f"GitVerse issue {issue_id} has an invalid body")
        prompt = f"{title.strip()}\n\n{body.strip()}".strip()[:10_000]
        payload = TaskCreate(
            prompt=prompt,
            scenario_id="normal",
            repository_url=repository_url,
        )
        task = store.create(
            payload,
            classify_task(prompt),
            external_issue_id=str(issue_id),
        )
        if task is not None:
            imported.append(task.task_id)
    return imported


app = create_app()
