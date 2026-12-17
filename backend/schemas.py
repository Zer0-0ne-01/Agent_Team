"""Typed API and agent contracts for the orchestration backend."""

from datetime import datetime
from enum import StrEnum
from typing import Any, ClassVar

from pydantic import (
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    field_validator,
)


class TaskStatus(StrEnum):
    CREATED = "created"
    FETCHING_REPOSITORY = "fetching_repository"
    ANALYZING = "analyzing"
    DEVELOPING = "developing"
    TESTING = "testing"
    REVIEWING = "reviewing"
    REVISION = "revision"
    COMPLETED = "completed"
    COMPLETED_WITH_WARNINGS = "completed_with_warnings"
    FAILED = "failed"


class TaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    use_llm: StrictBool = False
    prompt: str = Field(min_length=1, max_length=10_000)
    scenario_id: str = Field(min_length=1, max_length=80)
    horizon_min: int = Field(default=15, ge=15, le=60)
    repository_url: AnyHttpUrl | None = None
    branch: str | None = Field(default=None, min_length=1, max_length=255)

    @field_validator("prompt")
    @classmethod
    def validate_prompt(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("prompt must contain non-whitespace characters")
        return normalized

    @field_validator("horizon_min")
    @classmethod
    def validate_horizon(cls, value: int) -> int:
        if value not in {15, 30, 60}:
            raise ValueError("horizon_min must be 15, 30, or 60")
        return value


class TaskClassification(StrEnum):
    ANALYSIS = "analysis"
    DATA_PROCESSING = "data_processing"
    MODEL_IMPROVEMENT = "model_improvement"
    COMPLEX = "complex"


class AnalysisResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str
    relevant_files: list[str] = Field(default_factory=list)
    findings: list[str] = Field(default_factory=list)
    plan: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)


class DataResult(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    summary: str
    dataset_reference: str | None = None
    row_count: int | None = Field(default=None, ge=0)
    data_schema: dict[str, str] = Field(default_factory=dict, alias="schema")
    notes: list[str] = Field(default_factory=list)


class MLResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    summary: str
    changed_files: list[str] = Field(default_factory=list)
    diff: str = ""
    forecast: list[dict[str, Any]] = Field(default_factory=list)
    metrics: dict[str, float | int | str | None] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)
    source_code: str | None = Field(default=None, exclude=True)


class TestResult(BaseModel):
    __test__: ClassVar[bool] = False

    model_config = ConfigDict(extra="forbid")

    passed: bool = Field(strict=True)
    independent: bool = Field(default=False, strict=True)
    review_status: str = Field(
        default="changes_requested",
        pattern="^(approved|changes_requested|rejected)$",
    )
    summary: str
    required_checks: list[str] = Field(default_factory=list)
    checks: dict[str, StrictBool] = Field(default_factory=dict)
    issues: list[str] = Field(default_factory=list)
    metrics: dict[str, float | int | str | None] = Field(default_factory=dict)
    simulation: dict[str, Any] = Field(default_factory=dict)
    evidence: dict[str, Any] = Field(default_factory=dict)

    @property
    def approved(self) -> bool:
        return (
            self.passed
            and self.independent
            and self.review_status == "approved"
            and bool(self.required_checks)
            and all(name.strip() for name in self.required_checks)
            and all(self.checks.values())
            and all(self.checks.get(check) is True for check in self.required_checks)
        )


class Scenario(BaseModel):
    synthetic_data: bool = True
    id: str
    name: str
    description: str


class Task(BaseModel):
    task_id: str
    status: TaskStatus
    agent_statuses: dict[str, str]
    iteration: int
    error: str | None
    classification: TaskClassification
    input: TaskCreate | None = None
    execution_kind: str | None = None
    created_at: datetime
    updated_at: datetime


TaskResponse = Task


class TaskResultResponse(BaseModel):
    network: dict[str, Any] | None = None
    execution_kind: str | None = None
    provenance: dict[str, Any] | None = None
    history: list[dict[str, Any]] = Field(default_factory=list)
    analysis: dict[str, Any] | None = None
    diff: str | None = None
    forecast: list[dict[str, Any]] = Field(default_factory=list)
    simulation: dict[str, Any] | None = None
    review: dict[str, Any] | None = None
    metrics: dict[str, float | int | str | None] = Field(default_factory=dict)
