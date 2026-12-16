import math

import pytest

from edflow.model.triage import Level
from edflow.params import EDConfig
from edflow.scenarios import SCENARIOS
from edflow.sim.engine import EDSimulation, run_simulation


def test_fifteen_unique():
    assert len(SCENARIOS) == 15
    assert len({scenario.title for scenario in SCENARIOS.values()}) == 15


@pytest.mark.parametrize("key", sorted(SCENARIOS))
def test_each_runs(key):
    result = run_simulation(EDConfig.default(), SCENARIOS[key], seed=1, days=2)
    assert result.metrics["n_patients"] > 0


def test_mci_burst():
    base = run_simulation(EDConfig.default(), SCENARIOS["normal_weekday"], seed=1, days=2)
    mci = run_simulation(EDConfig.default(), SCENARIOS["mci_large"], seed=1, days=2)

    def critical(result):
        return sum(e.kind == "arrival" and 2040 <= e.t < 2100 and
                   e.data["level"] in {Level.L1.value, Level.L2.value} for e in result.log.all)

    assert critical(mci) >= critical(base) + 20


def test_mix_valid():
    for scenario in SCENARIOS.values():
        if scenario.mix is not None:
            assert set(scenario.mix.levels) == set(Level)
            assert math.isclose(sum(scenario.mix.levels.values()), 1.0, abs_tol=1e-9)


def test_staff_sickness_derives_from_defaults():
    defaults = EDConfig.default().staff
    override = SCENARIOS["staff_sickness"].staff_overrides
    assert override["doctors_day"] == max(1, math.floor(0.75 * defaults.doctors_day))
    assert override["doctors_night"] == max(1, math.floor(0.75 * defaults.doctors_night))


def test_triage_absent_window_activates_and_expires():
    sim = EDSimulation(EDConfig.default(), SCENARIOS["triage_absent"], None, seed=1)
    sim.step(1500)
    assert sim.triage_nurses.capacity == 0
    sim.step(2040)  # day 1 10:00: one day post instead of two
    assert sim.triage_nurses.capacity == 1
    sim.step(2940)
    assert sim.triage_nurses.capacity == 1
    changes = [e for e in sim.log.all if e.kind == "staff_change" and e.data.get("window")]
    assert [e.t for e in changes] == [1440, 2880]


def test_windowed_override_rejects_nonstaff_fields():
    from dataclasses import replace
    from edflow.scenarios import Scenario

    invalid = replace(SCENARIOS["triage_absent"], capacity_overrides={"sauv": 2})
    with pytest.raises(ValueError, match="windowed scenario"):
        EDSimulation(EDConfig.default(), invalid, None, seed=1)
