from dataclasses import replace
import json
import re

import pytest

from edflow.benchmark import TUNING_SEEDS, REPORTING_SEEDS, ci95, run_benchmark, run_pair
from edflow.params import EDConfig


def test_ci95_known():
    assert ci95([1, 2, 3, 4, 5]) == pytest.approx((3.0, 1.963), abs=1e-3)


def test_seed_sets_disjoint():
    assert set(TUNING_SEEDS).isdisjoint(REPORTING_SEEDS)


def test_common_random_numbers():
    result = run_pair("normal_weekday", 1, replace(EDConfig.default(), sim=replace(EDConfig.default().sim, days=1, warmup_min=0)))
    assert result["arrival_sequences"]["fixed"] == result["arrival_sequences"]["agents"]


@pytest.mark.slow
def test_smoke(tmp_path):
    cfg = replace(EDConfig.default(), sim=replace(EDConfig.default().sim, days=1, warmup_min=0))
    result = run_benchmark(["normal_weekday", "mci_small"], [1, 2], cfg, tmp_path, workers=1)
    data = json.loads((tmp_path / "summary.json").read_text())
    assert set(data["scenarios"]) == {"normal_weekday", "mci_small"}
    assert all(isinstance(m["significant"], bool) for s in data["scenarios"].values() for m in s["metrics"].values())
    assert all(v is None or abs(v) != float("inf") for s in data["scenarios"].values() for m in s["metrics"].values() for v in (m["fixed"]["mean"], m["agents"]["mean"]))
    assert (tmp_path / "summary.csv").exists()
    assert (tmp_path / "runs.jsonl").exists()


@pytest.mark.slow
def test_worker_count_is_deterministic(tmp_path):
    cfg = replace(EDConfig.default(), sim=replace(EDConfig.default().sim, days=1))
    one = run_benchmark(["low_volume"], [1, 2], cfg, tmp_path / "one", workers=1)
    four = run_benchmark(["low_volume"], [1, 2], cfg, tmp_path / "four", workers=4)
    one.pop("created_at")
    four.pop("created_at")
    assert one == four
    assert (tmp_path / "one" / "runs.jsonl").read_bytes() == (tmp_path / "four" / "runs.jsonl").read_bytes()
    one_json = (tmp_path / "one" / "summary.json").read_text()
    four_json = (tmp_path / "four" / "summary.json").read_text()
    stamp = r'"created_at": "[^"]+"'
    assert re.sub(stamp, '"created_at": "<timestamp>"', one_json) == re.sub(stamp, '"created_at": "<timestamp>"', four_json)


def test_worker_uses_given_config():
    import dataclasses
    from edflow.benchmark import _worker
    from edflow.params import EDConfig
    base = EDConfig.default()
    cfg = dataclasses.replace(base, sim=dataclasses.replace(base.sim, days=2),
                              arrivals=dataclasses.replace(base.arrivals, per_day=50))
    small = _worker("normal_weekday", 1, "fixed", cfg)
    default = _worker("normal_weekday", 1, "fixed", dataclasses.replace(base, sim=cfg.sim))
    assert small["n_patients"] < default["n_patients"]


def test_means_use_only_paired_seeds(tmp_path, monkeypatch):
    import edflow.benchmark as bench
    values = {(1, "fixed"): 10.0, (1, "agents"): 8.0, (2, "fixed"): 100.0, (2, "agents"): None,
              (3, "fixed"): 20.0, (3, "agents"): 18.0}

    def fake_worker(scenario_key, seed, policy_name, cfg):
        return {"scenario": scenario_key, "seed": seed, "policy": policy_name,
                "metrics": {"door_to_doctor_mean": values[(seed, policy_name)]}, "n_patients": 1}

    monkeypatch.setattr(bench, "_worker", fake_worker)
    summary = run_benchmark(["normal_weekday"], [1, 2, 3], EDConfig.default(), tmp_path, workers=1)
    metric = summary["scenarios"]["normal_weekday"]["metrics"]["door_to_doctor_mean"]
    assert metric["n"] == 2
    assert metric["fixed"]["mean"] == 15.0  # seed 2 dropped: agents value missing
    assert metric["agents"]["mean"] == 13.0
    assert metric["diff"]["mean"] == -2.0
