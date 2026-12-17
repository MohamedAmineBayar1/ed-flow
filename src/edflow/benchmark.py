"""Reproducible paired benchmark runner for ED Flow."""

from __future__ import annotations

import argparse
import concurrent.futures
import csv
import dataclasses
import hashlib
import json
import math
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from statistics import fmean

from edflow.agents.policy import AgentPolicy
from edflow.params import EDConfig
from edflow.policy.fixed import FixedRulesPolicy
from edflow.scenarios import SCENARIOS
from edflow.sim import run_simulation

TUNING_SEEDS = range(1, 21)
REPORTING_SEEDS = range(101, 131)
_T = (0, 12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262,
      2.228, 2.201, 2.179, 2.160, 2.145, 2.131, 2.120, 2.110, 2.101, 2.093,
      2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045,
      2.042, 2.040, 2.037, 2.035, 2.032, 2.030, 2.028, 2.026, 2.024, 2.023, 2.021)
_BASE_METRICS = ("door_to_triage_mean", "door_to_doctor_mean", "within_target_critical",
                 "los_admitted_mean", "los_discharged_mean", "boarding_mean", "lwbs_rate", "n_censored", "n_unseen")
_UNITS = ("SAUV", "BOX", "FAST_TRACK", "OBS", "UHCD", "USR", "REG", "TRIAGE", "DOCTORS")


def ci95(values: list[float]) -> tuple[float, float] | None:
    """Return sample mean and two-sided 95% Student-t half-width."""
    n = len(values)
    if n < 2:
        return None
    mean = fmean(values)
    variance = sum((v - mean) ** 2 for v in values) / (n - 1)
    critical = _T[n - 1] if n - 1 <= 40 else 1.96
    return mean, critical * math.sqrt(variance / n)


def _metrics(result) -> dict[str, float | None]:
    metrics = result.metrics
    flat = {key: metrics.get(key) for key in _BASE_METRICS}
    for key in ("door_to_doctor_by_level", "within_target_by_level"):
        flat.update({f"{key}.{level}": value for level, value in metrics[key].items()})
    flat.update({f"occupancy.{unit}": metrics["occupancy"].get(unit) for unit in _UNITS})
    return flat


def run_pair(scenario_key: str, seed: int, cfg: EDConfig) -> dict:
    """Run fixed and agent policies against matching seeded arrivals."""
    scenario = SCENARIOS[scenario_key]
    fixed = run_simulation(cfg, scenario, FixedRulesPolicy(cfg), seed, days=cfg.sim.days)
    agents = run_simulation(cfg, scenario, AgentPolicy(cfg), seed, days=cfg.sim.days)
    def sequence(result):
        return [(r.patient.arrival, r.patient.level.value) for r in result.records]
    return {
        "fixed": _metrics(fixed), "agents": _metrics(agents),
        "n_patients": {"fixed": fixed.metrics["n_patients"], "agents": agents.metrics["n_patients"]},
        "arrival_sequences": {"fixed": sequence(fixed), "agents": sequence(agents)},
    }


def _worker(scenario_key: str, seed: int, policy_name: str, cfg: EDConfig) -> dict:
    days = cfg.sim.days
    policy = FixedRulesPolicy(cfg) if policy_name == "fixed" else AgentPolicy(cfg)
    result = run_simulation(cfg, SCENARIOS[scenario_key], policy, seed, days=days)
    return {"scenario": scenario_key, "seed": seed, "policy": policy_name,
            "metrics": _metrics(result), "n_patients": result.metrics["n_patients"]}


def _clean(value):
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_clean(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _git_info() -> tuple[str | None, bool]:
    try:
        commit = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = None
    try:
        dirty = bool(subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True, check=True).stdout.strip())
    except (OSError, subprocess.CalledProcessError):
        dirty = False
    return commit, dirty


def _seed_set(seeds: list[int]) -> str:
    values = set(seeds)
    if values == set(TUNING_SEEDS):
        return "tuning"
    if values == set(REPORTING_SEEDS):
        return "reporting"
    return "custom"


