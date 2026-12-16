"""Discrete-event emergency department simulation built with SimPy.

The simulation models the full 8-phase ED pathway based on real operational
data from the supervisor:

    Inscription → Paiement → TRI (3 sub-steps) → Routing →
    SAUV / Box Médecin / DESK / UHD / USR → EXIT

Patients arrive according to a Poisson process and are assigned a 5-level
gravity code that determines both their routing through the department and
their maximum acceptable wait time.

Timing distributions use truncated Normal (mean + std) where the supervisor
provided both values, falling back to exponential where only a mean is given.
"""

from __future__ import annotations

from collections.abc import Callable
from itertools import groupby
from dataclasses import dataclass, field
from statistics import fmean
import random
from typing import Protocol

import simpy

from agents.triage_agent import (
    EDState,
    RuleBasedAdaptiveTriagePolicy,
    StaticTriagePolicy,
    TriagePolicy,
)


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Patient:
    """Represent a single ED patient moving through the simulation."""

    patient_id: int
    arrival_time: float
    severity: int  # gravity code 1-5


@dataclass(frozen=True)
class RoutePlan:
    """Represent the routing decision made after triage.

    The destination field controls the primary unit the patient is sent to
    after triage.  secondary_destination governs where the patient goes after
    the primary unit (only relevant for BOX patients).
    """

    destination: str  # "SAUV", "BOX", "EXIT"
    secondary_destination: str | None = None  # "DESK", "UHD", "USR", "EXIT"


PRIMARY_DESTINATIONS = {"SAUV", "BOX"}
SECONDARY_DESTINATIONS = {"DESK", "UHD", "USR", "EXIT"}


def route_options_for_severity(severity: int) -> tuple[set[str], set[str]]:
    """Return the permitted primary and secondary destinations for a severity."""

    if severity == 1:
        return {"SAUV"}, {"EXIT"}
    if severity == 2:
        return {"SAUV", "BOX"}, {"EXIT", "UHD"}
    if severity == 3:
        return {"BOX"}, {"DESK", "UHD", "USR", "EXIT"}
    if severity == 4:
        return {"BOX"}, {"DESK", "USR", "EXIT"}
    if severity == 5:
        return {"BOX"}, {"EXIT"}
    raise ValueError(f"Unsupported severity: {severity}")


def validate_route_plan(severity: int, route_plan: RoutePlan) -> RoutePlan:
    """Validate a route against the centralized severity constraints."""

    primary_options, secondary_options = route_options_for_severity(severity)
    secondary = route_plan.secondary_destination or "EXIT"
    if route_plan.destination not in primary_options:
        raise ValueError("primary destination violates the severity routing rules")
    if secondary not in secondary_options:
        raise ValueError("secondary destination violates the severity routing rules")
    return RoutePlan(route_plan.destination, secondary)


class RoutingPolicy(Protocol):
    """Define the interface used to decide post-triage routing."""

    def plan(self, patient: Patient, rng: random.Random) -> RoutePlan:
        """Return the next-step plan for a patient after triage."""


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class SimulationConfig:
    """Hold the tunable parameters for the ED simulation.

    All times are in **minutes**.  Where the supervisor provided mean + std,
    both are stored.  The gravity_max_delays tuple maps gravity code index
    (0-based) to the maximum acceptable delay before first medical contact.
    """

    run_length: float = 24 * 60.0  # 24 hours
    morning_arrival_rate_per_hour: float = 25.0
    evening_arrival_rate_per_hour: float = 17.0
    severity_weights: tuple[float, float, float, float, float] = (
        0.03,
        0.10,
        0.22,
        0.35,
        0.30,
    )

    # --- Gravity code max delays (minutes) ---
    # Code 1=0min, Code 2=15min, Code 3=30min, Code 4=60min, Code 5=120min
    gravity_max_delays: tuple[float, float, float, float, float] = (
        0.0, 15.0, 30.0, 60.0, 120.0,
    )

    # --- Registration phase ---
    inscription_op_mean: float = 5.0        # Topération inscription
    inscription_wait_mean: float = 5.0      # Tattente inscription
    inscription_op_std: float = 0.0         # no std provided
    payment_mean: float = 1.917             # 1min55sec
    payment_std: float = 0.5               # 30 seconds

    # --- Triage sub-steps ---
    tri1_mean: float = 1.0                  # Topération 1
    tri2_mean: float = 2.0                  # Topération 2
    tri3_mean: float = 1.0                  # Topération 3
    tri_wait_mean: float = 15.0             # Tattente TRI
    wait_for_tri2_mean: float = 16.6        # 16min36sec
    wait_for_tri2_std: float = 5.15         # 5min9sec

    # --- Box Médecin ---
    box_op_mean: float = 10.0               # Topération box
    box_wait_mean: float = 15.0             # Tattente box
    first_consult_mean: float = 6.6         # 6min36sec
    first_consult_std: float = 2.4          # 2min24sec
    consult_wait_mean: float = 12.383       # 12min23sec
    consult_wait_std: float = 3.7           # 3min42sec

    # --- Unit stay durations ---
    sauv_stay_mean: float = 90.0            # 1h30
    sauv_stay_max: float = 120.0            # 2h
    desk_stay_mean: float = 210.0           # 3h30
    desk_stay_max: float = 360.0            # 6h
    uhd_stay_mean: float = 1440.0           # 24h
    usr_stay_mean: float = 1440.0           # 24h (modeled as sink)

    # --- Resource capacities ---
    inscription_capacity: int = 2
    payment_capacity: int = 2
    triage_nurse_capacity: int = 3
    box_capacity: int = 4                   # doctor boxes
    sauv_capacity: int = 4
    desk_capacity: int = 10
    uhd_capacity: int = 6
    usr_capacity: int = 5

    # Legacy fields kept for backward compatibility / dashboard
    ed_bed_capacity: int = 10
    doctor_capacity: int = 4
    imaging_slot_capacity: int = 2
    admission_bed_capacity: int = 9
    ward_length_of_stay_mean: float = 300.0

    seed: int | None = 7


