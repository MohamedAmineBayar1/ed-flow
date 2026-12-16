from __future__ import annotations

from dataclasses import replace
from pathlib import Path
import sys

import pytest
import simpy

PROJECT_SRC = Path(__file__).resolve().parents[1] / "src"
if str(PROJECT_SRC) not in sys.path:
    sys.path.insert(0, str(PROJECT_SRC))

from simulation.ed_simulation import (  # noqa: E402
    EmergencyDepartmentSimulation,
    PatientOutcome,
    run_ed_simulation,
)
from simulation.scenarios import NORMAL_LOAD, OVERLOADED, STABLE_SURGE  # noqa: E402


SCENARIOS = [NORMAL_LOAD, STABLE_SURGE, OVERLOADED]


def _run_config(config):
    return run_ed_simulation(config=replace(config, seed=7))


def _assert_chronology(patient: PatientOutcome) -> None:
    assert patient.arrival_time >= 0
    assert patient.inscription_start_time >= patient.arrival_time
    assert patient.payment_start_time >= patient.inscription_start_time
    assert patient.tri1_start_time >= patient.payment_start_time
    assert patient.tri3_end_time >= patient.tri1_start_time
    assert patient.exit_time >= patient.tri3_end_time

    if patient.destination == "SAUV":
        assert patient.sauv_start_time is not None
        assert patient.sauv_end_time is not None
        assert patient.sauv_start_time >= patient.tri3_end_time
    elif patient.destination == "BOX":
        assert patient.box_start_time is not None
        assert patient.box_end_time is not None
        assert patient.box_start_time >= patient.tri3_end_time


@pytest.mark.parametrize("config", SCENARIOS)
def test_simulation_runs_without_error_for_all_scenarios(config):
    result = _run_config(config)

    assert result.summary["patients_completed"] > 0
    assert result.patients


@pytest.mark.parametrize("config", SCENARIOS)
def test_patient_outcome_timestamps_are_chronological_and_non_negative(config):
    result = _run_config(config)

    for patient in result.patients:
        _assert_chronology(patient)


@pytest.mark.parametrize("config", SCENARIOS)
def test_resource_utilization_values_are_between_zero_and_one(config):
    result = _run_config(config)

    for utilization in result.resource_utilization.values():
        assert 0.0 <= utilization <= 1.0


def test_same_config_and_seed_produces_identical_summary_results():
    config = replace(NORMAL_LOAD, seed=17)

    first_result = run_ed_simulation(config=config)
    second_result = run_ed_simulation(config=config)

    assert first_result.summary == second_result.summary


def test_stable_surge_has_higher_max_queue_than_normal_load():
    normal_result = _run_config(NORMAL_LOAD)
    surge_result = _run_config(STABLE_SURGE)

    assert surge_result.summary["max_queue_length"] > normal_result.summary["max_queue_length"]


def test_summary_includes_severity_stratified_time_metrics():
    result = _run_config(NORMAL_LOAD)

    triage_by_severity = result.summary["mean_time_to_triage_by_severity"]
    los_by_severity = result.summary["mean_length_of_stay_by_severity"]
    max_queue_length = result.summary["max_queue_length"]

    assert set(triage_by_severity) == {1, 2, 3, 4, 5}
    assert set(los_by_severity) == {1, 2, 3, 4, 5}
    assert all(value >= 0.0 for value in triage_by_severity.values())
    assert all(value >= 0.0 for value in los_by_severity.values())
    assert max_queue_length >= 0.0


def test_ed_beds_use_priority_resource_queueing():
    simulation = EmergencyDepartmentSimulation()

    assert isinstance(simulation.ed_beds, simpy.PriorityResource)


def test_simulation_records_assigned_triage_priority_on_outcomes():
    class InvertedSeverityTriagePolicy:
        def assign_priority(self, patient, ed_state):
            return 6 - patient.severity

    config = replace(NORMAL_LOAD, seed=17, run_length=240.0, morning_arrival_rate_per_hour=6.0, evening_arrival_rate_per_hour=6.0)
    result = run_ed_simulation(config=config, triage_policy=InvertedSeverityTriagePolicy())

    assert result.patients
    for patient in result.patients:
        assert patient.triage_priority == 6 - patient.severity


def test_simulation_records_chronological_patient_event_stream():
    config = replace(
        NORMAL_LOAD,
        seed=17,
        run_length=240.0,
        morning_arrival_rate_per_hour=6.0,
        evening_arrival_rate_per_hour=6.0,
    )
    result = run_ed_simulation(config=config)

    assert result.decision_events
    assert [event["time"] for event in result.decision_events] == sorted(
        event["time"] for event in result.decision_events
    )
    event_types = {event["event"] for event in result.decision_events}
    assert {
        "arrival",
        "triage_start",
        "triage_decision",
        "routing_decision",
        "resource_entry",
        "exit",
    } <= event_types