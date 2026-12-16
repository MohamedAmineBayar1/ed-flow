"""Compiled, deterministic per-patient routing graph."""

from typing import TypedDict, Callable

from langgraph.graph import END, StateGraph

from edflow.agents.guardrails import check_decision
from edflow.agents.scoring import priority_score
from edflow.model.patient import Patient
from edflow.model.triage import Level
from edflow.params import EDConfig
from edflow.policy.fixed import FixedRulesPolicy
from edflow.sim.state import EDState, PatientDecision


class PatientGraphState(TypedDict, total=False):
    patient: Patient
    ed_state: EDState
    level: Level
    score: float
    placement: str
    reason: str
    approved: bool
    rejection: str


def _fast_track_eligible(p: Patient) -> bool:
    return p.level is Level.L5 or (p.level is Level.L4 and p.simple_case and not p.needs_stretcher)


def _has_free(s: EDState, unit: str) -> bool:
    used, capacity = s.occupancy.get(unit, (0, 0))
    return used < capacity


def build_patient_graph(cfg: EDConfig, routing: Callable | None = None, fixed_policy=None, explainer=None):
    """Build the compiled graph once; routing override is a test/integration seam."""
    def triage(state: PatientGraphState):
        p, s = state["patient"], state["ed_state"]
        eligible = _fast_track_eligible(p) and _has_free(s, "FAST_TRACK")
        return {"level": p.level,
                "score": priority_score(p.level, 0, eligible, cfg.scoring)}

    def default_routing(state: PatientGraphState):
        p, s, level = state["patient"], state["ed_state"], state["level"]
        sauv_used, sauv_capacity = s.occupancy.get("SAUV", (0, 0))
        sauv_free = sauv_capacity - sauv_used
        sauv_reserve = cfg.supervisor.sauv_l1_reserve
        if level is Level.L1 or (level is Level.L2 and not p.stable):
            unit, reason = "SAUV", f"level {level.value}" + (" unstable" if level is Level.L2 else "") + ": SAUV"
        elif level is Level.L2:
            unit, reason = (("SAUV", f"level 2: SAUV available above L1 reserve {sauv_reserve}") if sauv_free > sauv_reserve else
                            ("BOX", "level 2 stable: box"))
        elif level is Level.L3A and not p.stable:
            unit, reason = (("SAUV", f"level 3A unstable: SAUV available above L1 reserve {sauv_reserve}")
                            if sauv_free > sauv_reserve else
                            ("BOX", "level 3A unstable: SAUV beds reserved for L1"))
        elif level is Level.L5 or (level is Level.L4 and p.simple_case and not p.needs_stretcher):
            ft_waiting = sum(w.stage == "fast_track" for w in s.waiting)
            if (level is Level.L4 and ft_waiting >= cfg.supervisor.fast_track_waiting_threshold
                    and _has_free(s, "BOX")):
                unit, reason = "BOX", "level 4 simple: box congestion"
            else:
                unit, reason = "FAST_TRACK", f"level {level.value}: fast track"
        else:
            unit, reason = "BOX", f"level {level.value}: box"
        return {"placement": unit, "reason": reason}

    route = routing or default_routing

    def resource(state: PatientGraphState):
        unit = state["placement"]
        if unit != "SAUV" and s_capacity_zero(state["ed_state"], unit):
            ok, _ = check_decision(state["patient"], PatientDecision("BOX", state["score"], state.get("reason", "") ),
                                   state["ed_state"], cfg=cfg.scoring)
            if ok:
                return {"placement": "BOX", "reason": state["reason"] + "; unavailable unit: BOX fallback"}
        return {}

    fixed = fixed_policy or FixedRulesPolicy(cfg)

    def guardrail(state: PatientGraphState):
        d = PatientDecision(state["placement"], state["score"], state.get("reason", ""))
        ok, rejection = check_decision(state["patient"], d, state["ed_state"], cfg=cfg.scoring)
        if ok:
            return {"approved": True, "rejection": ""}
        fallback = fixed.on_arrival(state["patient"], state["ed_state"])
        fallback_ok, _ = check_decision(state["patient"], fallback, state["ed_state"], cfg=cfg.scoring)
        if not fallback_ok:
            fallback = PatientDecision("BOX", state["score"], "fixed fallback unavailable")
        return {"placement": fallback.placement, "reason": f"guardrail: {rejection}; fallback: {fallback.reason}",
                "approved": False, "rejection": rejection}

    def explain(state: PatientGraphState):
        reason = explainer.explain("placement", {
            "patient_id": state["patient"].id,
            "level": state["patient"].level.value,
            "placement": state["placement"],
            "score": state["score"],
            "reason": state.get("reason", ""),
        })
        if not state.get("approved", True):
            reason = f"guardrail: {state.get('rejection', 'rejected')}; {reason}"
        return {"reason": reason}

    graph = StateGraph(PatientGraphState)
    graph.add_node("triage", triage)
    graph.add_node("routing", route)
    graph.add_node("resource", resource)
    graph.add_node("guardrail", guardrail)
    if explainer is not None:
        graph.add_node("explain", explain)
    graph.set_entry_point("triage")
    graph.add_edge("triage", "routing")
    graph.add_edge("routing", "resource")
    graph.add_edge("resource", "guardrail")
    graph.add_edge("guardrail", "explain" if explainer is not None else END)
    if explainer is not None:
        graph.add_edge("explain", END)
    return graph.compile()


def s_capacity_zero(s: EDState, unit: str) -> bool:
    return s.occupancy.get(unit, (0, 0))[1] == 0

