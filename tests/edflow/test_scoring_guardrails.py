from edflow.agents.guardrails import check_decision, check_move
from edflow.agents.scoring import priority_score
from edflow.model.patient import Patient, PatientRecord
from edflow.model.triage import Level
from edflow.params import EDConfig
from edflow.sim.state import EDState, Move, PatientDecision


def state(waiting=(), boarders=(), occupancy=None, flex=None):
    occ = {u: (0, 1) for u in ("REG", "TRIAGE", "SAUV", "BOX", "FAST_TRACK", "OBS", "UHCD", "USR", "WARD_OVERFLOW")}
    occ.update(occupancy or {})
    return EDState(0, 0, occ, tuple(waiting), tuple(boarders), 0, 0, {}, flex or {"doctor": 1, "nurse": 1}, (), False, 0)


def patient(pid=1, level=Level.L4, stable=True, simple=True, outcome="home"):
    return Patient(pid, 0, level, stable, False, simple, False, None, outcome, None)


def test_score_order_at_arrival():
    scores = [priority_score(lv, 0, False, EDConfig.default().scoring) for lv in Level]
    assert scores == sorted(scores, reverse=True)


def test_accumulates():
    cfg = EDConfig.default().scoring
    assert priority_score(Level.L4, 240, False, cfg) > priority_score(Level.L3B, 0, False, cfg)


def test_cap_never_overtakes_l2():
    cfg = EDConfig.default().scoring
    assert priority_score(Level.L5, 10000, False, cfg) < priority_score(Level.L2, 0, False, cfg)


def test_contention_bonus():
    cfg = EDConfig.default().scoring
    assert priority_score(Level.L4, 1, True, cfg) - priority_score(Level.L4, 1, False, cfg) == 15


def test_decision_guardrails_exact_reasons():
    p = patient(level=Level.L1)
    assert check_decision(p, PatientDecision("BOX", 0, ""), state()) == (False, "L1 must go to SAUV")
    p = patient(level=Level.L5)
    assert check_decision(p, PatientDecision("BOX", 800, ""), state()) == (False, "cannot overtake L1/L2")
    p = patient(level=Level.L3A, stable=False)
    assert check_decision(p, PatientDecision("UHCD", 0, ""), state()) == (False, "UHCD accepts stable patients only")
    p = patient(level=Level.L3B)
    assert check_decision(p, PatientDecision("FAST_TRACK", 0, ""), state()) == (False, "fast track only for L4-L5")
    assert check_decision(patient(), PatientDecision("BOX", 0, ""), state()) == (True, "")


def test_move_guardrails():
    recs = {1: PatientRecord(patient())}
    assert check_move(Move("to_fast_track", (9,)), state(), recs) == (False, "patient no longer eligible")
    assert check_move(Move("to_fast_track", (1,)), state(), recs) == (False, "patient no longer eligible")
    recs = {1: PatientRecord(patient(level=Level.L4, simple=True))}
    from edflow.sim.state import WaitingInfo
    waiting = WaitingInfo(1, Level.L4, "bed", 0, True, True, False)
    assert check_move(Move("to_fast_track", (1,)), state((waiting,)), recs) == (True, "")
    assert check_move(Move("lend_bed", params={"from": "SAUV", "to": "UHCD"}),
                      state(occupancy={"SAUV": (0, 1)}), recs) == (True, "")


def test_stretcher_patients_never_allowed_in_fast_track():
    stretcher = Patient(1, 0, Level.L4, True, True, True, False, None, "home", None)
    assert check_decision(stretcher, PatientDecision("FAST_TRACK", 0, ""), state()) == (False, "fast track only for L4-L5")
    from edflow.sim.state import WaitingInfo
    waiting = WaitingInfo(1, Level.L4, "bed", 30, True, True, False, "BOX", True)
    recs = {1: PatientRecord(stretcher)}
    assert check_move(Move("to_fast_track", (1,)), state((waiting,)), recs) == (False, "fast track only for L4-L5")


def test_agent_run_never_puts_stretcher_patients_in_fast_track():
    from edflow.agents.policy import AgentPolicy
    from edflow.scenarios import SCENARIOS
    from edflow.sim.engine import run_simulation
    cfg = EDConfig.default()
    result = run_simulation(cfg, SCENARIOS["normal_weekday"], AgentPolicy(cfg), seed=102, days=1)
    in_fast_track = [r for r in result.records if any(unit == "FAST_TRACK" for unit, _, _ in r.units)]
    assert in_fast_track
    assert not [r.patient.id for r in in_fast_track if r.patient.needs_stretcher]
