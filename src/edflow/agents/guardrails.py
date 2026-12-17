"""Pure checks for patient decisions and supervisor moves."""

from edflow.agents.scoring import fast_track_eligible
from edflow.model.patient import Patient
from edflow.model.triage import Level
from edflow.params import EDConfig, Scoring
from edflow.sim.state import EDState, Move, PatientDecision


def check_decision(p: Patient, d: PatientDecision, s: EDState, *, cfg: Scoring | None = None) -> tuple[bool, str]:
    cfg = cfg or EDConfig.default().scoring
    if p.level is Level.L1 and d.placement != "SAUV":
        return False, "L1 must go to SAUV"
    if p.level not in (Level.L1, Level.L2) and d.score > cfg.cap_below_l2:
        return False, "cannot overtake L1/L2"
    if d.placement == "FAST_TRACK" and not fast_track_eligible(p.level, p.simple_case, p.needs_stretcher):
        return False, "fast track only for L4-L5"
    if d.placement == "UHCD" and not p.stable:
        return False, "UHCD accepts stable patients only"
    return True, ""


def check_move(m: Move, s: EDState, records) -> tuple[bool, str]:
    patient_targeted = m.kind in ("to_fast_track", "move_boarders", "lend_bed")
    if patient_targeted and len(set(m.patient_ids)) != len(m.patient_ids):
        return False, "patient no longer eligible"
    if m.kind in ("to_fast_track", "move_boarders"):
        ids = m.patient_ids
        for pid in ids:
            rec = records.get(pid)
            if rec is None or rec.departed is not None:
                return False, "patient no longer eligible"
            waiting = next((w for w in s.waiting if w.id == pid), None)
            if m.kind == "to_fast_track":
                if waiting is None or waiting.stage != "bed":
                    return False, "patient no longer eligible"
            elif pid not in s.boarders or not rec.patient.stable:
                return False, "patient no longer eligible"
        if m.kind == "to_fast_track":
            for pid in ids:
                p = records[pid].patient
                if not fast_track_eligible(p.level, p.simple_case, p.needs_stretcher):
                    return False, "fast track only for L4-L5"
        elif s.occupancy.get("WARD_OVERFLOW", (0, 0))[0] + len(ids) > s.occupancy.get("WARD_OVERFLOW", (0, 0))[1]:
            return False, "no overflow capacity"
        return True, ""
    if m.kind == "open_triage_post":
        return (True, "") if s.flex_free.get("nurse", 0) > 0 else (False, "no flex staff available")
    if m.kind == "close_triage_post":
        return (True, "") if s.extra_triage_posts > 0 else (False, "no extra triage post open")
    if m.kind == "team_triage_on":
        return (True, "") if s.flex_free.get("doctor", 0) > 0 else (False, "no flex staff available")
    if m.kind == "team_triage_off":
        return (True, "") if s.team_triage_on else (False, "team triage is not on")
    if m.kind == "lend_bed":
        src, dst = m.params.get("from"), m.params.get("to")
        if (src, dst) not in (("SAUV", "UHCD"), ("UHCD", "SAUV")):
            return False, "unknown move"
        if s.occupancy[src][0] >= s.occupancy[src][1]:
            return False, "no free bed"
        if dst == "UHCD" and any(not records[pid].patient.stable for pid in m.patient_ids if pid in records):
            return False, "UHCD accepts stable patients only"
        return True, ""
    if m.kind == "return_bed":
        direction = m.params.get("direction")
        if m.params.get("from") and m.params.get("to"):
            direction = f"{m.params['from']}->{m.params['to']}"
        return (True, "") if any(not direction or item == direction for item in s.lent) else (False, "no lent bed")
    return False, "unknown move"
