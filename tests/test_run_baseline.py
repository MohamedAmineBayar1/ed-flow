from __future__ import annotations

from pathlib import Path
import sys

import pytest

PROJECT_SRC = Path(__file__).resolve().parents[1] / "src"
if str(PROJECT_SRC) not in sys.path:
    sys.path.insert(0, str(PROJECT_SRC))

from simulation.run_baseline import _aggregate_severity_metric, _build_scenario  # noqa: E402
from simulation.scenarios import BUSY_STABLE_V2  # noqa: E402


def test_busy_stable_v2_scenario_matches_expected_configuration():
    config = _build_scenario("busy_stable_v2")

    assert config == BUSY_STABLE_V2
    assert config.desk_capacity == 22
    assert config.morning_arrival_rate_per_hour == 20.0
    assert config.triage_nurse_capacity == 4
    assert config.box_capacity == 8


def test_aggregate_severity_metric_computes_mean_and_standard_deviation():
    summaries = [
        {
            "mean_time_to_triage_by_severity": {1: 1.0, 2: 2.0, 3: 3.0, 4: 4.0, 5: 5.0},
        },
        {
            "mean_time_to_triage_by_severity": {1: 3.0, 2: 4.0, 3: 5.0, 4: 6.0, 5: 7.0},
        },
    ]

    aggregated = _aggregate_severity_metric(summaries, "mean_time_to_triage_by_severity")

    assert aggregated[1][0] == pytest.approx(2.0)
    assert aggregated[1][1] == pytest.approx(1.41421356237)
    assert aggregated[5][0] == pytest.approx(6.0)
    assert aggregated[5][1] == pytest.approx(1.41421356237)