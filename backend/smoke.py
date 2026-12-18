"""Explicit opt-in smoke test using only a fixed task and Cloud.ru GigaChat."""

from pathlib import Path

from backend.database import TaskStore
from backend.orchestrator import TaskOrchestrator, classify_task
from backend.schemas import TaskCreate, TaskStatus
from backend.services import local_services


def main():
    root = Path(__file__).resolve().parents[1]
    store = TaskStore(":memory:")
    store.initialize()
    task = TaskCreate(
        prompt="Forecast traffic and check network overloads", scenario_id="normal"
    )
    record = store.create(task, classify_task(task.prompt))
    TaskOrchestrator(
        store, local_services(root, llm=True), context_root=root, max_revisions=0
    ).execute(record.task_id)
    result = store.get(record.task_id)
    print(result.status.value, result.agent_statuses)
    if result.status != TaskStatus.COMPLETED:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
