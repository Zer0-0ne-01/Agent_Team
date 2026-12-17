"""Bounded text search over repository source and documentation."""

import os
import re
from pathlib import Path

_TEXT_SUFFIXES = frozenset(
    {".md", ".py", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv"}
)
_IGNORED_DIRS = frozenset(
    {".git", ".venv", "__pycache__", "node_modules", "dist", "build", ".pytest_cache"}
)
_IGNORED_NAMES = frozenset({".env", "secrets.json", "credentials.json"})
_MAX_FILE_BYTES = 256 * 1024
_MAX_FILES_SCANNED = 2000
_MAX_HITS = 12
_MAX_SNIPPET_CHARS = 600
_STOP_WORDS = frozenset(
    {
        "для",
        "или",
        "при",
        "как",
        "про",
        "что",
        "this",
        "that",
        "with",
        "from",
        "into",
        "the",
        "and",
        "for",
    }
)


def search_context(root: str | Path, query: str) -> list[dict[str, str]]:
    """Return bounded text matches without following symlinks or reading secrets."""
    base = Path(root).resolve(strict=True)
    if not base.is_dir():
        raise NotADirectoryError(base)
    terms = [
        term
        for term in re.findall(r"[\w-]+", query.casefold())
        if len(term) >= 3 and term not in _STOP_WORDS
    ]
    if not terms:
        return []

    hits: list[tuple[int, str, str]] = []
    scanned = 0
    def candidates():
        for directory, dirs, names in os.walk(base):
            dirs[:] = sorted(d for d in dirs if d not in _IGNORED_DIRS and not d.startswith("."))
            for name in sorted(names):
                yield Path(directory) / name

    for path in candidates():
        if path.is_symlink() or not path.is_file():
            continue
        name = path.name.casefold()
        if (
            name in _IGNORED_NAMES
            or name.startswith((".env.", "secret", "credential", "id_rsa", "id_ed25519"))
            or path.suffix.casefold() not in _TEXT_SUFFIXES
        ):
            continue
        if path.stat().st_size > _MAX_FILE_BYTES:
            continue
        scanned += 1
        if scanned > _MAX_FILES_SCANNED:
            raise RuntimeError(f"Context search exceeded {_MAX_FILES_SCANNED} files")
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        lowered = content.casefold()
        positions = [lowered.find(term) for term in terms if term in lowered]
        if not positions:
            continue
        match_at = min(positions)
        start = max(0, match_at - _MAX_SNIPPET_CHARS // 3)
        excerpt = " ".join(content[start : start + _MAX_SNIPPET_CHARS].split())
        hits.append(
            (len(positions), path.relative_to(base).as_posix(), excerpt)
        )
    hits.sort(key=lambda hit: (-hit[0], hit[1]))
    return [{"path": path, "excerpt": excerpt} for _, path, excerpt in hits[:_MAX_HITS]]
