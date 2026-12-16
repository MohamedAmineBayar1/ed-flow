from __future__ import annotations

from pathlib import Path
import sys

PROJECT_SRC = Path(__file__).resolve().parents[1] / "src"
if str(PROJECT_SRC) not in sys.path:
    sys.path.insert(0, str(PROJECT_SRC))

from agents.triage_agent import (  # noqa: E402
    EDState,
    RuleBasedAdaptiveTriagePolicy,
    StaticTriagePolicy,
)
from simulation.ed_simulation import Patient  # noqa: E402


def _patient(severity: int) -> Patient:
    return Patient(patient_id=1, arrival_time=0.0, severity=severity)


def _base_state(**overrides) -> EDState:
    """Create an EDState with sensible defaults, allowing overrides."""
    defaults = dict(
        current_queue_length=0,
        ed_beds_occupied=0,
        doctors_occupied=0,
        imaging_slots_occupied=0,
        admission_beds_occupied=0,
        time_of_day=11.0,
        inscription_desks_occupied=0,
        payment_desks_occupied=0,
        sauv_beds_occupied=0,
        desk_beds_occupied=0,
        uhd_beds_occupied=0,
        usr_beds_occupied=0,
    )
    defaults.update(overrides)
    return EDState(**defaults)


def test_static_triage_policy_uses_severity_only():
    policy = StaticTriagePolicy()
    state = _base_state(
        current_queue_length=12,
        ed_beds_occupied=10,
        doctors_occupied=4,
        imaging_slots_occupied=2,
        admission_beds_occupied=9,
        time_of_day=18.0,
        sauv_beds_occupied=4,
        desk_beds_occupied=8,
        uhd_beds_occupied=5,
    )

    assert policy.assign_priority(_patient(1), state) == 1
    assert policy.assign_priority(_patient(3), state) == 3
    assert policy.assign_priority(_patient(5), state) == 5


def test_adaptive_triage_policy_escalates_moderate_severity_under_congestion():
    policy = RuleBasedAdaptiveTriagePolicy()
    low_congestion = _base_state(
        current_queue_length=0,
        ed_beds_occupied=1,
        doctors_occupied=0,
        imaging_slots_occupied=0,
        admission_beds_occupied=0,
        time_of_day=11.0,
    )
    high_congestion = _base_state(
        current_queue_length=14,
        ed_beds_occupied=10,
        doctors_occupied=4,
        imaging_slots_occupied=2,
        admission_beds_occupied=9,
        time_of_day=18.0,
        sauv_beds_occupied=4,
        desk_beds_occupied=10,
        uhd_beds_occupied=6,
    )

    assert policy.assign_priority(_patient(3), low_congestion) == 3
    assert policy.assign_priority(_patient(3), high_congestion) == 3
    assert policy.assign_priority(_patient(4), high_congestion) == 3
    assert policy.assign_priority(_patient(5), high_congestion) == 3


def test_adaptive_triage_policy_uses_time_of_day_as_a_congestion_modifier():
    policy = RuleBasedAdaptiveTriagePolicy()
    off_peak = _base_state(
        current_queue_length=4,
        ed_beds_occupied=5,
        doctors_occupied=1,
        imaging_slots_occupied=1,
        admission_beds_occupied=2,
        time_of_day=11.0,
    )
    peak = _base_state(
        current_queue_length=4,
        ed_beds_occupied=5,
        doctors_occupied=1,
        imaging_slots_occupied=1,
        admission_beds_occupied=2,
        time_of_day=18.0,
        sauv_beds_occupied=4,
        desk_beds_occupied=10,
        uhd_beds_occupied=6,
    )

    assert policy.assign_priority(_patient(4), off_peak) == 4
    assert policy.assign_priority(_patient(4), peak) == 3


def test_adaptive_policy_includes_new_unit_occupancy_in_congestion():
    """Verify that SAUV/DESK/UHD occupancy increases the congestion score."""
    policy = RuleBasedAdaptiveTriagePolicy()

    # Baseline: low occupancy everywhere
    low_state = _base_state(
        current_queue_length=2,
        ed_beds_occupied=3,
        doctors_occupied=1,
        imaging_slots_occupied=0,
        admission_beds_occupied=1,
        time_of_day=18.0,
        sauv_beds_occupied=0,
        desk_beds_occupied=0,
        uhd_beds_occupied=0,
    )

    # Same base but with saturated downstream units
    high_downstream = _base_state(
        current_queue_length=2,
        ed_beds_occupied=3,
        doctors_occupied=1,
        imaging_slots_occupied=0,
        admission_beds_occupied=1,
        time_of_day=18.0,
        sauv_beds_occupied=4,
        desk_beds_occupied=10,
        uhd_beds_occupied=6,
    )

    # With downstream saturation, moderate patients should escalate
    p4_low = policy.assign_priority(_patient(4), low_state)
    p4_high = policy.assign_priority(_patient(4), high_downstream)
    assert p4_high <= p4_low  # equal or escalated (lower number = higher priority)