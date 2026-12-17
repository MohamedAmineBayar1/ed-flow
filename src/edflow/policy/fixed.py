"""Guideline baseline: fixed FRENCH placement and strict level-then-arrival order."""

import random

from edflow.model.patient import fast_track_eligible
from edflow.model.patient import Patient
from edflow.model.triage import Level, RANK
from edflow.params import EDConfig
from edflow.sim.state import EDState, Move, PatientDecision


class FixedRulesPolicy:
    name = "fixed"
    supervise_interval: float | None = None

    def __init__(self, config: EDConfig | None = None, rng: random.Random | None = None):
        self.config = config or EDConfig.default()
        # The engine replaces this with its routing stream (see EDSimulation).
        self.rng = rng or random.Random(0)

    def on_arrival(self, p: Patient, s: EDState) -> PatientDecision:
        """Placement per §4.2."""
        if p.level is Level.L1:
            return PatientDecision("SAUV", 0.0, "level 1: SAUV")
        if p.level is Level.L2:
            if not p.stable:
                return PatientDecision("SAUV", 0.0, "level 2 unstable: SAUV")
            if self.rng.random() < self.config.probabilities.p_sauv_l2:
                return PatientDecision("SAUV", 0.0, "level 2: SAUV share")
            return PatientDecision("BOX", 0.0, "level 2 stable: box")
        if fast_track_eligible(p.level, p.simple_case, p.needs_stretcher):
            return PatientDecision("FAST_TRACK", 0.0, "level 5 or simple level 4: fast track")
        return PatientDecision("BOX", 0.0, f"level {p.level.value}: box")

    def priority(self, p: Patient, waited: float, s: EDState) -> float:
        """Strict level, then arrival order (higher is served first)."""
        return -(RANK[p.level] * 1e6 + p.arrival)

    def supervise(self, s: EDState, trigger: str) -> list[Move]:
        return []
