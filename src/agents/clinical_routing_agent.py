"""Rule-based clinical routing decisions for the ED simulation."""

from __future__ import annotations

import logging
import random
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from agents.triage_agent import EDState
    from simulation.ed_simulation import Patient, RoutePlan

logger = logging.getLogger(__name__)


class ClinicalRoutingAgent:
    """Choose one permitted clinical route immediately after triage.

    The decision boundary is isolated in ``_decide`` so a future LLM
    implementation can replace the rule logic without changing ``plan``.
    """

    def __init__(self, sauv_capacity: int = 4) -> None:
        self.sauv_capacity = sauv_capacity
        self.fallback_count = 0
        self.fallback_events: list[str] = []

    def plan(self, patient: Patient, ed_state: EDState, rng: random.Random) -> RoutePlan:
        from simulation.ed_simulation import validate_route_plan

        try:
            decision = self._decide(patient, ed_state, rng)
            return validate_route_plan(patient.severity, decision)
        except Exception as exc:
            reason = f"clinical routing fallback: {exc}"
            self.fallback_count += 1
            self.fallback_events.append(reason)
            logger.warning(reason)
            from simulation.ed_simulation import StaticRoutingPolicy

            return StaticRoutingPolicy().plan(patient, rng)

    def _decide(self, patient: Patient, ed_state: EDState, rng: random.Random) -> RoutePlan:
        from simulation.ed_simulation import RoutePlan

        if patient.severity == 1:
            return RoutePlan("SAUV", "EXIT")
        if patient.severity == 2:
            if ed_state.sauv_beds_occupied < self.sauv_capacity:
                return RoutePlan("SAUV", "EXIT")
            return RoutePlan("BOX", "UHD")
        if patient.severity == 3:
            roll = rng.random()
            if roll < 0.40:
                return RoutePlan("BOX", "DESK")
            if roll < 0.60:
                return RoutePlan("BOX", "UHD")
            if roll < 0.70:
                return RoutePlan("BOX", "USR")
            return RoutePlan("BOX", "EXIT")
        if patient.severity == 4:
            roll = rng.random()
            if roll < 0.20:
                return RoutePlan("BOX", "DESK")
            if roll < 0.30:
                return RoutePlan("BOX", "USR")
            return RoutePlan("BOX", "EXIT")
        return RoutePlan("BOX", "EXIT")