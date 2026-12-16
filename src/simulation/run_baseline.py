"""Run the ED simulation and report key KPIs for the 8-phase patient cycle."""

from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path
import sys
from statistics import fmean, stdev

PROJECT_SRC = Path(__file__).resolve().parents[1]
if str(PROJECT_SRC) not in sys.path:
    sys.path.insert(0, str(PROJECT_SRC))

from simulation.ed_simulation import run_ed_simulation  # noqa: E402
from simulation.scenarios import (  # noqa: E402
    BASELINE_REAL,
    BUSY_STABLE,
    BUSY_STABLE_V2,
    BED_CONSTRAINED,
    OVERLOADED,
    NORMAL_LOAD,
    STABLE_SURGE,
)
from agents.triage_agent import (  # noqa: E402
    RuleBasedAdaptiveTriagePolicy,
    StaticTriagePolicy,
)


def _format_minutes(value: float) -> str:
    return f"{value:.2f} min"


def _format_count(value: float) -> str:
    return f"{value:.2f}"


def _print_severity_table(title: str, values_by_severity: dict[int, float]) -> None:
    print(title)
    print("Severity | Value")
    print("---------|-----------")
    for severity in range(1, 6):
        print(f"{severity:^8} | {_format_minutes(values_by_severity[severity])}")


def _print_severity_pct_table(
    title: str, values_by_severity: dict[int, float]
) -> None:
    print(title)
    print("Severity | Value")
    print("---------|-----------")
    for severity in range(1, 6):
        print(f"{severity:^8} | {values_by_severity[severity]:.1%}")


def _print_severity_stats_table(
    title: str, values_by_severity: dict[int, tuple[float, float]]
) -> None:
    print(title)
    print("Severity | Mean     | Std Dev")
    print("---------|----------|---------")
    for severity in range(1, 6):
        mean_value, std_dev = values_by_severity[severity]
        print(
            f"{severity:^8} | {_format_minutes(mean_value):<8} | {_format_minutes(std_dev)}"
        )


def _mean_and_std(values: list[float]) -> tuple[float, float]:
    if not values:
        return 0.0, 0.0
    if len(values) == 1:
        return values[0], 0.0
    return fmean(values), stdev(values)


def _aggregate_severity_metric(
    summaries: list[dict[str, float | dict[int, float]]],
    metric_name: str,
) -> dict[int, tuple[float, float]]:
    aggregated: dict[int, tuple[float, float]] = {}
    for severity in range(1, 6):
        values = [summary[metric_name][severity] for summary in summaries]  # type: ignore[index]
        aggregated[severity] = _mean_and_std(values)
    return aggregated


def _print_aggregate_summary(
    summaries: list[dict[str, float | dict[int, float]]],
    num_seeds: int,
) -> None:
    scalar_metrics = [
        "patients_completed",
        "mean_time_to_triage",
        "mean_length_of_stay",
        "mean_time_to_first_medical_contact",
        "mean_registration_duration",
        "mean_triage_duration",
        "delay_compliance_rate",
        "max_queue_length",
        "sauv_patient_count",
        "box_patient_count",
        "desk_patient_count",
        "uhd_patient_count",
        "usr_patient_count",
    ]

    print(f"Runs: {num_seeds}")
    print("Simulation summary (mean +/- std)")
    print("-----------------------------------------")
    for metric_name in scalar_metrics:
        values = [float(summary[metric_name]) for summary in summaries]
        mean_value, std_dev = _mean_and_std(values)
        label = metric_name.replace("_", " ").title()
        if metric_name in ("patients_completed", "sauv_patient_count",
                           "box_patient_count", "desk_patient_count",
                           "uhd_patient_count", "usr_patient_count"):
            print(f"{label}: {mean_value:.0f} +/- {std_dev:.0f}")
        elif metric_name == "max_queue_length":
            print(f"{label}: {_format_count(mean_value)} +/- {_format_count(std_dev)}")
        elif metric_name == "delay_compliance_rate":
            print(f"{label}: {mean_value:.2%} +/- {std_dev:.2%}")
        else:
            print(f"{label}: {_format_minutes(mean_value)} +/- {_format_minutes(std_dev)}")

    print()
    _print_severity_stats_table(
        "Mean time to triage by severity",
        _aggregate_severity_metric(summaries, "mean_time_to_triage_by_severity"),
    )
    print()
    _print_severity_stats_table(
        "Mean length of stay by severity",
        _aggregate_severity_metric(summaries, "mean_length_of_stay_by_severity"),
    )


