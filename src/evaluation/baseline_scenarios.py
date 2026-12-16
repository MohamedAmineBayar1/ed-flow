"""Run baseline ED scenarios and export comparable KPI results.

The script evaluates each named scenario preset from
``simulation.scenarios`` with the same random seed, prints a compact
comparison table, and saves the raw numbers to JSON for later reference.
"""

from __future__ import annotations

from dataclasses import asdict, replace
from pathlib import Path
import json
import sys
from typing import Iterable

PROJECT_SRC = Path(__file__).resolve().parents[1]
if str(PROJECT_SRC) not in sys.path:
    sys.path.insert(0, str(PROJECT_SRC))

from simulation.ed_simulation import run_ed_simulation  # noqa: E402
from simulation.scenarios import NORMAL_LOAD, OVERLOADED, STABLE_SURGE  # noqa: E402


RESULTS_PATH = Path(__file__).resolve().parents[2] / "results" / "baseline_results.json"
SCENARIOS: list[tuple[str, object]] = [
    ("NORMAL_LOAD", NORMAL_LOAD),
    ("STABLE_SURGE", STABLE_SURGE),
    ("OVERLOADED", OVERLOADED),
]
SEED = 7


def _run_scenario(name: str, config) -> dict[str, float]:
    """Run a single scenario with a fixed seed and return serializable results."""

    seeded_config = replace(config, seed=SEED)
    result = run_ed_simulation(config=seeded_config)
    return {
        "scenario": name,
        "config": asdict(seeded_config),
        "summary": dict(result.summary),
        "resource_utilization": dict(result.resource_utilization),
    }


def _format_value(value: float, key: str) -> str:
    if key == "patients_completed":
        return f"{int(value)}"
    if key == "admission_rate" or key.endswith("utilization"):
        return f"{value:.2%}"
    return f"{value:.2f}"


def _build_rows(results: list[dict[str, object]]) -> tuple[list[str], list[list[str]]]:
    summary_keys = list(results[0]["summary"].keys())
    resource_keys = list(results[0]["resource_utilization"].keys())
    header = ["scenario"] + summary_keys + resource_keys

    rows: list[list[str]] = []
    for result in results:
        summary = result["summary"]
        resources = result["resource_utilization"]
        row = [str(result["scenario"])]
        row.extend(_format_value(summary[key], key) for key in summary_keys)
        row.extend(_format_value(resources[key], f"{key}_utilization") for key in resource_keys)
        rows.append(row)

    return header, rows


def _print_table(header: list[str], rows: list[list[str]]) -> None:
    widths = [len(column) for column in header]
    for row in rows:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], len(cell))

    def format_row(values: Iterable[str]) -> str:
        return " | ".join(value.ljust(widths[index]) for index, value in enumerate(values))

    separator = "-+-".join("-" * width for width in widths)
    print(format_row(header))
    print(separator)
    for row in rows:
        print(format_row(row))


def main() -> int:
    """Run all baseline scenarios, print a comparison table, and save JSON."""

    results = [_run_scenario(name, config) for name, config in SCENARIOS]

    header, rows = _build_rows(results)
    _print_table(header, rows)

    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with RESULTS_PATH.open("w", encoding="utf-8") as file_handle:
        json.dump({"seed": SEED, "results": results}, file_handle, indent=2)

    print()
    print(f"Saved baseline results to {RESULTS_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())