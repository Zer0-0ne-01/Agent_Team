"""ML Engineer adapter for the backend's Analyst → Engineer → Reviewer flow."""

from __future__ import annotations

import difflib
import json
import os
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import httpx

from backend.schemas import AnalysisResult, DataResult, MLResult, TaskCreate, TestResult
from ml.predict import predict_forecast
from ml.train import train_forecaster

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
ALLOWED_PATCH_FILES = {
    "ml/baseline.py",
    "ml/evaluate.py",
    "ml/features.py",
    "ml/predict.py",
    "ml/train.py",
}
MAX_PATCH_BYTES = 100_000


class MLAgentConfigurationError(RuntimeError):
    """Raised when the optional code-proposal service is misconfigured."""


def _dataset_path(reference: str | None) -> Path:
    root = REPOSITORY_ROOT.resolve()
    if not reference:
        return root / "data" / "traffic.csv"
    candidate = Path(reference)
    if not candidate.is_absolute():
        candidate = root / candidate
    if candidate.is_symlink():
        raise ValueError("dataset_reference must not be a symbolic link")
    resolved = candidate.resolve()
    if not resolved.is_relative_to(root) or not resolved.is_file():
        raise ValueError("dataset_reference must be a file inside the repository")
    return resolved


def _patch_files_from_response(payload: Any) -> tuple[str, dict[str, str]]:
    if not isinstance(payload, dict) or not isinstance(payload.get("summary"), str):
        raise TypeError("LLM patch response must include a string summary")
    files = payload.get("files")
    if not isinstance(files, dict) or len(files) > 5:
        raise ValueError("LLM patch response must include at most five source files")
    total_bytes = 0
    normalized: dict[str, str] = {}
    for path, content in files.items():
        if path not in ALLOWED_PATCH_FILES or not isinstance(content, str):
            raise ValueError(f"LLM proposed a disallowed or invalid file: {path!r}")
        total_bytes += len(content.encode("utf-8"))
        normalized[path] = content
    if total_bytes > MAX_PATCH_BYTES:
        raise ValueError("LLM patch exceeds the configured size limit")
    return payload["summary"].strip(), normalized


def _request_patch(
    *,
    task: TaskCreate,
    analysis: AnalysisResult,
    data: DataResult,
    validation_metrics: dict[str, Any],
    client: httpx.Client | None = None,
) -> tuple[str, dict[str, str]]:
    gigachat_auth_key = os.environ.get("GIGACHAT_AUTH_KEY")
    api_key = os.environ.get("AGENT_TEAM_LLM_API_KEY")
    model = os.environ.get("AGENT_TEAM_LLM_MODEL")
    if gigachat_auth_key:
        model = os.environ.get("GIGACHAT_MODEL", "GigaChat")
        oauth_base_url = os.environ.get(
            "GIGACHAT_OAUTH_BASE_URL",
            "https://ngw.devices.sberbank.ru:9443",
        ).rstrip("/")
        chat_base_url = os.environ.get(
            "GIGACHAT_BASE_URL",
            "https://gigachat.devices.sberbank.ru/api/v1",
        ).rstrip("/")
        scope = os.environ.get("GIGACHAT_SCOPE", "GIGACHAT_API_PERS")
        verify_ssl = os.environ.get("GIGACHAT_VERIFY_SSL", "true").lower() not in {
            "0",
            "false",
            "no",
        }
        prompt = (Path(__file__).with_name("ml_prompt.md")).read_text(encoding="utf-8")
        sources = {
            path: (REPOSITORY_ROOT / path).read_text(encoding="utf-8")
            for path in sorted(ALLOWED_PATCH_FILES)
        }
        request_data = {
            "task": task.prompt,
            "analysis": analysis.model_dump(mode="json"),
            "data_schema": data.data_schema,
            "data_notes": data.notes,
            "validation_metrics_only": validation_metrics,
            "source_files": sources,
        }
        own_client = client is None
        request_client = client or httpx.Client(
            timeout=45.0,
            follow_redirects=False,
            verify=verify_ssl,
        )
        try:
            token_response = request_client.post(
                f"{oauth_base_url}/api/v1/tokens",
                headers={
                    "Authorization": f"Basic {gigachat_auth_key}",
                    "RqUID": os.environ.get("GIGACHAT_RQUID", str(uuid.uuid4())),
                },
                data={"scope": scope},
            )
            token_response.raise_for_status()
            access_token = token_response.json()["access_token"]
            response = request_client.post(
                f"{chat_base_url}/chat/completions",
                headers={"Authorization": f"Bearer {access_token}"},
                json={
                    "model": model,
                    "temperature": 0,
                    "messages": [
                        {"role": "system", "content": prompt},
                        {
                            "role": "user",
                            "content": json.dumps(request_data, ensure_ascii=False),
                        },
                    ],
                },
            )
            response.raise_for_status()
            body = response.json()
            content = body["choices"][0]["message"]["content"]
            return _patch_files_from_response(json.loads(content))
        finally:
            if own_client:
                request_client.close()

    if bool(api_key) != bool(model):
        raise MLAgentConfigurationError(
            "Set both AGENT_TEAM_LLM_API_KEY and AGENT_TEAM_LLM_MODEL, or neither"
        )
    if not api_key or not model:
        raise MLAgentConfigurationError(
            "Set AGENT_TEAM_LLM_API_KEY and AGENT_TEAM_LLM_MODEL to enable code proposals"
        )
    base_url = os.environ.get(
        "AGENT_TEAM_LLM_BASE_URL", "https://api.openai.com/v1"
    ).rstrip("/")
    prompt = (Path(__file__).with_name("ml_prompt.md")).read_text(encoding="utf-8")
    sources = {
        path: (REPOSITORY_ROOT / path).read_text(encoding="utf-8")
        for path in sorted(ALLOWED_PATCH_FILES)
    }
    request_data = {
        "task": task.prompt,
        "analysis": analysis.model_dump(mode="json"),
        "data_schema": data.data_schema,
        "data_notes": data.notes,
        "validation_metrics_only": validation_metrics,
        "source_files": sources,
    }
    own_client = client is None
    request_client = client or httpx.Client(timeout=45.0, follow_redirects=False)
    try:
        response = request_client.post(
            f"{base_url}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            json={
                "model": model,
                "temperature": 0,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": prompt},
                    {
                        "role": "user",
                        "content": json.dumps(request_data, ensure_ascii=False),
                    },
                ],
            },
        )
        response.raise_for_status()
        body = response.json()
        content = body["choices"][0]["message"]["content"]
        return _patch_files_from_response(json.loads(content))
    finally:
        if own_client:
            request_client.close()


