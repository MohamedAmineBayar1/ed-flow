"""Deterministic LangGraph supervisor for evidence-based ED moves."""
from typing import TypedDict

from langgraph.graph import END, StateGraph

from edflow.agents.guardrails import check_move
from edflow.model.triage import Level, TARGET_MIN
from edflow.params import EDConfig
from edflow.sim.state import EDState, Move


class SupervisorState(TypedDict, total=False):
    ed_state: EDState
    trigger: str
    fired: list[str]
    proposals: list[Move]
    approved: list[Move]
    calm_since: float | None


def build_supervisor_graph(cfg: EDConfig):
    def observe(s):
        return {"fired": [], "proposals": [], "approved": []}

    def detect(s):
        e, p = s["ed_state"], cfg.supervisor
        fired, proposals = [], []
        triage_cap = e.occupancy.get("TRIAGE", (0, 0))[1]
        wait_triage = any(w.unit == "TRIAGE" or w.stage == "triage" for w in e.waiting)
        if (e.triage_delay_recent > p.triage_delay_trigger or
            (triage_cap == 0 and (e.arrivals_last_hour or wait_triage)) or
            (triage_cap > 0 and e.arrivals_last_hour > p.triage_rate_trigger * triage_cap)):
            fired.append("triage_delay")
            proposals.append(Move("open_triage_post", reason=f"Triage delay/arrivals exceeded threshold ({e.triage_delay_recent:.1f} min, {e.arrivals_last_hour} arrivals).", triggers=("triage_delay",)))
        if e.extra_triage_posts and e.triage_delay_recent < p.triage_calm_delay and not wait_triage:
            fired.append("triage_calm")
            proposals.append(Move("close_triage_post", reason=f"Triage delay {e.triage_delay_recent:.1f} min is below {p.triage_calm_delay} min.", triggers=("triage_calm",)))
        waiting_doc = [w for w in e.waiting if w.unit in ("BOX", "DOCTORS")]
        ft_free = max(0, e.occupancy.get("FAST_TRACK", (0, 0))[1] - e.occupancy.get("FAST_TRACK", (0, 0))[0])
        eligible = sorted((w for w in waiting_doc if w.unit == "BOX" and (w.level is Level.L5 or (w.level is Level.L4 and w.simple_case))), key=lambda w: w.id)
        if len(waiting_doc) >= p.fast_track_waiting_threshold and ft_free and eligible:
            ids = tuple(w.id for w in eligible[:ft_free]); fired.append("waiting_room")
            proposals.append(Move("to_fast_track", ids, reason=f"{len(waiting_doc)} wait for doctors (threshold {p.fast_track_waiting_threshold}); fast track has {ft_free} free rooms.", triggers=("waiting_room",)))
        d = e.door_to_doctor_recent
        breach = ((d.get("2") is not None and d["2"] > TARGET_MIN[Level.L2]) or any(d.get(k) is not None and d[k] > TARGET_MIN[Level.L3A] for k in ("3A", "3B")))
        if breach and not e.team_triage_on and e.flex_free.get("doctor", 0) > 0:
            fired.append("d2d_breach"); proposals.append(Move("team_triage_on", reason="Recent L2/L3 door-to-doctor delay exceeded its FRENCH target.", triggers=("d2d_breach",)))
        elif e.team_triage_on and s.get("calm_since") is not None and e.now - s["calm_since"] >= p.team_triage_off_hold:
            if all(d.get(k) is not None and d[k] <= TARGET_MIN[Level.L2 if k == "2" else Level.L3A] for k in ("2", "3A", "3B")):
                fired.append("d2d_calm"); proposals.append(Move("team_triage_off", reason=f"L2/L3 delays stayed within targets for {p.team_triage_off_hold} minutes.", triggers=("d2d_calm",)))
        sauv, box = e.occupancy.get("SAUV", (0, 0)), e.occupancy.get("BOX", (0, 0))
        overflow_free = max(0, e.occupancy.get("WARD_OVERFLOW", (0, 0))[1] - e.occupancy.get("WARD_OVERFLOW", (0, 0))[0])
        board_ids = tuple(pid for pid in e.stable_boarders if pid in e.boarders)[:overflow_free]
        if sauv[0]+box[0] >= sauv[1]+box[1] and len(e.boarders) >= p.boarders_trigger and board_ids:
            fired.append("boarding"); proposals.append(Move("move_boarders", board_ids, reason=f"ED beds are full with {len(e.boarders)} boarders (threshold {p.boarders_trigger}).", triggers=("boarding",)))
        uhcd, sauv = e.occupancy.get("UHCD", (0, 0)), e.occupancy.get("SAUV", (0, 0))
        if uhcd[0] >= uhcd[1] and sauv[1]-sauv[0] >= p.bed_share_min_free_sauv and not any(w.level is Level.L1 for w in e.waiting):
            fired.append("bed_share"); proposals.append(Move("lend_bed", params={"from":"SAUV", "to":"UHCD"}, reason=f"UHCD full; SAUV has {sauv[1]-sauv[0]} free beds (minimum {p.bed_share_min_free_sauv}).", triggers=("bed_share",)))
        if "SAUV->UHCD" in e.lent and uhcd[0] < uhcd[1]:
            fired.append("bed_return"); proposals.append(Move("return_bed", params={"direction":"SAUV->UHCD"}, reason="UHCD has a free bed while a SAUV bed is lent.", triggers=("bed_return",)))
        return {"fired": fired, "proposals": proposals}

    def propose(s):
        return {}

    def guardrail(s):
        valid = []
        for m in s["proposals"]:
            ok = True
            if m.kind in ("to_fast_track", "move_boarders") and len(set(m.patient_ids)) != len(m.patient_ids):
                ok = False
            if m.kind == "open_triage_post": ok = s["ed_state"].flex_free.get("nurse", 0) > 0
            elif m.kind == "close_triage_post": ok = s["ed_state"].extra_triage_posts > 0
            elif m.kind == "team_triage_on": ok = s["ed_state"].flex_free.get("doctor", 0) > 0
            elif m.kind == "team_triage_off": ok = s["ed_state"].team_triage_on
            elif m.kind == "lend_bed": ok = s["ed_state"].occupancy["SAUV"][0] < s["ed_state"].occupancy["SAUV"][1] and "SAUV->UHCD" not in s["ed_state"].lent
            elif m.kind == "return_bed": ok = "SAUV->UHCD" in s["ed_state"].lent
            elif m.kind == "move_boarders": ok = s["ed_state"].occupancy["WARD_OVERFLOW"][0] + len(m.patient_ids) <= s["ed_state"].occupancy["WARD_OVERFLOW"][1]
            valid += [m] if ok else []
        return {"approved": valid}

    g = StateGraph(SupervisorState)
    g.add_node("observe", observe); g.add_node("detect", detect); g.add_node("propose", propose); g.add_node("guardrail", guardrail)
    g.set_entry_point("observe"); g.add_edge("observe", "detect"); g.add_edge("detect", "propose"); g.add_edge("propose", "guardrail"); g.add_edge("guardrail", END)
    return g.compile()
