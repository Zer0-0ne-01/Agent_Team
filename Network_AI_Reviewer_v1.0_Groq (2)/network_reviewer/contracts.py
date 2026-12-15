from dataclasses import dataclass, field, asdict
from typing import Literal
import hashlib

Severity = Literal["critical", "high", "medium", "low"]
Status = Literal["approved", "changes_requested", "rejected"]
# Frozen catalog: no Developer-supplied list may weaken mandatory checks.
MANDATORY = (
    "missing_values", "duplicates", "units", "time_sort", "no_time_leakage",
    "baseline", "forecast_15", "forecast_30", "forecast_60", "peak",
    "event", "station_failure", "no_reserve", "demand_conservation",
    "capacity_and_links",
)

def patch_digest(diff: str) -> str:
    return hashlib.sha256(diff.encode("utf-8")).hexdigest()

@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    file: str
    detail: str
    elapsed_ms: float = 0

@dataclass(frozen=True)
class RunnerReport:
    run_id: str
    diff_sha256: str
    execution: Literal["isolated", "trusted_demo", "not_run"]
    exit_code: int
    checks: tuple[Check, ...]
    metrics: dict = field(default_factory=dict)
    artifacts: tuple[str, ...] = ()
    # Set only by a trusted Runner adapter, never by Developer/LLM.
    actual_run: bool = False

@dataclass(frozen=True)
class Issue:
    file: str
    severity: Severity
    description: str

@dataclass
class ReviewResult:
    status: Status
    issues: list[Issue]
    required_changes: list[str]
    evidence: dict

    def to_dict(self):
        return asdict(self)