# ---------------------------------------------------------------------------
# Patient outcome
# ---------------------------------------------------------------------------

@dataclass
class PatientOutcome:
    """Capture the timestamps and outcomes for one simulated patient."""

    patient_id: int
    severity: int  # gravity code 1-5
    arrival_time: float

    # Registration
    inscription_start_time: float = 0.0
    inscription_end_time: float = 0.0
    payment_start_time: float = 0.0
    payment_end_time: float = 0.0

    # Triage sub-steps
    tri1_start_time: float = 0.0
    tri1_end_time: float = 0.0
    tri2_wait_start_time: float = 0.0
    tri2_start_time: float = 0.0
    tri2_end_time: float = 0.0
    tri3_start_time: float = 0.0
    tri3_end_time: float = 0.0

    # Box Médecin
    consult_wait_start_time: float = 0.0
    box_start_time: float = 0.0
    box_end_time: float = 0.0

    # Unit stays
    sauv_start_time: float | None = None
    sauv_end_time: float | None = None
    desk_start_time: float | None = None
    desk_end_time: float | None = None
    uhd_start_time: float | None = None
    uhd_end_time: float | None = None
    usr_start_time: float | None = None
    usr_end_time: float | None = None

    # Exit
    exit_time: float = 0.0

    # Routing info
    destination: str = ""              # primary: SAUV, BOX
    secondary_destination: str = ""    # after BOX: DESK, UHD, USR, EXIT
    triage_priority: int = 5

    # Delay compliance
    gravity_max_delay: float = 0.0
    first_medical_contact_time: float = 0.0
    delay_compliant: bool = True

    @property
    def time_to_triage(self) -> float:
        """Return the time from arrival to first triage step."""
        return self.tri1_start_time - self.arrival_time

    @property
    def time_to_first_medical_contact(self) -> float:
        """Return the time from arrival to first medical contact (box or SAUV)."""
        return self.first_medical_contact_time - self.arrival_time

    @property
    def registration_duration(self) -> float:
        """Return total time spent in inscription + payment."""
        return self.payment_end_time - self.inscription_start_time

    @property
    def triage_duration(self) -> float:
        """Return total time spent in the 3 triage sub-steps including waits."""
        return self.tri3_end_time - self.tri1_start_time

    @property
    def length_of_stay(self) -> float:
        """Return the total ED length of stay from arrival to exit."""
        return self.exit_time - self.arrival_time


# ---------------------------------------------------------------------------
# Utilization tracking
# ---------------------------------------------------------------------------

