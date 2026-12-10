"""GitVerse Issues API integration using the GitVerse Gitea-compatible API."""

import math
import os
import re
from urllib.parse import urlparse

import httpx

_REPOSITORY_PART = re.compile(r"[A-Za-z0-9._-]+")
_READY_LABEL = "Готово к проверке"


class GitVerseTaskTracker:
    def __init__(
        self,
        token: str,
        *,
        api_base_url: str = "https://gitverse.ru/api/v1",
        timeout_seconds: float = 10,
    ) -> None:
        if not token.strip() or "\r" in token or "\n" in token:
            raise ValueError("A GitVerse API token is required")
        if not math.isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be finite and positive")
        parsed_base = urlparse(api_base_url)
        if (
            parsed_base.scheme != "https"
            or parsed_base.hostname not in {"gitverse.ru", "www.gitverse.ru"}
            or parsed_base.username
            or parsed_base.password
            or parsed_base.query
            or parsed_base.fragment
        ):
            raise ValueError("GitVerse API URL must use the official HTTPS host")
        self._token = token
        self._base_url = api_base_url.rstrip("/")
        self._timeout_seconds = timeout_seconds

    @classmethod
    def from_environment(cls) -> "GitVerseTaskTracker | None":
        token = os.environ.get("GITVERSE_TOKEN")
        if not token:
            return None
        return cls(
            token,
            api_base_url=os.environ.get(
                "GITVERSE_API_BASE_URL", "https://gitverse.ru/api/v1"
            ),
        )

    def fetch_open_issues(self, repository_url: str) -> list[dict]:
        owner, repository = self._repository_parts(repository_url)
        response = self._request(
            "GET",
            f"/repos/{owner}/{repository}/issues",
            params={"state": "open", "limit": 50},
        )
        body = response.json()
        if not isinstance(body, list) or not all(isinstance(item, dict) for item in body):
            raise ValueError("GitVerse returned an invalid Issues response")
        return body

    def add_comment(self, repository_url: str, issue_index: int, body: str) -> None:
        owner, repository = self._repository_parts(repository_url)
        self._request(
            "POST",
            f"/repos/{owner}/{repository}/issues/{issue_index}/comments",
            json={"body": body},
        )

    def mark_ready_for_review(self, repository_url: str, issue_index: int) -> None:
        owner, repository = self._repository_parts(repository_url)
        labels = self._request(
            "GET", f"/repos/{owner}/{repository}/labels", params={"limit": 50}
        ).json()
        if not isinstance(labels, list):
            raise TypeError("GitVerse returned an invalid labels response")
        label = next(
            (
                item
                for item in labels
                if isinstance(item, dict) and item.get("name") == _READY_LABEL
            ),
            None,
        )
        if label is None or type(label.get("id")) is not int:
            raise RuntimeError(
                f"Create the '{_READY_LABEL}' label in GitVerse before enabling task sync"
            )
        issue = self._request(
            "GET", f"/repos/{owner}/{repository}/issues/{issue_index}"
        ).json()
        if not isinstance(issue, dict) or not isinstance(issue.get("labels"), list):
            raise TypeError("GitVerse returned an invalid issue labels response")
        label_ids = []
        for current in issue["labels"]:
            if not isinstance(current, dict) or type(current.get("id")) is not int:
                raise ValueError("GitVerse returned an invalid issue label")
            label_ids.append(current["id"])
        if label["id"] not in label_ids:
            label_ids.append(label["id"])
        self._request(
            "PATCH",
            f"/repos/{owner}/{repository}/issues/{issue_index}",
            json={"labels": label_ids},
        )

    def _request(self, method: str, path: str, **kwargs: object) -> httpx.Response:
        with httpx.Client(
            timeout=self._timeout_seconds,
            follow_redirects=False,
            headers={"Authorization": f"token {self._token}"},
        ) as client:
            response = client.request(method, self._base_url + path, **kwargs)
            response.raise_for_status()
            return response

    @staticmethod
    def _repository_parts(repository_url: str) -> tuple[str, str]:
        parsed = urlparse(repository_url)
        parts = [part for part in parsed.path.strip("/").split("/") if part]
        if (
            parsed.scheme != "https"
            or parsed.hostname not in {"gitverse.ru", "www.gitverse.ru"}
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or len(parts) != 2
            or not all(_REPOSITORY_PART.fullmatch(part) for part in parts)
        ):
            raise ValueError("Repository URL must be https://gitverse.ru/<owner>/<repo>")
        return parts[0], parts[1].removesuffix(".git")