def run_benchmark(scenario_keys, seeds, cfg: EDConfig, out_dir: Path, workers: int = os.cpu_count()) -> dict:
    commit, dirty = _git_info()  # provenance of the code that actually runs, taken before any work starts
    scenarios, seed_values = sorted(scenario_keys), sorted(seeds)
    unknown = set(scenarios) - SCENARIOS.keys()
    if unknown:
        raise ValueError(f"unknown scenarios: {', '.join(sorted(unknown))}")
    tasks = [(scenario, seed, policy) for scenario in scenarios for seed in seed_values for policy in ("fixed", "agents")]
    if workers == 1:
        runs = [_worker(s, seed, policy, cfg) for s, seed, policy in tasks]
    else:
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(_worker, s, seed, policy, cfg): (s, seed, policy) for s, seed, policy in tasks}
            runs = [f.result() for f in concurrent.futures.as_completed(futures)]
    runs.sort(key=lambda r: (r["scenario"], r["seed"], r["policy"]))
    by_key = {(r["scenario"], r["seed"], r["policy"]): r for r in runs}
    metric_names = sorted({m for run in runs for m in run["metrics"]})
    scenario_data = {}
    for key in scenarios:
        metrics = {}
        for name in metric_names:
            paired = [(by_key[(key, seed, "fixed")]["metrics"].get(name), by_key[(key, seed, "agents")]["metrics"].get(name)) for seed in seed_values]
            diffs = [a - f for f, a in paired if f is not None and a is not None]
            rels = [(a - f) / f for f, a in paired if f not in (None, 0) and a is not None]
            # Summaries use only seeds present in the paired diff so means and diff agree in sign.
            fixed_values = [f for f, a in paired if f is not None and a is not None]
            agent_values = [a for f, a in paired if f is not None and a is not None]
            fixed_summary, agent_summary = _summary(fixed_values), _summary(agent_values)
            diff_summary, rel_summary = _summary(diffs), _summary(rels)
            ci = diff_summary["ci"]
            significant = bool(len(diffs) >= 2 and ci is not None and abs(diff_summary["mean"]) > ci)
            metrics[name] = {"fixed": fixed_summary, "agents": agent_summary, "diff": diff_summary,
                             "rel_change": rel_summary, "significant": significant, "n": len(diffs)}
        scenario_data[key] = {"title": SCENARIOS[key].title, "version": SCENARIOS[key].version, "metrics": metrics}
    params_hash = hashlib.sha256(json.dumps(dataclasses.asdict(cfg), sort_keys=True, default=str).encode()).hexdigest()
    summary = {"seeds": seed_values, "seed_set": _seed_set(seed_values), "days": cfg.sim.days,
               "warmup_min": cfg.sim.warmup_min, "git_commit": commit, "git_dirty": dirty,
               "params_hash": params_hash, "created_at": datetime.now(timezone.utc).isoformat(), "scenarios": scenario_data}
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "summary.json").open("w", encoding="utf-8", newline="\n") as f:
        json.dump(_clean(summary), f, indent=2, sort_keys=True, allow_nan=False)
        f.write("\n")
    with (out_dir / "runs.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for run in runs:
            f.write(json.dumps(_clean(run), sort_keys=True, allow_nan=False) + "\n")
    columns = ("scenario", "metric", "n", "fixed_mean", "fixed_ci", "agents_mean", "agents_ci", "diff_mean", "diff_ci", "rel_change_mean", "rel_change_ci", "significant")
    with (out_dir / "summary.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        for scenario, data in scenario_data.items():
            for metric, item in data["metrics"].items():
                row = {"scenario": scenario, "metric": metric, "n": item["n"], "significant": item["significant"]}
                for label in ("fixed", "agents", "diff", "rel_change"):
                    row[f"{label}_mean"] = item[label]["mean"]
                    row[f"{label}_ci"] = item[label]["ci"]
                writer.writerow(row)
    return summary


def _summary(values):
    present = [v for v in values if v is not None]
    interval = ci95(present)
    return {"mean": fmean(present) if present else None, "ci": interval[1] if interval else None}


def _main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", choices=("reporting", "tuning"), default="tuning")
    parser.add_argument("--scenarios", default="all")
    parser.add_argument("--days", type=int)
    parser.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    parser.add_argument("--out", type=Path, default=Path("results/benchmark"))
    parser.add_argument("--allow-dirty", action="store_true")
    args = parser.parse_args(argv)
    seeds = list(REPORTING_SEEDS if args.seeds == "reporting" else TUNING_SEEDS)
    commit, dirty = _git_info()
    if args.seeds == "reporting" and dirty and not args.allow_dirty:
        parser.error("reporting seeds require a clean git tree; pass --allow-dirty to override")
    print(f"Using {args.seeds} seeds: {seeds[0]}..{seeds[-1]} ({len(seeds)} seeds)")
    cfg = EDConfig.default()
    if args.days is not None:
        cfg = dataclasses.replace(cfg, sim=dataclasses.replace(cfg.sim, days=args.days))
    scenarios = list(SCENARIOS) if args.scenarios == "all" else args.scenarios.split(",")
    start = time.perf_counter()
    summary = run_benchmark(scenarios, seeds, cfg, args.out, args.workers)
    print("scenario             door->triage fixed->agents (rel%, sig)    door->doctor fixed->agents (rel%, sig)    LWBS fixed->agents")
    for key, data in summary["scenarios"].items():
        def fmt(name):
            x = data["metrics"][name]
            rel = x["rel_change"]["mean"]
            return f"{x['fixed']['mean']}->{x['agents']['mean']} ({rel * 100:.1f}%, {x['significant']})" if rel is not None and x['fixed']['mean'] is not None else "n/a"
        print(f"{key:20} {fmt('door_to_triage_mean'):34} {fmt('door_to_doctor_mean'):37} {data['metrics']['lwbs_rate']['fixed']['mean']}->{data['metrics']['lwbs_rate']['agents']['mean']}")
    print(f"Total wall time: {time.perf_counter() - start:.2f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
