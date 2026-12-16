from __future__ import annotations

from pathlib import Path
import random
import sys

PROJECT_SRC = Path(__file__).resolve().parents[1] / "src"
if str(PROJECT_SRC) not in sys.path:
    sys.path.insert(0, str(PROJECT_SRC))

from agents.clinical_routing_agent import ClinicalRoutingAgent
from agents.resource_allocation_agent import ResourceAllocationAgent
from agents.triage_agent import EDState
from simulation.ed_simulation import Patient, RoutePlan


def _state(**overrides) -> EDState:
    values = dict(
        current_queue_length=0,
        ed_beds_occupied=0,
        doctors_occupied=0,
        imaging_slots_occupied=0,
        admission_beds_occupied=0,
        time_of_day=12.0,
        sauv_beds_occupied=0,
        desk_beds_occupied=0,
        uhd_beds_occupied=0,
        usr_beds_occupied=0,
    )
    values.update(overrides)
    return EDState(**values)


def test_severity_one_stays_in_sauv_when_full():
    agent = ClinicalRoutingAgent(sauv_capacity=1)
    patient = Patient(1, 0.0, 1)

    route = agent.plan(patient, _state(sauv_beds_occupied=1), random.Random(1))

    assert route == RoutePlan("SAUV", "EXIT")


def test_resource_agent_uses_box_alternative_for_severity_two():
    agent = ResourceAllocationAgent(sauv_capacity=1)
    patient = Patient(1, 0.0, 2)

    decision = agent.allocate(patient, RoutePlan("SAUV", "EXIT"), _state(sauv_beds_occupied=1))

    assert decision.destination == "BOX"
    assert decision.wait_for_resource is True


def test_invalid_clinical_decision_logs_fallback():
    class InvalidClinicalRoutingAgent(ClinicalRoutingAgent):
        def _decide(self, patient, ed_state, rng):
            return RoutePlan("DESK", "EXIT")

    agent = InvalidClinicalRoutingAgent()
    patient = Patient(1, 0.0, 1)

    route = agent.plan(patient, _state(), random.Random(1))

    assert route.destination == "SAUV"
    assert agent.fallback_count == 1
    assert "severity routing rules" in agent.fallback_events[0]