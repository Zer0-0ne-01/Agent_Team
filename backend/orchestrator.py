"""Task classification and bounded multi-agent workflow execution."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from backend.context_search import search_context
from backend.database import TaskStore
from backend.schemas import (
    AnalysisResult,
    DataResult,
    MLResult,
    TaskClassification,
    TaskCreate,
    TaskStatus,
    TestResult,
)
from backend.task_tracker import GitVerseTaskTracker

logger = logging.getLogger(__name__)


class AgentServiceUnavailable(RuntimeError):
    """Raised when an external agent or trusted verification service is missing."""


class WorkflowFailure(RuntimeError):
    """Raised for a known terminal rejection from the review workflow."""

Analyst = Callable[[TaskCreate, list[dict[str, str]]], AnalysisResult]
DataEngineer = Callable[
    [TaskCreate, AnalysisResult, list[dict[str, str]]], DataResult
]
MLEngineer = Callable[
    [TaskCreate, AnalysisResult, DataResult, TestResult | None], MLResult
]
Verifier = Callable[
    [TaskCreate, AnalysisResult, DataResult, MLResult], TestResult
]


@dataclass(frozen=True)
class AgentServices:
    analyst: Analyst | None = None
    data_engineer: DataEngineer | None = None
    ml_engineer: MLEngineer | None = None
    verifier: Verifier | None = None


def classify_task(prompt: str) -> TaskClassification:
    text = prompt.casefold()
    categories = {
        TaskClassification.ANALYSIS: (
            "анализ",
            "аналит",
            "статист",
            "analy",
            "insight",
        ),
        TaskClassification.DATA_PROCESSING: (
            "данн",
            "csv",
            "источник",
            "обработ",
            "очист",
            "data",
            "pipeline",
        ),
        TaskClassification.MODEL_IMPROVEMENT: (
            "модел",
            "прогноз",
            "предик",
            "обуч",
            "forecast",
            "model",
            "train",
        ),
    }
    matches = [
        classification
        for classification, keywords in categories.items()
        if any(keyword in text for keyword in keywords)
    ]
    if len(matches) > 1:
        return TaskClassification.COMPLEX
    if matches:
        return matches[0]
    return TaskClassification.COMPLEX


class TaskOrchestrator:
    def __init__(
        self,
        store: TaskStore,
        services: AgentServices,
        *,
        context_root: str | Path,
        tracker: GitVerseTaskTracker | None = None,
        max_revisions: int = 2,
    ) -> None:
        if not 0 <= max_revisions <= 2:
            raise ValueError("max_revisions must be between 0 and 2")
        self.store = store
        self.services = services
        self.context_root = Path(context_root)
        self.tracker = tracker
        self.max_revisions = max_revisions

    def execute(self, task_id: str) -> None:
        stage = "repository context"
        agent = None
        try:
            task = TaskCreate.model_validate(self.store.get_payload(task_id))
            self.store.update_status(task_id, TaskStatus.FETCHING_REPOSITORY)
            context = search_context(self.context_root, task.prompt)

            stage, agent = "Data Analyst", "analyst"
            self.store.update_status(task_id, TaskStatus.ANALYZING)
            self._agent_status(task_id, agent, "running")
            analysis = self._required(self.services.analyst, stage)(task, context)
            analysis = AnalysisResult.model_validate(analysis)
            self.store.save_result(task_id, "analysis", analysis.model_dump(mode="json"))
            self._agent_status(task_id, agent, "completed")

            stage, agent = "Data Engineer", "data_engineer"
            self.store.update_status(task_id, TaskStatus.DEVELOPING)
            self._agent_status(task_id, agent, "running")
            data = self._required(self.services.data_engineer, stage)(task, analysis, context)
            data = DataResult.model_validate(data)
            self.store.save_result(
                task_id, "data", data.model_dump(mode="json", by_alias=True)
            )
            self._agent_status(task_id, agent, "completed")

            stage, agent = "ML Engineer", "ml_engineer"
            self._agent_status(task_id, agent, "running")
            ml_result = self._required(self.services.ml_engineer, stage)(
                task, analysis, data, None
            )
            ml_result = MLResult.model_validate(ml_result)
            self.store.save_result(task_id, "ml", ml_result.model_dump(mode="json"))
            self._agent_status(task_id, agent, "completed")

            for iteration in range(self.max_revisions + 1):
                stage, agent = "independent Runner and Quality Gate", "runner"
                self.store.update_status(task_id, TaskStatus.TESTING)
                self._agent_status(task_id, agent, "running")
                test_result = self._required(self.services.verifier, stage)(
                    task, analysis, data, ml_result
                )
                test_result = TestResult.model_validate(test_result)
                if test_result.review_status == "approved" and not test_result.approved:
                    test_result.review_status = "changes_requested"
                    test_result.summary = "Independent checks did not confirm approval"
                test_result.evidence.update(
                    independent=test_result.independent,
                    checks=test_result.checks,
                    required_checks=test_result.required_checks,
                )
                self.store.save_result(
                    task_id, "tests", test_result.model_dump(mode="json")
                )
                self._agent_status(task_id, agent, "completed")

                stage, agent = "Reviewer", "reviewer"
                self.store.update_status(task_id, TaskStatus.REVIEWING)
                self._agent_status(task_id, agent, "running")
                self._agent_status(task_id, agent, "completed")
                if test_result.approved:
                    self.store.update_status(task_id, TaskStatus.COMPLETED)
                    self._publish_success(task_id, task, test_result)
                    return

                if test_result.review_status == "rejected":
                    raise WorkflowFailure("Reviewer rejected the result")
                if iteration == self.max_revisions:
                    raise WorkflowFailure(
                        f"Quality Gate did not approve after {iteration} revision(s)"
                    )

                self.store.update_status(task_id, TaskStatus.REVISION)
                stage, agent = "ML Engineer revision", "ml_engineer"
                self._agent_status(task_id, agent, "running")
                self.store.update_iteration(task_id, iteration + 1)
                ml_result = self._required(self.services.ml_engineer, stage)(
                    task, analysis, data, test_result
                )
                ml_result = MLResult.model_validate(ml_result)
                self.store.save_result(task_id, "ml", ml_result.model_dump(mode="json"))
                self._agent_status(task_id, agent, "completed")
        except AgentServiceUnavailable as exc:
            self._mark_failed(task_id, str(exc), agent)
        except WorkflowFailure as exc:
            self._mark_failed(task_id, str(exc), agent)
        except TimeoutError:
            self._mark_failed(task_id, f"{stage} timed out", agent)
        except Exception as exc:  # noqa: BLE001 - persist failures from injected services
            self._mark_failed(
                task_id, f"{stage} failed ({type(exc).__name__})", agent
            )

    def _publish_success(
        self, task_id: str, task: TaskCreate, result: TestResult
    ) -> None:
        if self.tracker is None:
            return
        issue_id = self.store.get_external_issue_id(task_id)
        if issue_id is None or task.repository_url is None:
            return
        try:
            self.tracker.add_comment(
                str(task.repository_url),
                int(issue_id),
                f"Задача {task_id}: проверка завершена успешно. "
                f"{result.summary}\nСтатус: Готово к проверке.",
            )
            self.tracker.mark_ready_for_review(
                str(task.repository_url), int(issue_id)
            )
        except Exception as exc:  # noqa: BLE001 - report task-tracker publication failure
            warning = f"Task tracker publish failed ({type(exc).__name__})"
            self.store.set_warning(task_id, warning)
            logger.error("Task %s: %s", task_id, warning)

    def _mark_failed(self, task_id: str, message: str, agent: str | None) -> None:
        self.store.fail(task_id, message, agent=agent)
        logger.error("Task %s: %s", task_id, message)

    def _agent_status(self, task_id: str, agent: str, status: str) -> None:
        self.store.update_agent_status(task_id, agent, status)

    @staticmethod
    def _required(service: Callable | None, stage: str) -> Callable:
        if service is None:
            raise AgentServiceUnavailable(f"{stage} service is not configured")
        return service