@dataclass
class UtilizationTracker:
    """Track time-weighted utilization for a SimPy resource."""

    name: str
    capacity: int
    busy_units: int = 0
    busy_time: float = 0.0
    _last_update_time: float = 0.0

    def update(self, now: float) -> None:
        """Accumulate busy time up to the given simulation clock value."""

        elapsed = now - self._last_update_time
        if elapsed < 0:
            raise ValueError("Simulation time cannot move backwards.")
        self.busy_time += self.busy_units * elapsed
        self._last_update_time = now

    def acquire(self, now: float, units: int = 1) -> None:
        """Record that one or more resource units were taken into use."""

        self.update(now)
        self.busy_units += units
        if self.busy_units > self.capacity:
            raise ValueError(f"{self.name} exceeded its configured capacity.")

    def release(self, now: float, units: int = 1) -> None:
        """Record that one or more resource units were returned to the pool."""

        self.update(now)
        self.busy_units -= units
        if self.busy_units < 0:
            raise ValueError(f"{self.name} dropped below zero busy units.")

    def utilization(self, now: float) -> float:
        """Return the utilization fraction at the current simulation time."""

        self.update(now)
        if self.capacity <= 0 or now <= 0:
            return 0.0
        return self.busy_time / (self.capacity * now)


# ---------------------------------------------------------------------------
# Simulation result
# ---------------------------------------------------------------------------

@dataclass
class SimulationResult:
    """Store the outputs produced by a simulation run."""

    patients: list[PatientOutcome] = field(default_factory=list)
    decision_events: list[dict] = field(default_factory=list)
    resource_utilization: dict[str, float] = field(default_factory=dict)
    summary: dict[str, float | dict[int, float]] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Routing policy
# ---------------------------------------------------------------------------

class StaticRoutingPolicy:
    """Apply a fixed, gravity-based routing policy after triage.

    Routing rules (based on supervisor's cycle):
      - Code 1  → SAUV (100%)
      - Code 2  → SAUV (70%) or BOX (30%)
      - Code 3  → BOX then DESK (50%) / UHD (20%) / EXIT (30%)
      - Code 4  → BOX then DESK (30%) / EXIT (70%)
      - Code 5  → BOX then EXIT (100%)
    """

    def plan(self, patient: Patient, rng: random.Random) -> RoutePlan:
        """Return the routing plan based on gravity code."""

        return validate_route_plan(patient.severity, self._plan(patient, rng))

    def _plan(self, patient: Patient, rng: random.Random) -> RoutePlan:
        """Apply the unchanged baseline routing probabilities."""

        sev = patient.severity

        if sev == 1:
            return RoutePlan(destination="SAUV", secondary_destination="EXIT")

        if sev == 2:
            if rng.random() < 0.70:
                return RoutePlan(destination="SAUV", secondary_destination="EXIT")
            return RoutePlan(destination="BOX", secondary_destination="UHD")

        if sev == 3:
            roll = rng.random()
            if roll < 0.40:
                return RoutePlan(destination="BOX", secondary_destination="DESK")
            if roll < 0.60:
                return RoutePlan(destination="BOX", secondary_destination="UHD")
            if roll < 0.70:
                return RoutePlan(destination="BOX", secondary_destination="USR")
            return RoutePlan(destination="BOX", secondary_destination="EXIT")

        if sev == 4:
            roll = rng.random()
            if roll < 0.20:
                return RoutePlan(destination="BOX", secondary_destination="DESK")
            if roll < 0.30:
                return RoutePlan(destination="BOX", secondary_destination="USR")
            return RoutePlan(destination="BOX", secondary_destination="EXIT")

        # Code 5
        return RoutePlan(destination="BOX", secondary_destination="EXIT")


# ---------------------------------------------------------------------------
# Main simulation engine
# ---------------------------------------------------------------------------