def _make_diff(files: dict[str, str]) -> str:
    chunks: list[str] = []
    for path, proposed in sorted(files.items()):
        original = (
            (REPOSITORY_ROOT / path)
            .read_text(encoding="utf-8")
            .splitlines(keepends=True)
        )
        replacement = proposed.splitlines(keepends=True)
        chunks.extend(
            difflib.unified_diff(
                original,
                replacement,
                fromfile=f"a/{path}",
                tofile=f"b/{path}",
            )
        )
    return "".join(chunks)


def run_ml_engineer(
    task: TaskCreate,
    analysis: AnalysisResult,
    data: DataResult,
    feedback: TestResult | None = None,
) -> MLResult:
    """Train/evaluate the forecast and return an optional untrusted code proposal."""
    traffic_path = _dataset_path(data.dataset_reference)
    stations_path = REPOSITORY_ROOT / "data" / "stations.csv"
    with TemporaryDirectory(prefix="agent-team-ml-") as temp_dir:
        artifact = Path(temp_dir) / "network_demand.joblib"
        bundle, metrics = train_forecaster(
            traffic_path,
            stations_path,
            horizon_min=task.horizon_min,
            artifact_path=artifact,
        )
        forecast = predict_forecast(traffic_path, stations_path, artifact)

    summary = (
        f"Прогноз на {task.horizon_min} минут сформирован моделью "
        f"{bundle['selected_model']}; MAE на отложенном тестовом периоде "
        f"{metrics['test']['selected']['mae_mbps']:.2f} Mbps."
    )
    notes = [
        "Финальный тест использован только для отчётной оценки после выбора по validation.",
        "Риск перегрузки определяется как прогноз выше 85% доступной ёмкости.",
    ]
    if feedback is not None:
        notes.append(f"Quality Gate feedback: {feedback.summary}")

    changed_files: list[str] = []
    diff = ""
    source_code = None
    has_gigachat = bool(os.environ.get("GIGACHAT_AUTH_KEY"))
    has_api_key = bool(os.environ.get("AGENT_TEAM_LLM_API_KEY"))
    has_model = bool(os.environ.get("AGENT_TEAM_LLM_MODEL"))
    if has_gigachat and (has_api_key or has_model):
        raise MLAgentConfigurationError(
            "Configure either GIGACHAT_AUTH_KEY or AGENT_TEAM_LLM_* values, not both"
        )
    if not has_gigachat and has_api_key != has_model:
        raise MLAgentConfigurationError(
            "Set both AGENT_TEAM_LLM_API_KEY and AGENT_TEAM_LLM_MODEL, or neither"
        )
    if has_gigachat or (has_api_key and has_model):
        validation_metrics = metrics["validation"]
        if feedback is not None:
            validation_metrics = {
                **validation_metrics,
                "quality_gate_feedback": feedback.summary,
                "required_changes": feedback.issues,
            }
        patch_summary, patches = _request_patch(
            task=task,
            analysis=analysis,
            data=data,
            validation_metrics=validation_metrics,
        )
        changed_files = sorted(patches)
        diff = _make_diff(patches)
        source_code = json.dumps(patches, ensure_ascii=False)
        notes.append(
            f"LLM patch proposal (untrusted, requires Sandbox Runner): {patch_summary}"
        )
    else:
        notes.append(
            "LLM patch generation is disabled: configure AGENT_TEAM_LLM_API_KEY and "
            "AGENT_TEAM_LLM_MODEL. Forecast training and evaluation ran locally."
        )

    return MLResult(
        summary=summary,
        changed_files=changed_files,
        diff=diff,
        forecast=forecast,
        metrics={
            "model_version": bundle["model_version"],
            "horizon_min": bundle["horizon_min"],
            "selected_model": bundle["selected_model"],
            "validation_candidate_mae_mbps": metrics["validation"]["candidate"][
                "mae_mbps"
            ],
            "validation_baseline_mae_mbps": metrics["validation"]["baseline"][
                "mae_mbps"
            ],
            **metrics["test"]["selected"],
            "baseline_test_mae_mbps": metrics["test"]["baseline"]["mae_mbps"],
        },
        notes=notes,
        source_code=source_code,
    )
