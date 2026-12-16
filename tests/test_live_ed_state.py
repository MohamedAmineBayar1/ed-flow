"""Unit tests for LiveEDState adapter using in-memory SQLite."""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path
import sys

PROJECT_SRC = Path(__file__).resolve().parents[1] / "src"
if str(PROJECT_SRC) not in sys.path:
    sys.path.insert(0, str(PROJECT_SRC))

import pytest

from agents.triage_agent import EDState
from live.db_access import DatabaseManager
from live.live_ed_state import LiveEDState


@pytest.fixture
def in_memory_db() -> DatabaseManager:
    """Provide a fresh in-memory database manager."""
    return DatabaseManager(patients_db_path=":memory:", resources_db_path=":memory:")


@pytest.fixture
def live_state(in_memory_db: DatabaseManager) -> LiveEDState:
    return LiveEDState(db=in_memory_db)


def test_initial_state_capacities_and_occupancies(live_state: LiveEDState):
    assert live_state.current_queue_length == 0
    assert live_state.sauv_beds_occupied == 0
    assert live_state.doctors_occupied == 0
    assert live_state.desk_beds_occupied == 0
    assert live_state.uhd_beds_occupied == 0
    assert live_state.usr_beds_occupied == 0

    assert live_state.capacity("SAUV") == 4
    assert live_state.capacity("BOX") == 4
    assert live_state.capacity("DESK") == 10
    assert live_state.capacity("UHD") == 6
    assert live_state.capacity("USR") == 5

    assert live_state.available_capacity("SAUV") == 4
    assert not live_state.is_at_capacity("SAUV")


def test_queue_and_occupancy_updates(in_memory_db: DatabaseManager, live_state: LiveEDState):
    # Insert two waiting patients
    pid1 = in_memory_db.insert_patient("Alice", 30, "Chest Pain", 2)
    pid2 = in_memory_db.insert_patient("Bob", 45, "Headache", 4)

    assert live_state.current_queue_length == 2

    # Assign Alice to SAUV
    assigned = in_memory_db.assign_resource(pid1, "SAUV")
    assert assigned == "SAUV-1"

    assert live_state.sauv_beds_occupied == 1
    assert live_state.available_capacity("SAUV") == 3
    assert live_state.current_queue_length == 1  # Alice is now IN_TREATMENT, only Bob is WAITING


def test_is_at_capacity(in_memory_db: DatabaseManager, live_state: LiveEDState):
    # Fill up SAUV (4 beds)
    for i in range(4):
        pid = in_memory_db.insert_patient(f"Patient_{i}", 50, "Trauma", 1)
        in_memory_db.assign_resource(pid, "SAUV")

    assert live_state.sauv_beds_occupied == 4
    assert live_state.available_capacity("SAUV") == 0
    assert live_state.is_at_capacity("SAUV")
    assert live_state.is_at_capacity("SAUV-1")


def test_agent_patient_elapsed_time_bridge(in_memory_db: DatabaseManager, live_state: LiveEDState):
    # Simulate a patient arriving 15 minutes ago
    past_timestamp = datetime.now().timestamp() - (15 * 60.0)
    pid = in_memory_db.insert_patient(
        name="Charlie",
        age=60,
        chief_complaint="Shortness of breath",
        severity=2,
        arrival_timestamp=past_timestamp,
    )

    record = in_memory_db.get_patient(pid)
    assert record is not None

    agent_patient = live_state.build_agent_patient(record)
    assert agent_patient.patient_id == pid
    assert agent_patient.severity == 2

    # Formula from llm_triage_agent: (ed_state.time_of_day * 60.0) - patient.arrival_time
    elapsed = (live_state.time_of_day * 60.0) - agent_patient.arrival_time
    assert pytest.approx(elapsed, abs=0.5) == 15.0


def test_snapshot_conversion(live_state: LiveEDState):
    snapshot = live_state.to_ed_state_snapshot()
    assert isinstance(snapshot, EDState)
    assert snapshot.current_queue_length == live_state.current_queue_length
    assert snapshot.sauv_beds_occupied == live_state.sauv_beds_occupied
