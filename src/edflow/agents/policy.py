"""LangGraph-backed patient routing policy."""

import random
from typing import Literal

from edflow.agents.patient_graph import build_patient_graph, _fast_track_eligible, _has_free
from edflow.agents.scoring import priority_score
from edflow.model.patient import Patient
from edflow.params import EDConfig
from edflow.policy.fixed import FixedRulesPolicy
from edflow.sim.state import EDState, Move, PatientDecision
from edflow.agents.supervisor_graph import build_supervisor_graph
from edflow.model.triage import Level, TARGET_MIN


class AgentPolicy:
    name = "agents"

    def __init__(self, cfg: EDConfig, mode: Literal["apply", "suggest"] = "apply", explainer=None,
                 routing=None):
        self.config = cfg
        self.mode = mode
        self.explainer = explainer
        self._rng = random.Random(0)
        self._fixed_policy = FixedRulesPolicy(cfg, self._rng)
        def guideline_routing(state):
            decision = self._fixed_policy.on_arrival(state["patient"], state["ed_state"])
            return {"placement": decision.placement, "reason": decision.reason}
        self.graph = build_patient_graph(cfg, routing=routing or guideline_routing, fixed_policy=self._fixed_policy)
        self.supervisor_graph = build_supervisor_graph(cfg)
        self._calm_since = None
        self.last_fired = []
        self._last_seen_time = None
        self._triage_post_opened_at = None
        self._lend_since = None

    def note_move_applied(self, move: Move, now: float) -> None:
        if move.kind == "open_triage_post":
            self._triage_post_opened_at = now
        elif move.kind == "close_triage_post":
            self._triage_post_opened_at = None
        elif move.kind == "lend_bed" and move.params.get("from") == "SAUV":
            self._lend_since = now
        elif move.kind == "return_bed" and move.params.get("direction") == "SAUV->UHCD":
            self._lend_since = None

    @property
    def rng(self):
        return self._rng

    @rng.setter
    def rng(self, value):
        self._rng = value
        if hasattr(self, "_fixed_policy"):
            self._fixed_policy.rng = value

    @property
    def supervise_interval(self):
        return self.config.supervisor.interval

    def on_arrival(self, p: Patient, s: EDState) -> PatientDecision:
        result = self.graph.invoke({"patient": p, "ed_state": s})
        return PatientDecision(result["placement"], result["score"], result["reason"])

    def priority(self, p: Patient, waited: float, s: EDState) -> float:
        if p.level is Level.L1:
            return float("inf")
        route_free = _fast_track_eligible(p) and _has_free(s, "FAST_TRACK")
        return priority_score(p.level, waited, route_free, self.config.scoring)

    def supervise(self, s: EDState, trigger: str) -> list[Move]:
        if self._last_seen_time is not None and s.now < self._last_seen_time:
            self._calm_since = None
            self._triage_post_opened_at = None
            self._lend_since = None
        self._last_seen_time = s.now
        if s.extra_triage_posts and self._triage_post_opened_at is None:
            self._triage_post_opened_at = s.now
        if "SAUV->UHCD" in s.lent and self._lend_since is None:
            self._lend_since = s.now
        if "SAUV->UHCD" not in s.lent:
            self._lend_since = None
        d = s.door_to_doctor_recent
        calm = s.team_triage_on and all(
            d.get(k) is None or d[k] <= TARGET_MIN[Level.L2 if k == "2" else Level.L3A]
            for k in ("2", "3A", "3B")
        )
        if not calm: self._calm_since = None
        elif self._calm_since is None: self._calm_since = s.now
        result = self.supervisor_graph.invoke({"ed_state": s, "trigger": trigger, "calm_since": self._calm_since,
                                               "triage_post_opened_at": self._triage_post_opened_at,
                                               "lend_since": self._lend_since})
        self.last_fired = result["fired"]
        return result["approved"]
