"""Tests for the 8-phase patient flow in the ED simulation."""

from __future__ import annotations

from pathlib import Path
import sys

PROJECT_SRC = Path(__file__).resolve().parents[1] / "src"
if str(PROJECT_SRC) not in sys.path:
    sys.path.insert(0, str(PROJECT_SRC))

from simulation.ed_simulation import (  # noqa: E402
    EmergencyDepartmentSimulation,
    Patient,
    PatientOutcome,
    SimulationConfig,
    StaticRoutingPolicy,
    RoutePlan,
    run_ed_simulation,
)


def _quick_config(**overrides) -> SimulationConfig:
    """Build a short simulation config for tests."""
    defaults = dict(
        run_length=120.0,  # 2 hours for quick tests
        morning_arrival_rate_per_hour=4.0,
        evening_arrival_rate_per_hour=4.0,
        seed=42,
    )
    defaults.update(overrides)
    return SimulationConfig(**defaults)


def test_simulation_completes_without_error():
    """Smoke test: the simulation runs and produces results."""
    config = _quick_config()
    result = run_ed_simulation(config=config)
    assert result.patients, "Expected at least one patient to complete"
    assert result.resource_utilization, "Expected resource utilization data"
    assert result.summary["patients_completed"] > 0


def test_all_patients_have_registration_timestamps():
    """Every patient must pass through inscription and payment."""
    config = _quick_config()
    result = run_ed_simulation(config=config)

    for p in result.patients:
        assert p.inscription_start_time >= p.arrival_time, (
            f"Patient {p.patient_id}: inscription should start after arrival"
        )
        assert p.inscription_end_time > p.inscription_start_time, (
            f"Patient {p.patient_id}: inscription should have positive duration"
        )
        assert p.payment_start_time >= p.inscription_end_time, (
            f"Patient {p.patient_id}: payment should start after inscription"
        )
        assert p.payment_end_time > p.payment_start_time, (
            f"Patient {p.patient_id}: payment should have positive duration"
        )


def test_all_patients_have_triage_timestamps():
    """Every patient must pass through 3 triage sub-steps."""
    config = _quick_config()
    result = run_ed_simulation(config=config)

    for p in result.patients:
        assert p.tri1_start_time >= p.payment_end_time, (
            f"Patient {p.patient_id}: TRI1 should start after payment"
        )
        assert p.tri1_end_time > p.tri1_start_time
        assert p.tri2_start_time >= p.tri1_end_time, (
            f"Patient {p.patient_id}: TRI2 should start after TRI1"
        )
        assert p.tri2_end_time > p.tri2_start_time
        assert p.tri3_start_time >= p.tri2_end_time
        assert p.tri3_end_time > p.tri3_start_time


def test_code1_patients_route_to_sauv():
    """Gravity code 1 patients should always go to SAUV."""
    config = _quick_config(
        severity_weights=(1.0, 0.0, 0.0, 0.0, 0.0),  # all code 1
    )
    result = run_ed_simulation(config=config)

    for p in result.patients:
        assert p.destination == "SAUV", (
            f"Patient {p.patient_id}: code 1 should route to SAUV, got {p.destination}"
        )
        assert p.sauv_start_time is not None
        assert p.sauv_end_time is not None


def test_code5_patients_route_to_box_then_exit():
    """Gravity code 5 patients should go to BOX then EXIT."""
    config = _quick_config(
        severity_weights=(0.0, 0.0, 0.0, 0.0, 1.0),  # all code 5
    )
    result = run_ed_simulation(config=config)

    for p in result.patients:
        assert p.destination == "BOX", (
            f"Patient {p.patient_id}: code 5 should route to BOX, got {p.destination}"
        )
        assert p.secondary_destination == "EXIT"
        assert p.box_start_time > 0
        assert p.box_end_time > p.box_start_time


def test_exit_time_is_after_all_phases():
    """Exit time should be the latest timestamp for every patient."""
    config = _quick_config()
    result = run_ed_simulation(config=config)

    for p in result.patients:
        assert p.exit_time >= p.tri3_end_time, (
            f"Patient {p.patient_id}: exit should be after triage"
        )
        assert p.length_of_stay > 0, (
            f"Patient {p.patient_id}: length of stay should be positive"
        )


def test_delay_compliance_code5_is_lenient():
    """Code 5 has max delay 120min — most should be compliant in a short sim."""
    config = _quick_config(
        severity_weights=(0.0, 0.0, 0.0, 0.0, 1.0),  # all code 5
        morning_arrival_rate_per_hour=3.0,  # light load
        evening_arrival_rate_per_hour=3.0,
    )
    result = run_ed_simulation(config=config)

    compliant = sum(1 for p in result.patients if p.delay_compliant)
    total = len(result.patients)
    assert total > 0
    compliance_rate = compliant / total
    assert compliance_rate > 0.5, (
        f"Expected most code 5 patients to be compliant, got {compliance_rate:.1%}"
    )


def test_summary_contains_new_metrics():
    """Summary dict should include all new 8-phase metrics."""
    config = _quick_config()
    result = run_ed_simulation(config=config)

    expected_keys = [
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
        "mean_time_to_triage_by_severity",
        "mean_length_of_stay_by_severity",
        "delay_compliance_by_severity",
    ]
    for key in expected_keys:
        assert key in result.summary, f"Missing summary key: {key}"


def test_resource_utilization_has_new_resources():
    """Resource utilization should include all 8-phase resources."""
    config = _quick_config()
    result = run_ed_simulation(config=config)

    expected_resources = [
        "inscription_desks",
        "payment_desks",
        "triage_nurses",
        "box_medecin",
        "sauv_beds",
        "desk_beds",
        "uhd_beds",
        "usr_beds",
    ]
    for resource in expected_resources:
        assert resource in result.resource_utilization, (
            f"Missing resource utilization: {resource}"
        )
        assert 0.0 <= result.resource_utilization[resource] <= 1.0, (
            f"Resource {resource} utilization out of range: "
            f"{result.resource_utilization[resource]}"
        )


def test_routing_policy_code2_mix():
    """Code 2 patients should route to either SAUV or BOX."""
    import random

    policy = StaticRoutingPolicy()
    rng = random.Random(123)
    destinations = set()

    for _ in range(100):
        p = Patient(patient_id=1, arrival_time=0.0, severity=2)
        plan = policy.plan(p, rng)
        destinations.add(plan.destination)

    assert "SAUV" in destinations, "Code 2 should sometimes go to SAUV"
    assert "BOX" in destinations, "Code 2 should sometimes go to BOX"


def test_routing_policy_code3_secondary_destinations():
    """Code 3 patients should have DESK, UHD, or EXIT as secondary."""
    import random

    policy = StaticRoutingPolicy()
    rng = random.Random(456)
    secondaries = set()

    for _ in range(200):
        p = Patient(patient_id=1, arrival_time=0.0, severity=3)
        plan = policy.plan(p, rng)
        assert plan.destination == "BOX"
        secondaries.add(plan.secondary_destination)

    assert "DESK" in secondaries, "Code 3 should sometimes go to DESK"
    assert "UHD" in secondaries, "Code 3 should sometimes go to UHD"
    assert "EXIT" in secondaries, "Code 3 should sometimes exit directly"