class EmergencyDepartmentSimulation:
    """Run a discrete-event model of an emergency department in SimPy.

    Implements the full 8-phase patient cycle:
        Inscription → Paiement → TRI (×3) → Route → SAUV/BOX → DESK/UHD/USR → EXIT
    """

    def __init__(
        self,
        config: SimulationConfig | None = None,
        routing_policy: RoutingPolicy | None = None,
        triage_policy: TriagePolicy | None = None,
        clinical_routing_agent=None,
        resource_allocation_agent=None,
        rng: random.Random | None = None,
    ) -> None:
        """Create a simulation instance with resources, policy, and randomness."""

        self.config = config or SimulationConfig()
        self.routing_policy = routing_policy or StaticRoutingPolicy()
        self.triage_policy = triage_policy or StaticTriagePolicy()
        self.clinical_routing_agent = clinical_routing_agent
        self.resource_allocation_agent = resource_allocation_agent
        self.rng = rng or random.Random(self.config.seed)
        self.env = simpy.Environment()

        # --- SimPy resources ---
        # Registration
        self.inscription_desks = simpy.Resource(
            self.env, capacity=self.config.inscription_capacity
        )
        self.payment_desks = simpy.Resource(
            self.env, capacity=self.config.payment_capacity
        )

        # Triage
        self.triage_nurses = simpy.Resource(
            self.env, capacity=self.config.triage_nurse_capacity
        )

        # Box Médecin (priority by gravity code)
        self.box_medecin = simpy.PriorityResource(
            self.env, capacity=self.config.box_capacity
        )

        # Units
        self.sauv_beds = simpy.PriorityResource(
            self.env, capacity=self.config.sauv_capacity
        )
        self.desk_beds = simpy.Resource(
            self.env, capacity=self.config.desk_capacity
        )
        self.uhd_beds = simpy.Resource(
            self.env, capacity=self.config.uhd_capacity
        )
        self.usr_beds = simpy.Resource(
            self.env, capacity=self.config.usr_capacity
        )

        # Legacy resources kept for backward compatibility
        self.ed_beds = simpy.PriorityResource(
            self.env, capacity=self.config.ed_bed_capacity
        )
        self.doctors = simpy.Resource(self.env, capacity=self.config.doctor_capacity)
        self.imaging_slots = simpy.Resource(
            self.env, capacity=self.config.imaging_slot_capacity
        )
        self.admission_beds = simpy.Resource(
            self.env, capacity=self.config.admission_bed_capacity
        )

        # --- Utilization trackers ---
        self.trackers = {
            "inscription_desks": UtilizationTracker(
                "inscription_desks", self.config.inscription_capacity
            ),
            "payment_desks": UtilizationTracker(
                "payment_desks", self.config.payment_capacity
            ),
            "triage_nurses": UtilizationTracker(
                "triage_nurses", self.config.triage_nurse_capacity
            ),
            "box_medecin": UtilizationTracker(
                "box_medecin", self.config.box_capacity
            ),
            "sauv_beds": UtilizationTracker(
                "sauv_beds", self.config.sauv_capacity
            ),
            "desk_beds": UtilizationTracker(
                "desk_beds", self.config.desk_capacity
            ),
            "uhd_beds": UtilizationTracker(
                "uhd_beds", self.config.uhd_capacity
            ),
            "usr_beds": UtilizationTracker(
                "usr_beds", self.config.usr_capacity
            ),
        }

        self.patients: list[PatientOutcome] = []
        self.decision_events: list[dict] = []
        self.max_queue_length = 0
        self._next_patient_id = 1

    def _record_event(self, patient_id: int, event_type: str, **details) -> None:
        """Record one chronological patient-flow event for replay and audit views."""
        self.decision_events.append({
            "time": float(self.env.now),
            "patient_id": patient_id,
            "event": event_type,
            **details,
        })

    # -------------------------------------------------------------------
    # Run
    # -------------------------------------------------------------------

    def run(self, until: float | None = None) -> SimulationResult:
        """Execute the full simulation and return the recorded outputs."""

        horizon = until if until is not None else self.config.run_length
        self.env.process(self._patient_arrival_generator(self.env))
        self.env.run(until=horizon)
        self._finalize_trackers(self.env.now)
        return self.build_result(self.env.now)

    # -------------------------------------------------------------------
    # Arrivals
    # -------------------------------------------------------------------

    def _patient_arrival_generator(self, env: simpy.Environment) -> None:
        """Create patients using a Poisson arrival process with exponential gaps."""

        while True:
            interarrival = self._sample_interarrival_time(self.rng)
            yield self.env.timeout(interarrival)
            if self.env.now > self.config.run_length:
                break
            patient = self._create_patient(self.env.now)
            self._record_event(patient.patient_id, "arrival", severity=patient.severity)
            self.env.process(self.patient_flow(patient))

    def _sample_interarrival_time(self, rng: random.Random) -> float:
        """Sample the time until the next patient arrives based on the current period."""
        # Convert absolute sim time to time-of-day (0 to 24 hours)
        current_hour = (self.env.now / 60.0) % 24
        
        # Period 0 (Matin): 0 to 12 hours from start
        # Period 1 (Soir): 12 to 24 hours from start
        if current_hour < 12.0:
            rate = self.config.morning_arrival_rate_per_hour
        else:
            rate = self.config.evening_arrival_rate_per_hour
            
        rate_per_minute = rate / 60.0
        return rng.expovariate(rate_per_minute)

    # -------------------------------------------------------------------
    # Full 8-phase patient flow
    # -------------------------------------------------------------------

    def patient_flow(self, patient: Patient) -> simpy.events.Event:
        """Run one patient through the full 8-phase ED cycle.

        Phases:
          1. Inscription (registration desk)
          2. Paiement (payment desk)
          3. TRI Phase 1 → wait → TRI Phase 2 → TRI Phase 3
          4. Gravity-based routing
          5. SAUV or Box Médecin
          6. Secondary: DESK, UHD, USR, or direct EXIT
          7. EXIT
        """

        outcome = PatientOutcome(
            patient_id=patient.patient_id,
            severity=patient.severity,
            arrival_time=patient.arrival_time,
        )

        # ---- Phase 1: Inscription ----
        with self.inscription_desks.request() as req:
            yield req
            self.trackers["inscription_desks"].acquire(self.env.now)
            try:
                outcome.inscription_start_time = self.env.now
                duration = self._sample_normal(
                    self.config.inscription_op_mean,
                    self.config.inscription_op_std,
                )
                yield self.env.timeout(duration)
                outcome.inscription_end_time = self.env.now
            finally:
                self.trackers["inscription_desks"].release(self.env.now)

        # ---- Phase 2: Paiement ----
        with self.payment_desks.request() as req:
            yield req
            self.trackers["payment_desks"].acquire(self.env.now)
            try:
                outcome.payment_start_time = self.env.now
                duration = self._sample_normal(
                    self.config.payment_mean,
                    self.config.payment_std,
                )
                yield self.env.timeout(duration)
                outcome.payment_end_time = self.env.now
            finally:
                self.trackers["payment_desks"].release(self.env.now)

        # ---- Phase 3: TRI (3 sub-steps) ----
        # TRI 1: classification des fiches
        with self.triage_nurses.request() as req:
            yield req
            self.trackers["triage_nurses"].acquire(self.env.now)
            try:
                self._record_event(patient.patient_id, "triage_start", severity=patient.severity)
                outcome.tri1_start_time = self.env.now
                yield self.env.timeout(self.config.tri1_mean)
                outcome.tri1_end_time = self.env.now
            finally:
                self.trackers["triage_nurses"].release(self.env.now)

        # Wait for TRI 2 (16min36s ± 5min9s)
        outcome.tri2_wait_start_time = self.env.now
        wait_duration = self._sample_normal(
            self.config.wait_for_tri2_mean,
            self.config.wait_for_tri2_std,
        )
        yield self.env.timeout(wait_duration)

        # TRI 2: mesure des paramètres
        with self.triage_nurses.request() as req:
            yield req
            self.trackers["triage_nurses"].acquire(self.env.now)
            try:
                outcome.tri2_start_time = self.env.now
                yield self.env.timeout(self.config.tri2_mean)
                outcome.tri2_end_time = self.env.now
            finally:
                self.trackers["triage_nurses"].release(self.env.now)

        # TRI 3: orientation du patient
        with self.triage_nurses.request() as req:
            yield req
            self.trackers["triage_nurses"].acquire(self.env.now)
            try:
                outcome.tri3_start_time = self.env.now
                yield self.env.timeout(self.config.tri3_mean)
                outcome.tri3_end_time = self.env.now
            finally:
                self.trackers["triage_nurses"].release(self.env.now)

        # ---- Triage priority assignment ----
        ed_state = self._build_ed_state()
        self.max_queue_length = max(
            self.max_queue_length, ed_state.current_queue_length
        )
        # TEMP DEBUG: print the policy class and EDState snapshot before assigning priority
        try:
            policy_name = self.triage_policy.__class__.__name__
        except Exception:
            policy_name = str(self.triage_policy)
        print(f"[DEBUG] assign_priority() called for policy={policy_name} with EDState=" + str(ed_state))
        triage_priority = self.triage_policy.assign_priority(patient, ed_state)
        outcome.triage_priority = triage_priority
        self._record_event(
            patient.patient_id,
            "triage_decision",
            severity=patient.severity,
            priority=triage_priority,
        )

        # ---- Gravity-based routing, once immediately after triage ----
        if self.clinical_routing_agent is None:
            route_plan = self.routing_policy.plan(patient, self.rng)
        else:
            route_plan = self.clinical_routing_agent.plan(patient, ed_state, self.rng)

        self._record_event(
            patient.patient_id,
            "routing_decision",
            destination=route_plan.destination,
            secondary_destination=route_plan.secondary_destination or "EXIT",
        )

        if self.resource_allocation_agent is not None:
            allocation = self.resource_allocation_agent.allocate(patient, route_plan, ed_state)
            self._record_event(
                patient.patient_id,
                "allocation_decision",
                proposed_destination=route_plan.destination,
                destination=allocation.destination,
                wait_for_resource=allocation.wait_for_resource,
            )
            if allocation.destination != route_plan.destination:
                route_plan = RoutePlan(
                    destination=allocation.destination,
                    secondary_destination=("UHD" if allocation.destination == "BOX" and patient.severity == 2 else route_plan.secondary_destination),
                )
        outcome.destination = route_plan.destination
        outcome.secondary_destination = route_plan.secondary_destination or "EXIT"
        outcome.gravity_max_delay = self.config.gravity_max_delays[patient.severity - 1]

        # ---- Phase 4+: Route to destination ----
        if route_plan.destination == "SAUV":
            yield from self._phase_sauv(patient, outcome, triage_priority)
        elif route_plan.destination == "BOX":
            yield from self._phase_box(patient, outcome, triage_priority)

        # ---- Secondary destination (after BOX) ----
        secondary = route_plan.secondary_destination or "EXIT"
        if secondary == "DESK":
            yield from self._phase_desk(outcome)
        elif secondary == "UHD":
            yield from self._phase_uhd(outcome)
        elif secondary == "USR":
            yield from self._phase_usr(outcome)

        # ---- EXIT ----
        outcome.exit_time = self.env.now
        self._record_event(
            patient.patient_id,
            "exit",
            destination=outcome.destination,
            secondary_destination=outcome.secondary_destination,
        )

        # ---- Delay compliance ----
        if outcome.gravity_max_delay == 0:
            # Code 1: must have immediate contact
            outcome.delay_compliant = (
                outcome.time_to_first_medical_contact <= 1.0  # 1-min tolerance
            )
        else:
            outcome.delay_compliant = (
                outcome.time_to_first_medical_contact <= outcome.gravity_max_delay
            )

        self.patients.append(outcome)

    # -------------------------------------------------------------------
    # Phase implementations
    # -------------------------------------------------------------------

    def _phase_sauv(
        self, patient: Patient, outcome: PatientOutcome, priority: int
    ) -> simpy.events.Event:
        """SAUV: réanimation, examens. Stay 1h30 mean, max 2h."""

        with self.sauv_beds.request(priority=priority) as req:
            yield req
            self.trackers["sauv_beds"].acquire(self.env.now)
            try:
                self._record_event(patient.patient_id, "resource_entry", resource="SAUV")
                outcome.sauv_start_time = self.env.now
                outcome.first_medical_contact_time = self.env.now
                stay = min(
                    self._sample_service_time(self.config.sauv_stay_mean),
                    self.config.sauv_stay_max,
                )
                yield self.env.timeout(stay)
                outcome.sauv_end_time = self.env.now
            finally:
                self.trackers["sauv_beds"].release(self.env.now)

    def _phase_box(
        self, patient: Patient, outcome: PatientOutcome, priority: int
    ) -> simpy.events.Event:
        """Box Médecin: wait for consultation, then entretien + examen."""

        # Wait for consultation (12min23s ± 3min42s)
        outcome.consult_wait_start_time = self.env.now
        wait = self._sample_normal(
            self.config.consult_wait_mean,
            self.config.consult_wait_std,
        )
        yield self.env.timeout(wait)

        # Acquire box
        with self.box_medecin.request(priority=priority) as req:
            yield req
            self.trackers["box_medecin"].acquire(self.env.now)
            try:
                self._record_event(patient.patient_id, "resource_entry", resource="BOX")
                outcome.box_start_time = self.env.now
                outcome.first_medical_contact_time = self.env.now

                # First consultation (6min36s ± 2min24s)
                consult_duration = self._sample_normal(
                    self.config.first_consult_mean,
                    self.config.first_consult_std,
                )
                yield self.env.timeout(consult_duration)

                # Additional box operation time (10min total including consult overhead)
                remaining_op = max(
                    0.0,
                    self.config.box_op_mean - consult_duration,
                )
                if remaining_op > 0:
                    yield self.env.timeout(remaining_op)

                outcome.box_end_time = self.env.now
            finally:
                self.trackers["box_medecin"].release(self.env.now)

    def _phase_desk(self, outcome: PatientOutcome) -> simpy.events.Event:
        """DESK: bilans, surveillance, consultations. Stay 3h30 mean, max 6h."""

        with self.desk_beds.request() as req:
            yield req
            self.trackers["desk_beds"].acquire(self.env.now)
            try:
                self._record_event(outcome.patient_id, "resource_entry", resource="DESK")
                outcome.desk_start_time = self.env.now
                stay = min(
                    self._sample_service_time(self.config.desk_stay_mean),
                    self.config.desk_stay_max,
                )
                yield self.env.timeout(stay)
                outcome.desk_end_time = self.env.now
            finally:
                self.trackers["desk_beds"].release(self.env.now)

    def _phase_uhd(self, outcome: PatientOutcome) -> simpy.events.Event:
        """UHCD: surveillance et contrôle du patient. Stay >24h."""

        with self.uhd_beds.request() as req:
            yield req
            self.trackers["uhd_beds"].acquire(self.env.now)
            try:
                self._record_event(outcome.patient_id, "resource_entry", resource="UHD")
                outcome.uhd_start_time = self.env.now
                # Cap at simulation run length to avoid infinite stays
                stay = min(
                    self._sample_service_time(self.config.uhd_stay_mean),
                    self.config.run_length * 0.5,
                )
                yield self.env.timeout(stay)
                outcome.uhd_end_time = self.env.now
            finally:
                self.trackers["uhd_beds"].release(self.env.now)

    def _phase_usr(self, outcome: PatientOutcome) -> simpy.events.Event:
        """USR: installation, examen, prescription. Stay >24h (modeled as sink)."""

        with self.usr_beds.request() as req:
            yield req
            self.trackers["usr_beds"].acquire(self.env.now)
            try:
                self._record_event(outcome.patient_id, "resource_entry", resource="USR")
                outcome.usr_start_time = self.env.now
                # USR is a long-term unit; cap stay to avoid unbounded simulation
                stay = min(
                    self._sample_service_time(self.config.usr_stay_mean),
                    self.config.run_length * 0.5,
                )
                yield self.env.timeout(stay)
                outcome.usr_end_time = self.env.now
            finally:
                self.trackers["usr_beds"].release(self.env.now)

    # -------------------------------------------------------------------
    # ED state snapshot
    # -------------------------------------------------------------------

    def _build_ed_state(self) -> EDState:
        """Build an EDState snapshot of current resource occupancy."""

        return EDState(
            current_queue_length=(
                len(self.box_medecin.queue)
                + len(self.sauv_beds.queue)
            ),
            ed_beds_occupied=len(self.ed_beds.users),
            doctors_occupied=len(self.box_medecin.users),
            imaging_slots_occupied=len(self.imaging_slots.users),
            admission_beds_occupied=len(self.admission_beds.users),
            time_of_day=self.env.now / 60.0,  # convert to hours
            inscription_desks_occupied=len(self.inscription_desks.users),
            payment_desks_occupied=len(self.payment_desks.users),
            sauv_beds_occupied=len(self.sauv_beds.users),
            desk_beds_occupied=len(self.desk_beds.users),
            uhd_beds_occupied=len(self.uhd_beds.users),
            usr_beds_occupied=len(self.usr_beds.users),
        )

    # -------------------------------------------------------------------
    # Sampling helpers
    # -------------------------------------------------------------------

    def _create_patient(self, arrival_time: float) -> Patient:
        """Create a patient object with a sampled 5-level gravity code."""

        severity = self._sample_severity()
        patient = Patient(
            patient_id=self._next_patient_id,
            arrival_time=arrival_time,
            severity=severity,
        )
        self._next_patient_id += 1
        return patient

    def _sample_severity(self) -> int:
        """Sample a gravity code from the configured distribution."""

        return self.rng.choices(
            population=[1, 2, 3, 4, 5],
            weights=self.config.severity_weights,
            k=1,
        )[0]

    def _sample_service_time(self, mean_minutes: float) -> float:
        """Sample a positive service duration with the supplied mean (exponential)."""

        if mean_minutes <= 0:
            raise ValueError("Service time means must be positive.")
        return self.rng.expovariate(1.0 / mean_minutes)

    def _sample_normal(self, mean: float, std: float) -> float:
        """Sample a positive duration from a Normal distribution.

        If std is zero or negative, returns the mean directly.
        The result is clamped to [0.1, ∞) to ensure positive durations.
        """

        if std <= 0:
            return max(0.1, mean)
        value = self.rng.gauss(mean, std)
        return max(0.1, value)  # ensure positive

    # -------------------------------------------------------------------
    # Finalization
    # -------------------------------------------------------------------

    def _finalize_trackers(self, now: float) -> None:
        """Close out utilization tracking at the end of the run."""

        for tracker in self.trackers.values():
            tracker.update(now)

    def build_result(self, now: float) -> SimulationResult:
        """Assemble the simulation result, including patient-level and aggregate metrics."""

        resource_utilization = {
            name: tracker.utilization(now) for name, tracker in self.trackers.items()
        }
        summary = self._build_summary()
        return SimulationResult(
            patients=list(self.patients),
            decision_events=list(sorted(self.decision_events, key=lambda event: event["time"])),
            resource_utilization=resource_utilization,
            summary=summary,
        )

    def _build_summary(self) -> dict[str, float | dict[int, float]]:
        """Compute aggregate performance metrics from the recorded patient outcomes."""

        if not self.patients:
            return {
                "patients_completed": 0.0,
                "mean_time_to_triage": 0.0,
                "mean_length_of_stay": 0.0,
                "mean_time_to_first_medical_contact": 0.0,
                "mean_registration_duration": 0.0,
                "mean_triage_duration": 0.0,
                "delay_compliance_rate": 0.0,
                "max_queue_length": 0.0,
                "sauv_patient_count": 0.0,
                "box_patient_count": 0.0,
                "desk_patient_count": 0.0,
                "uhd_patient_count": 0.0,
                "usr_patient_count": 0.0,
                "mean_time_to_triage_by_severity": {
                    severity: 0.0 for severity in range(1, 6)
                },
                "mean_length_of_stay_by_severity": {
                    severity: 0.0 for severity in range(1, 6)
                },
                "delay_compliance_by_severity": {
                    severity: 0.0 for severity in range(1, 6)
                },
            }

        triage_times = [p.time_to_triage for p in self.patients]
        lengths_of_stay = [p.length_of_stay for p in self.patients]
        first_contact_times = [p.time_to_first_medical_contact for p in self.patients]
        registration_durations = [p.registration_duration for p in self.patients]
        triage_durations = [p.triage_duration for p in self.patients]
        compliant_count = sum(1 for p in self.patients if p.delay_compliant)

        # Route counts
        sauv_count = sum(1 for p in self.patients if p.destination == "SAUV")
        box_count = sum(1 for p in self.patients if p.destination == "BOX")
        desk_count = sum(
            1 for p in self.patients if p.secondary_destination == "DESK"
        )
        uhd_count = sum(
            1 for p in self.patients if p.secondary_destination == "UHD"
        )
        usr_count = sum(
            1 for p in self.patients if p.secondary_destination == "USR"
        )

        def _mean_by_severity(
            values_by_patient: Callable[[PatientOutcome], float],
        ) -> dict[int, float]:
            grouped_patients = sorted(self.patients, key=lambda p: p.severity)
            result: dict[int, float] = {sev: 0.0 for sev in range(1, 6)}
            for severity, patients in groupby(
                grouped_patients, key=lambda p: p.severity
            ):
                severity_values = [values_by_patient(p) for p in patients]
                result[severity] = fmean(severity_values)
            return result

        def _compliance_by_severity() -> dict[int, float]:
            grouped = sorted(self.patients, key=lambda p: p.severity)
            result: dict[int, float] = {sev: 0.0 for sev in range(1, 6)}
            for severity, patients in groupby(
                grouped, key=lambda p: p.severity
            ):
                plist = list(patients)
                if plist:
                    result[severity] = (
                        sum(1 for p in plist if p.delay_compliant) / len(plist)
                    )
            return result

        return {
            "patients_completed": float(len(self.patients)),
            "mean_time_to_triage": fmean(triage_times),
            "mean_length_of_stay": fmean(lengths_of_stay),
            "mean_time_to_first_medical_contact": fmean(first_contact_times),
            "mean_registration_duration": fmean(registration_durations),
            "mean_triage_duration": fmean(triage_durations),
            "delay_compliance_rate": compliant_count / len(self.patients),
            "max_queue_length": float(self.max_queue_length),
            "sauv_patient_count": float(sauv_count),
            "box_patient_count": float(box_count),
            "desk_patient_count": float(desk_count),
            "uhd_patient_count": float(uhd_count),
            "usr_patient_count": float(usr_count),
            "mean_time_to_triage_by_severity": _mean_by_severity(
                lambda p: p.time_to_triage
            ),
            "mean_length_of_stay_by_severity": _mean_by_severity(
                lambda p: p.length_of_stay
            ),
            "delay_compliance_by_severity": _compliance_by_severity(),
        }


# ---------------------------------------------------------------------------
# Convenience runner
# ---------------------------------------------------------------------------

def run_ed_simulation(
    config: SimulationConfig | None = None,
    routing_policy: RoutingPolicy | None = None,
    triage_policy: TriagePolicy | None = None,
    clinical_routing_agent=None,
    resource_allocation_agent=None,
    rng: random.Random | None = None,
    until: float | None = None,
) -> SimulationResult:
    """Run the ED simulation with optional configuration overrides.

    This convenience wrapper is useful when you want a one-line entry point, but
    the underlying :class:`EmergencyDepartmentSimulation` remains the main
    integration point for future routing changes.
    """

    simulation = EmergencyDepartmentSimulation(
        config=config,
        routing_policy=routing_policy,
        triage_policy=triage_policy,
        clinical_routing_agent=clinical_routing_agent,
        resource_allocation_agent=resource_allocation_agent,
        rng=rng,
    )
    return simulation.run(until=until)
