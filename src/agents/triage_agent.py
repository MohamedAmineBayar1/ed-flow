"""Triage policies for the emergency department simulation.

The module is intentionally independent from the simulation engine so the
policies can be unit tested in isolation before they are wired into the ED
workflow.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, TYPE_CHECKING

# Forward-declare Patient structure for type-checking to prevent circular imports
if TYPE_CHECKING:
    from simulation.ed_simulation import Patient


@dataclass(frozen=True)
class EDState:
    """Snapshot of the ED conditions visible to the triage agent.
    
    This immutable data structure represents the real-time operational context
    of the Emergency Department when a patient is triaged.  It now includes
    occupancy information for every unit in the 8-phase patient cycle.
    """

    current_queue_length: int     # Number of patients waiting in the triage/bed queue
    ed_beds_occupied: int         # Count of occupied ED beds (kept for backward compat)
    doctors_occupied: int         # Count of doctors currently in consultation (box médecin)
    imaging_slots_occupied: int   # Count of active imaging/scan sessions
    admission_beds_occupied: int  # Count of inpatient ward beds taken
    time_of_day: float            # Current simulation clock time in minutes

    # New resource occupancy fields for the 8-phase model
    inscription_desks_occupied: int = 0
    payment_desks_occupied: int = 0
    sauv_beds_occupied: int = 0
    desk_beds_occupied: int = 0
    uhd_beds_occupied: int = 0
    usr_beds_occupied: int = 0


class TriagePolicy(Protocol):
    """Define the interface used to assign a triage priority.
    
    Any policy (static, rule-based, or reinforcement learning) must implement 
    this protocol to be swapped into the SimPy simulation environment.
    """

    def assign_priority(self, patient: Patient, ed_state: EDState) -> int:
        """Return an integer triage priority for the given patient."""


class StaticTriagePolicy:
    """Assign priority directly from severity, matching the baseline behavior.
    
    This represents the traditional Emergency Severity Index (ESI) standard,
    where a patient's queuing priority is strictly equal to their clinical acuity.
    """

    def assign_priority(self, patient: Patient, ed_state: EDState) -> int:
        """Return the patient's severity as the priority score."""
        # Simple FIFO priority within the patient's severity level
        return patient.severity


@dataclass(frozen=True)
class RuleBasedAdaptiveTriagePolicy:
    """Escalate priority when patient severity and ED congestion warrant it.

    The policy is deliberately transparent: it uses a small congestion score
    built from queue pressure, current occupancy, and time of day, then applies
    bounded priority boosts for patients with intermediate severity.
    """

    # Default resource capacities used to calculate occupancy percentages
    ed_bed_capacity: int = 10
    doctor_capacity: int = 4
    imaging_slot_capacity: int = 2
    admission_bed_capacity: int = 9

    # New unit capacities for congestion scoring
    sauv_capacity: int = 4
    desk_capacity: int = 10
    uhd_capacity: int = 6
    usr_capacity: int = 5
    
    # Congestion score boundaries that trigger priority escalation
    high_congestion_threshold: float = 0.40
    severe_congestion_threshold: float = 0.80

    def assign_priority(self, patient: Patient, ed_state: EDState) -> int:
        """Return a priority score adjusted for current ED congestion.

        Lower numbers represent higher triage priority. The policy keeps the
        most acute patients at the top, but escalates moderate-severity cases
        sooner when the ED is close to capacity so they do not pile up behind a
        congested front door.
        """

        # Step 1: Calculate current congestion level in the ED
        congestion_score = self._congestion_score(ed_state)

        # Step 2: Route patient to escalation based on severity and cap boundaries
        if patient.severity <= 2:
            # ESI 1 (critical) and ESI 2 (high acuity) can escalate up to priority 1
            return self._escalate(patient.severity, congestion_score, 1)
        if patient.severity == 3:
            # ESI 3 (moderate acuity) is capped at priority 3 to avoid blocking ESI 2
            return self._escalate(patient.severity, congestion_score, 3)
        if patient.severity == 4:
            # ESI 4 (minor acuity) is capped at priority 3
            return self._escalate(patient.severity, congestion_score, 3)
        # ESI 5 (non-urgent) is capped at priority 3
        return self._escalate(patient.severity, congestion_score, 3)

    def _congestion_score(self, ed_state: EDState) -> float:
        """Estimate how strained the ED is from the observed state.
        
        Includes the new downstream units (SAUV, DESK, UHD) in the occupancy
        calculation to give a more holistic view of ED pressure.
        """

        # 1. Resource occupancy component: average across all critical resources
        occupancy_terms = [
            self._ratio(ed_state.ed_beds_occupied, self.ed_bed_capacity),
            self._ratio(ed_state.doctors_occupied, self.doctor_capacity),
            self._ratio(ed_state.imaging_slots_occupied, self.imaging_slot_capacity),
            self._ratio(ed_state.admission_beds_occupied, self.admission_bed_capacity),
            self._ratio(ed_state.sauv_beds_occupied, self.sauv_capacity),
            self._ratio(ed_state.desk_beds_occupied, self.desk_capacity),
            self._ratio(ed_state.uhd_beds_occupied, self.uhd_capacity),
        ]
        occupancy_score = sum(occupancy_terms) / len(occupancy_terms)
        
        # 2. Backlog queue component: queue size scaled relative to a benchmark of 12 patients
        queue_score = min(ed_state.current_queue_length / 12.0, 1.0)
        
        # 3. Predictable temporal component: peak shift hours (morning and evening rushes)
        time_pressure = self._time_pressure(ed_state.time_of_day)
        
        # Combine terms: 60% resource occupancy, 25% physical queue length, 15% hourly surge forecast
        return 0.6 * occupancy_score + 0.25 * queue_score + 0.15 * time_pressure

    @staticmethod
    def _ratio(occupied: int, capacity: int) -> float:
        """Helper to get a bounded [0.0, 1.0] occupancy ratio."""
        if capacity <= 0:
            return 0.0
        return min(max(occupied / capacity, 0.0), 1.0)

    @staticmethod
    def _time_pressure(time_of_day: float) -> float:
        """Map simulation hour to temporal congestion pressure weights."""
        hour = time_of_day % 24.0
        # Peak arrival windows: morning (7am - 10am) and evening (5pm - 9pm)
        if 7.0 <= hour < 10.0 or 17.0 <= hour < 21.0:
            return 1.0
        # Shoulder hours (late night / transition hours)
        if hour < 6.0 or hour >= 22.0:
            return 0.7
        # Off-peak hours
        return 0.35

    def _escalate(self, severity: int, congestion_score: float, best_priority: int) -> int:
        """Move a patient toward a higher priority when congestion is high.
        
        Note: Under SimPy priority resources, smaller numbers represent higher priority.
        Capping is achieved with max(best_priority, score), preventing the escalated priority
        score from crossing (being numerically lower than) the allowed best_priority ceiling.
        """

        # Severe congestion: try to boost priority by 2 steps, bounded by best_priority limit
        if congestion_score >= self.severe_congestion_threshold:
            return max(best_priority, severity - 2)
        # High congestion: try to boost priority by 1 step, bounded by best_priority limit
        if congestion_score >= self.high_congestion_threshold:
            return max(best_priority, severity - 1)
        # Normal operations: keep baseline ESI severity as priority
        return severity