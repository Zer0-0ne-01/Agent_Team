"""Reproduce baseline forecast and capacity-simulation metrics from CSV data."""

import argparse
import csv
import json
from pathlib import Path
from typing import Any

from backend.forecasting import evaluate_last_value
from backend.simulator import simulate_traffic
from backend.synthetic_data import validate_dataset


def evaluate_dataset(data_dir: str | Path) -> dict[str, Any]:
    """Validate a generated dataset and calculate its baseline evaluation report."""
    root = Path(data_dir)
    paths = {
        "stations": root / "stations.csv",
        "links": root / "links.csv",
        "traffic": root / "traffic.csv",
    }
    errors = validate_dataset(paths["stations"], paths["links"], paths["traffic"])
    if errors:
        raise ValueError("Invalid dataset: " + "; ".join(errors[:10]))

    tables: dict[str, list[dict[str, str]]] = {}
    for name, path in paths.items():
        with path.open(encoding="utf-8", newline="") as stream:
            tables[name] = list(csv.DictReader(stream))
    manifest_path = root / "dataset_manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Dataset manifest is missing or invalid") from exc
    if (
        not isinstance(manifest, dict)
        or not isinstance(manifest.get("generator_version"), str)
        or type(manifest.get("seed")) is not int
        or manifest.get("step_minutes") != 5
    ):
        raise ValueError("Dataset manifest is missing required generation metadata")

    metrics = evaluate_last_value(tables["traffic"], tables["stations"])
    simulation = simulate_traffic(
        tables["traffic"], tables["stations"], tables["links"]
    )
    targets = [
        {
            "horizon_min": item["horizon_min"],
            "precision_target_met": item["precision"] >= 0.80,
            "recall_target_met": item["recall"] >= 0.90,
        }
        for item in metrics
    ]
    simulation["acceptance_targets"] = {
        "overload_reduction_target_met": (
            simulation["overload_reduction_fraction"] is not None
            and simulation["overload_reduction_fraction"] >= 0.30
        ),
        "demand_conserved": simulation["demand_conserved"],
    }
    return {
        "dataset": {
            "generator_version": manifest.get("generator_version"),
            "seed": manifest.get("seed"),
            "station_count": len(tables["stations"]),
            "traffic_rows": len(tables["traffic"]),
            "step_minutes": manifest.get("step_minutes"),
            "test_period": "chronological final 15%; unavailable target rows excluded",
        },
        "model": "last-value-v1",
        "forecast_metrics": metrics,
        "forecast_targets": targets,
        "simulation": simulation,
    }


def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = evaluate_dataset(args.data_dir)
    serialized = json.dumps(
        report, ensure_ascii=False, indent=2, allow_nan=False, sort_keys=True
    )
    if args.output is None:
        print(serialized)
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized + "\n", encoding="utf-8")
        print(f"Evaluation report written to {args.output}")


if __name__ == "__main__":
    _main()
