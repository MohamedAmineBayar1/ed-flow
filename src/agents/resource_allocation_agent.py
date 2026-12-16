"""Rule-based resource allocation decisions for the ED simulation."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from agents.triage_agent import EDState
    from simulation.ed_simulation import Patient, RoutePlan

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ResourceAllocationDecision:
    """Describe whether to wait for or use an allowed alternative resource."""

    destination: str
    wait_for_resource: bool
    fallback_used: bool = False
    reason: str = ""


class ResourceAllocationAgent:
    """Select a primary resource without exceeding capacity or clinical rules."""

    def __init__(self, sauv_capacity: int = 4, box_capacity: int = 4) -> None:
        self.sauv_capacity = sauv_capacity
        self.box_capacity = box_capacity
        self.fallback_count = 0
        self.fallback_events: list[str] = []

    def allocate(
        self, patient: Patient, route: RoutePlan, ed_state: EDState
    ) -> ResourceAllocationDecision:
        try:
            decision = self._decide(patient, route, ed_state)
            self._validate(patient, route, decision)
            return decision
        except Exception as exc:
            reason = f"resource allocation fallback: {exc}"
            self.fallback_count += 1
            self.fallback_events.append(reason)
            logger.warning(reason)
            return ResourceAllocationDecision(
                destination=route.destination,
                wait_for_resource=True,
                fallback_used=True,
                reason=reason,
            )

    def _decide(self, patient: Patient, route: RoutePlan, ed_state: EDState) -> ResourceAllocationDecision:
        if route.destination == "SAUV":
            if patient.severity == 1:
                if ed_state.sauv_beds_occupied >= self.sauv_capacity:
                    logger.warning(
                        "severity 1 patient must wait: SAUV is at capacity; reassignment is forbidden"
                    )
                return ResourceAllocationDecision("SAUV", True, reason="severity 1 must wait for SAUV")
            if ed_state.sauv_beds_occupied >= self.sauv_capacity and patient.severity == 2:
                return ResourceAllocationDecision("BOX", True, reason="SAUV full; severity 2 uses BOX alternative")
            return ResourceAllocationDecision("SAUV", True, reason="SAUV available or required")
        return ResourceAllocationDecision("BOX", True, reason="BOX is the permitted primary resource")

    def _validate(self, patient: Patient, route: RoutePlan, decision: ResourceAllocationDecision) -> None:
        from simulation.ed_simulation import route_options_for_severity

        allowed, _ = route_options_for_severity(patient.severity)
        if decision.destination not in allowed:
            raise ValueError("allocation destination violates the severity routing rules")
        if route.destination == "SAUV" and patient.severity == 1 and decision.destination != "SAUV":
            raise ValueError("severity 1 cannot be reassigned away from SAUV")