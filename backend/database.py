"""SQLite persistence for tasks, stage statuses, and intermediate results."""

import json
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from backend.schemas import TaskClassification, TaskCreate, TaskResponse, TaskStatus


class TaskNotFoundError(LookupError):
    """Raised when a requested task is not present in the store."""


class TaskStore:
    def __init__(self, path: str | Path) -> None:
        self._uri = str(path) == ":memory:"
        self.path = (
            f"file:agent-team-{uuid4().hex}?mode=memory&cache=shared"
            if self._uri
            else str(path)
        )
        self._anchor = (
            sqlite3.connect(self.path, uri=True) if self._uri else None
        )

    @contextmanager
    def _connection(self) -> Generator[sqlite3.Connection, None, None]:
        if not self._uri:
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=5, uri=self._uri)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    task_id TEXT PRIMARY KEY,
                    payload_json TEXT NOT NULL,
                    status TEXT NOT NULL,
                    agent_statuses_json TEXT NOT NULL,
                    iteration INTEGER NOT NULL DEFAULT 0,
                    error TEXT,
                    result_json TEXT NOT NULL DEFAULT '{}',
                    classification TEXT NOT NULL,
                    external_issue_id TEXT UNIQUE,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

    def create(
        self,
        payload: TaskCreate,
        classification: TaskClassification,
        external_issue_id: str | None = None,
    ) -> TaskResponse | None:
        task_id = str(uuid4())
        now = datetime.now(UTC).isoformat()
        agent_statuses = {
            "analyst": "pending",
            "data_engineer": "pending",
            "ml_engineer": "pending",
            "runner": "pending",
            "reviewer": "pending",
        }
        try:
            with self._connection() as connection:
                connection.execute(
                    """
                    INSERT INTO tasks (
                        task_id, payload_json, status, agent_statuses_json,
                        classification, external_issue_id, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        task_id,
                        payload.model_dump_json(),
                        TaskStatus.CREATED.value,
                        json.dumps(agent_statuses),
                        classification.value,
                        external_issue_id,
                        now,
                        now,
                    ),
                )
        except sqlite3.IntegrityError:
            if external_issue_id is None:
                raise
            return None
        return self.get(task_id)

    def get(self, task_id: str) -> TaskResponse:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
        if row is None:
            raise TaskNotFoundError(task_id)
        return self._response(row)

    def get_payload(self, task_id: str) -> dict:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT payload_json FROM tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
        if row is None:
            raise TaskNotFoundError(task_id)
        return json.loads(row["payload_json"])

    def get_result(self, task_id: str) -> dict:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT result_json FROM tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
        if row is None:
            raise TaskNotFoundError(task_id)
        return json.loads(row["result_json"])

    def get_external_issue_id(self, task_id: str) -> str | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT external_issue_id FROM tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
        if row is None:
            raise TaskNotFoundError(task_id)
        return row["external_issue_id"]

    def start_stage(self, task_id: str, status: TaskStatus, **agents: str) -> None:
        """Update task and agent states together to avoid inconsistent polling snapshots."""
        if not set(agents.values()) <= {"pending", "running", "completed", "failed", "skipped"}:
            raise ValueError("Invalid agent status")
        self._update(
            task_id,
            "status = ?, agent_statuses_json = json_patch(agent_statuses_json, ?)",
            (status.value, json.dumps(agents)),
        )

    def update_status(self, task_id: str, status: TaskStatus) -> None:
        self._update(task_id, "status = ?", (status.value,))

    def begin_retry(self, task_id: str) -> bool:
        with self._connection() as connection:
            return connection.execute(
                "UPDATE tasks SET status=?, updated_at=? WHERE task_id=? AND status IN (?,?)",
                (TaskStatus.REVIEWING.value,datetime.now(UTC).isoformat(),task_id,
                 TaskStatus.COMPLETED.value,TaskStatus.COMPLETED_WITH_WARNINGS.value),
            ).rowcount == 1

    def finish_retry(self, task_id: str) -> None:
        self._update(task_id, "status = ?, error = NULL", (TaskStatus.COMPLETED.value,))

    def set_warning(self, task_id: str, message: str) -> None:
        with self._connection() as connection:
            cursor = connection.execute(
                """
                UPDATE tasks SET status = ?, error = ?, updated_at = ?
                WHERE task_id = ?
                """,
                (
                    TaskStatus.COMPLETED_WITH_WARNINGS.value,
                    message[:1000],
                    datetime.now(UTC).isoformat(),
                    task_id,
                ),
            )
        if cursor.rowcount == 0:
            raise TaskNotFoundError(task_id)

    def update_agent_status(self, task_id: str, agent: str, status: str) -> None:
        if status not in {"pending", "running", "completed", "failed", "skipped"}:
            raise ValueError(f"Unsupported agent status: {status}")
        with self._connection() as connection:
            row = connection.execute(
                "SELECT agent_statuses_json FROM tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
            if row is None:
                raise TaskNotFoundError(task_id)
            statuses = json.loads(row["agent_statuses_json"])
            statuses[agent] = status
            connection.execute(
                """
                UPDATE tasks SET agent_statuses_json = ?, updated_at = ?
                WHERE task_id = ?
                """,
                (json.dumps(statuses), datetime.now(UTC).isoformat(), task_id),
            )

    def update_iteration(self, task_id: str, iteration: int) -> None:
        if iteration < 0 or iteration > 2:
            raise ValueError("iteration must be between 0 and 2")
        self._update(task_id, "iteration = ?", (iteration,))

    def save_result(self, task_id: str, key: str, value: dict | list) -> None:
        self.save_results(task_id, {key: value})

    def save_results(self, task_id: str, values: dict) -> None:
        """Publish a coherent snapshot in a single SQLite transaction."""
        with self._connection() as connection:
            row = connection.execute(
                "SELECT result_json FROM tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
            if row is None:
                raise TaskNotFoundError(task_id)
            result = json.loads(row["result_json"])
            result.update(values)
            connection.execute(
                "UPDATE tasks SET result_json = ?, updated_at = ? WHERE task_id = ?",
                (
                    json.dumps(result, ensure_ascii=False, allow_nan=False),
                    datetime.now(UTC).isoformat(),
                    task_id,
                ),
            )

    def fail(self, task_id: str, error: str, *, agent: str | None = None) -> None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT agent_statuses_json FROM tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
            if row is None:
                raise TaskNotFoundError(task_id)
            statuses = json.loads(row["agent_statuses_json"])
            if agent:
                statuses[agent] = "failed"
            connection.execute(
                """
                UPDATE tasks
                SET status = ?, error = ?, agent_statuses_json = ?, updated_at = ?
                WHERE task_id = ?
                """,
                (
                    TaskStatus.FAILED.value,
                    error[:1000],
                    json.dumps(statuses),
                    datetime.now(UTC).isoformat(),
                    task_id,
                ),
            )

    def _update(self, task_id: str, clause: str, values: tuple) -> None:
        with self._connection() as connection:
            cursor = connection.execute(
                f"UPDATE tasks SET {clause}, updated_at = ? WHERE task_id = ?",
                (*values, datetime.now(UTC).isoformat(), task_id),
            )
        if cursor.rowcount == 0:
            raise TaskNotFoundError(task_id)

    @staticmethod
    def _response(row: sqlite3.Row) -> TaskResponse:
        return TaskResponse(
            task_id=row["task_id"],
            input=TaskCreate.model_validate_json(row["payload_json"]),
            execution_kind=json.loads(row["result_json"]).get("execution", {}).get("kind"),
            status=TaskStatus(row["status"]),
            agent_statuses=json.loads(row["agent_statuses_json"]),
            iteration=row["iteration"],
            error=row["error"],
            classification=TaskClassification(row["classification"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )
