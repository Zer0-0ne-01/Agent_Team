"""Naive last-observation baseline for short-horizon station demand."""

from __future__ import annotations

from typing import Any


def predict_last_value(samples: list[dict[str, Any]]) -> list[float]:
    """Use the latest observed demand as the future demand estimate."""
    return [max(0.0, float(sample["baseline"])) for sample in samples]