def _print_resource_utilization_summary(results: list) -> None:
    print()
    print("Resource utilization (mean +/- std)")
    print("-----------------------------------")
    resource_names = list(results[0].resource_utilization)
    for resource_name in resource_names:
        values = [result.resource_utilization[resource_name] for result in results]
        mean_value, std_dev = _mean_and_std(values)
        print(
            f"{resource_name.replace('_', ' ').title()}: {mean_value:.2%} +/- {std_dev:.2%}"
        )


def _build_parser() -> argparse.ArgumentParser:
    """Create the command-line parser for the baseline runner."""

    parser = argparse.ArgumentParser(description="Run the ED simulation.")
    parser.add_argument(
        "--policy",
        choices=("static", "adaptive"),
        default="static",
        help="Select the triage policy used before bed queueing.",
    )
    parser.add_argument(
        "--scenario",
        choices=(
            "baseline_real",
            "normal",
            "surge",
            "busy_stable",
            "busy_stable_v2",
            "bed_constrained",
            "overloaded",
        ),
        default="baseline_real",
        help="Select the simulation scenario preset.",
    )
    parser.add_argument(
        "--num-seeds",
        type=int,
        default=1,
        help="Run the simulation multiple times with different RNG seeds and report aggregate statistics.",
    )
    return parser


def _build_triage_policy(policy_name: str):
    """Instantiate the requested triage policy implementation."""

    if policy_name == "adaptive":
        return RuleBasedAdaptiveTriagePolicy()
    return StaticTriagePolicy()


def _build_scenario(scenario_name: str):
    """Return the SimulationConfig preset selected on the command line."""

    if scenario_name == "baseline_real":
        return BASELINE_REAL
    if scenario_name == "surge":
        return STABLE_SURGE
    if scenario_name == "busy_stable":
        return BUSY_STABLE
    if scenario_name == "busy_stable_v2":
        return BUSY_STABLE_V2
    if scenario_name == "bed_constrained":
        return BED_CONSTRAINED
    if scenario_name == "overloaded":
        return OVERLOADED
    return NORMAL_LOAD


def main() -> int:
    """Run the ED simulation and print the key outputs."""

    parser = _build_parser()
    args = parser.parse_args()
    triage_policy = _build_triage_policy(args.policy)
    config = _build_scenario(args.scenario)

    if args.num_seeds < 1:
        parser.error("--num-seeds must be at least 1")

    print(
        "Scenario config: "
        f"arrival_rate_per_hour={config.arrival_rate_per_hour}, "
        f"triage_nurse_capacity={config.triage_nurse_capacity}, "
        f"box_capacity={config.box_capacity}, "
        f"sauv_capacity={config.sauv_capacity}, "
        f"desk_capacity={config.desk_capacity}"
    )

    print(f"Triage policy: {args.policy}")
    print(f"Scenario: {args.scenario}")
    if args.num_seeds == 1:
        result = run_ed_simulation(config=config, triage_policy=triage_policy)

        print("Simulation summary")
        print("------------------")
        for metric_name, metric_value in result.summary.items():
            if isinstance(metric_value, dict):
                continue
            label = metric_name.replace("_", " ").title()
            if metric_name in ("patients_completed", "sauv_patient_count",
                               "box_patient_count", "desk_patient_count",
                               "uhd_patient_count", "usr_patient_count"):
                print(f"{label}: {int(metric_value)}")
            elif metric_name == "max_queue_length":
                print(f"{label}: {int(metric_value)}")
            elif metric_name == "delay_compliance_rate":
                print(f"{label}: {metric_value:.2%}")
            else:
                print(f"{label}: {_format_minutes(metric_value)}")

        print()
        _print_severity_table(
            "Mean time to triage by severity",
            result.summary["mean_time_to_triage_by_severity"],
        )
        print()
        _print_severity_table(
            "Mean length of stay by severity",
            result.summary["mean_length_of_stay_by_severity"],
        )
        print()
        _print_severity_pct_table(
            "Delay compliance by severity (gravity code)",
            result.summary["delay_compliance_by_severity"],
        )

        print()
        print("Resource utilization")
        print("--------------------")
        for resource_name, utilization in result.resource_utilization.items():
            print(f"{resource_name.replace('_', ' ').title()}: {utilization:.2%}")
    else:
        results = []
        base_seed = config.seed if config.seed is not None else 7
        for seed_offset in range(args.num_seeds):
            seeded_config = replace(config, seed=base_seed + seed_offset)
            results.append(run_ed_simulation(config=seeded_config, triage_policy=triage_policy))

        _print_aggregate_summary([result.summary for result in results], args.num_seeds)
        _print_resource_utilization_summary(results)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
