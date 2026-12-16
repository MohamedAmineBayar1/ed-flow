"""Live ED state adapter backed by SQLite queries.

Implements the exact EDState interface expected by TriageAgent, ClinicalRoutingAgent,
and ResourceAllocationAgent without changing their internal logic.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from agents.triage_agent import EDState
from simulation.ed_simulation import Patient
from live.db_access import DatabaseManager, default_db

if TYPE_CHECKING:
    pass


class LiveEDState:
    """Dynamic ED state backed by live SQLite queries via db_access."""

    def __init__(self, db: DatabaseManager | None = None) -> None:
        self.db = db or default_db

    # -------------------------------------------------------------------
    # Attributes expected by existing agents
    # -------------------------------------------------------------------

    @property
    def current_queue_length(self) -> int:
        """Number of patients waiting in the queue."""
        waiting = self.db.get_waiting_patients()
        return len(waiting)

    @property
    def sauv_beds_occupied(self) -> int:
        """Count of occupied SAUV beds."""
        return self.occupancy("SAUV")

    @property
    def doctors_occupied(self) -> int:
        """Count of occupied doctor consultation boxes (BOX)."""
        return self.occupancy("BOX")

    @property
    def desk_beds_occupied(self) -> int:
        """Count of occupied DESK beds."""
        return self.occupancy("DESK")

    @property
    def uhd_beds_occupied(self) -> int:
        """Count of occupied UHD beds."""
        return self.occupancy("UHD")

    @property
    def usr_beds_occupied(self) -> int:
        """Count of occupied USR beds."""
        return self.occupancy("USR")

    @property
    def ed_beds_occupied(self) -> int:
        """Count of occupied acute beds (SAUV + BOX)."""
        return self.sauv_beds_occupied + self.doctors_occupied

    @property
    def imaging_slots_occupied(self) -> int:
        """Imaging slots occupied (stubbed for compatibility)."""
        return 0

    @property
    def admission_beds_occupied(self) -> int:
        """Admission beds occupied (stubbed for compatibility)."""
        return 0

    @property
    def inscription_desks_occupied(self) -> int:
        """Inscription desks occupied."""
        return 0

    @property
    def payment_desks_occupied(self) -> int:
        """Payment desks occupied."""
        return 0

    @property
    def time_of_day(self) -> float:
        """Current real wall-clock time in hours (0.0 - 24.0).
        
        Used by RuleBasedAdaptiveTriagePolicy._time_pressure to determine peak hours.
        """
        now = datetime.now()
        return now.hour + (now.minute / 60.0) + (now.second / 3600.0)

    # -------------------------------------------------------------------
    # Live capacity & occupancy methods
    # -------------------------------------------------------------------

    def occupancy(self, unit: str) -> int:
        """Return real current occupancy for the specified unit."""
        occ_map = self.db.get_resource_occupancy()
        return occ_map.get(unit.upper(), {}).get("occupied", 0)

    def capacity(self, unit: str) -> int:
        """Return total configured capacity for the specified unit."""
        occ_map = self.db.get_resource_occupancy()
        return occ_map.get(unit.upper(), {}).get("total", 0)

    def available_capacity(self, unit: str) -> int:
        """Return number of free slots in the specified unit."""
        occ_map = self.db.get_resource_occupancy()
        return occ_map.get(unit.upper(), {}).get("available", 0)

    def is_at_capacity(self, unit_or_resource_id: str) -> bool:
        """Check whether a unit or a specific resource slot is full/occupied."""
        unit_or_resource_id = unit_or_resource_id.upper()
        # If it's a specific resource id like 'SAUV-1'
        if "-" in unit_or_resource_id:
            resources = self.db.get_resources_by_unit()
            for r in resources:
                if r["resource_id"].upper() == unit_or_resource_id:
                    return r["status"] == "OCCUPIED"
            return False

        # Otherwise it is a unit name like 'SAUV'
        return self.occupancy(unit_or_resource_id) >= self.capacity(unit_or_resource_id)

    # -------------------------------------------------------------------
    # Snapshot and helper converters
    # -------------------------------------------------------------------

    def to_ed_state_snapshot(self) -> EDState:
        """Export an immutable EDState dataclass snapshot of the current state."""
        return EDState(
            current_queue_length=self.current_queue_length,
            ed_beds_occupied=self.ed_beds_occupied,
            doctors_occupied=self.doctors_occupied,
            imaging_slots_occupied=self.imaging_slots_occupied,
            admission_beds_occupied=self.admission_beds_occupied,
            time_of_day=self.time_of_day,
            inscription_desks_occupied=self.inscription_desks_occupied,
            payment_desks_occupied=self.payment_desks_occupied,
            sauv_beds_occupied=self.sauv_beds_occupied,
            desk_beds_occupied=self.desk_beds_occupied,
            uhd_beds_occupied=self.uhd_beds_occupied,
            usr_beds_occupied=self.usr_beds_occupied,
        )

    def build_agent_patient(self, patient_data: dict[str, Any]) -> Patient:
        """Create a simulation-compatible Patient dataclass from a DB record.
        
        Preserves wall-clock elapsed time accuracy so that
        (ed_state.time_of_day * 60.0) - patient.arrival_time == real_elapsed_minutes.
        """
        arr_ts = patient_data.get("arrival_timestamp")
        if arr_ts is not None:
            now_ts = datetime.now().timestamp()
            elapsed_minutes = max(0.0, (now_ts - arr_ts) / 60.0)
            sim_arrival_time = (self.time_of_day * 60.0) - elapsed_minutes
        else:
            sim_arrival_time = self.time_of_day * 60.0

        return Patient(
            patient_id=int(patient_data["patient_id"]),
            arrival_time=sim_arrival_time,
            severity=int(patient_data["severity"]),
        )
