from dataclasses import replace
import hashlib
import json

from edflow.agents.policy import AgentPolicy
from edflow.agents.supervisor_graph import build_supervisor_graph
from edflow.model.triage import Level
from edflow.params import EDConfig
from edflow.sim.state import EDState, WaitingInfo
from edflow.policy.fixed import FixedRulesPolicy
from edflow.sim.engine import EDSimulation, run_simulation
from edflow.scenarios import SCENARIOS
from edflow.sim.state import Move
from statistics import median


def state(**changes):
    base = EDState(0, 0, {u: (0, 10) for u in ("TRIAGE", "BOX", "FAST_TRACK", "SAUV", "UHCD", "WARD_OVERFLOW")}, (), (), 0, 0,
                   {"2": None, "3A": None, "3B": None}, {"nurse": 1, "doctor": 1}, (), False, 0,
                   doctor_occupancy=(0, 10))
    return replace(base, **changes)


def moves(s, trigger="timer", **extra):
    cfg = EDConfig.default()
    memory = {}
    if s.extra_triage_posts:
        memory["triage_post_opened_at"] = s.now - cfg.supervisor.triage_post_min_hold
    if "SAUV->UHCD" in s.lent:
        memory["lend_since"] = s.now - cfg.supervisor.lend_min_hold
    return build_supervisor_graph(cfg).invoke({"ed_state": s, "trigger": trigger, **memory, **extra})["approved"]


def test_trigger_moves():
    wait = WaitingInfo(4, Level.L5, "doctor", 30, True, True, False, "BOX")
    cases = [
        (state(triage_delay_recent=21), "open_triage_post"),
        (state(extra_triage_posts=1), "close_triage_post"),
        (state(waiting=tuple(replace(wait, id=i) for i in range(6)), occupancy={**state().occupancy, "FAST_TRACK": (0, 2)}), "to_fast_track"),
        (state(door_to_doctor_recent={"2": 21, "3A": None, "3B": None}), "team_triage_on"),
        (state(boarders=(1, 2, 3), stable_boarders=(1, 2, 3), occupancy={**state().occupancy, "SAUV": (4, 4), "BOX": (8, 8)}), "move_boarders"),
        (state(occupancy={**state().occupancy, "UHCD": (10, 10), "SAUV": (1, 4)}), "lend_bed"),
        (state(lent=("SAUV->UHCD",), occupancy={**state().occupancy, "UHCD": (8, 10)}), "return_bed"),
    ]
    for snapshot, kind in cases:
        assert [m.kind for m in moves(snapshot)] == [kind]


def test_no_trigger_no_moves():
    assert moves(state()) == []


def test_team_triage_off_requires_hold():
    policy = AgentPolicy(EDConfig.default())
    s = state(team_triage_on=True, door_to_doctor_recent={"2": 10, "3A": 20, "3B": 20})
    assert policy.supervise(s, "timer") == []
    assert policy.supervise(replace(s, now=31), "timer")[0].kind == "team_triage_off"


def test_suggest_mode_emits_without_applying():
    policy = AgentPolicy(EDConfig.default(), mode="suggest")
    sim = EDSimulation(EDConfig.default(), None, policy, seed=1)
    policy.supervise = lambda _s, _t: [Move("open_triage_post", reason="test", triggers=("triage_delay",))]
    policy.last_fired = ["triage_delay"]
    sim._supervise("timer")
    assert [e.kind for e in sim.log.all] == ["supervisor", "suggestion"]
    assert not any(e.kind == "move_applied" for e in sim.log.all)
    assert len(sim.pending_suggestions) == 1


def test_event_supervision_debounces_same_minute():
    class Policy(FixedRulesPolicy):
        supervise_interval = 5
        def __init__(self): super().__init__(); self.calls = 0
        def supervise(self, s, trigger): self.calls += 1; return []
    policy = Policy()
    sim = EDSimulation(EDConfig.default(), None, policy, seed=1)
    sim._queue_supervision("unit_full"); sim._queue_supervision("staff_change")
    sim.env.run(until=0.001)
    assert policy.calls == 1


def test_fixed_policy_event_log_unchanged():
    cfg = EDConfig.default()
    result = run_simulation(cfg, None, FixedRulesPolicy(cfg), seed=1, days=3)
    digest = hashlib.sha256(json.dumps([e.__dict__ for e in result.log.all], sort_keys=True,
                                       default=str, separators=(",", ":")).encode()).hexdigest()
    assert digest == "bf20931cb1942e3af93322f7f3e9b6c65f15ebdbbb474b9053cebd3e350d2a28"


def test_triage_absent_recovers():
    cfg = EDConfig.default()
    fixed = run_simulation(cfg, SCENARIOS["triage_absent"], FixedRulesPolicy(cfg), seed=1, days=2)
    agents = run_simulation(cfg, SCENARIOS["triage_absent"], AgentPolicy(cfg), seed=1, days=2)
    assert agents.metrics["door_to_triage_mean"] < fixed.metrics["door_to_triage_mean"]


def _move_events(result, kind):
    return [e for e in result.log.all if e.kind == "move_applied" and e.data.get("kind") == kind]


def test_triage_posts_have_hold_and_hysteresis():
    cfg = EDConfig.default()
    result = run_simulation(cfg, SCENARIOS["normal_weekday"], AgentPolicy(cfg), seed=1, days=3)
    opens = _move_events(result, "open_triage_post")
    closes = _move_events(result, "close_triage_post")
    durations = [b.t-a.t for a, b in zip(opens, closes)]
    assert len(opens) < 40
    assert median(durations) >= cfg.supervisor.triage_post_min_hold


def test_bed_lends_do_not_churn_or_refire_while_lent():
    cfg = EDConfig.default()
    result = run_simulation(cfg, SCENARIOS["normal_weekday"], AgentPolicy(cfg), seed=3, days=3)
    assert len(_move_events(result, "lend_bed")) <= 10
    lent = False
    for event in result.log.all:
        if event.kind == "supervisor" and "bed_share" in event.data.get("fired", []):
            assert not lent
        if event.kind == "move_applied" and event.data.get("kind") == "lend_bed":
            lent = True
        elif event.kind == "move_applied" and event.data.get("kind") == "return_bed":
            lent = False


def test_policy_memory_resets_when_time_moves_backwards():
    policy = AgentPolicy(EDConfig.default())
    calm = state(now=100, extra_triage_posts=1, lent=("SAUV->UHCD",), team_triage_on=True,
                 door_to_doctor_recent={"2": 10, "3A": 20, "3B": 20})
    policy.supervise(calm, "timer")
    policy.supervise(replace(calm, now=10), "timer")
    assert policy._calm_since == 10
    assert policy._triage_post_opened_at == 10
    assert policy._lend_since == 10


def test_calm_treats_missing_delay_values_as_no_breach():
    policy = AgentPolicy(EDConfig.default())
    s = state(now=100, team_triage_on=True, door_to_doctor_recent={"2": None, "3A": 20, "3B": None})
    policy.supervise(s, "timer")
    result = policy.supervise(replace(s, now=131), "timer")
    assert [m.kind for m in result] == ["team_triage_off"]


def test_move_applied_records_reason_and_triggers():
    cfg = EDConfig.default()
    sim = EDSimulation(cfg, None, AgentPolicy(cfg), seed=1)
    m = Move("open_triage_post", reason="observed need", triggers=("triage_delay",))
    assert sim.apply_move(m)[0]
    event = sim.log.all[-1]
    assert event.data["reason"] == "observed need"
    assert event.data["triggers"] == ("triage_delay",)


def test_unit_full_emits_only_on_transition():
    cfg = EDConfig.default()
    class SpyPolicy(AgentPolicy):
        def __init__(self, cfg):
            super().__init__(cfg)
            self.triggers = []
        def supervise(self, snapshot, trigger):
            self.triggers.append(trigger)
            return []
    policy = SpyPolicy(cfg)
    sim = EDSimulation(cfg, None, policy, seed=1)
    from edflow.model.patient import Patient, PatientRecord
    from edflow.model.triage import Level
    patient = Patient(9001, 0, Level.L3A, True, False, False, False, None, "home", None)
    sim.records[patient.id] = PatientRecord(patient)
    sim._supervision_enabled = True
    sim._unit_count["BOX"] = sim._unit_capacity("BOX") - 1
    sim.enter(patient.id, "BOX")
    sim.env.run(until=0.001)
    sim.env.run(until=1.1)
    sim.enter(patient.id, "BOX")
    sim.env.run(until=1.2)
    assert policy.triggers.count("unit_full") == 1


def test_fast_track_candidates_are_oldest_first():
    base = state(occupancy={**state().occupancy, "FAST_TRACK": (0, 2)})
    candidates = (WaitingInfo(1, Level.L5, "bed", 10, True, False, False, "BOX"),
                  WaitingInfo(2, Level.L5, "bed", 40, True, False, False, "BOX"),
                  WaitingInfo(3, Level.L5, "bed", 25, True, False, False, "BOX"),
                  WaitingInfo(4, Level.L5, "bed", 20, True, False, False, "BOX"),
                  WaitingInfo(5, Level.L5, "bed", 15, True, False, False, "BOX"),
                  WaitingInfo(6, Level.L5, "bed", 5, True, False, False, "BOX"))
    assert moves(replace(base, waiting=candidates))[0].patient_ids == (2, 3)


def test_l1_door_to_doctor_not_regressed_across_tuning_seeds():
    cfg = EDConfig.default()
    for scenario_name in ("normal_weekday", "mci_large"):
        for seed in range(1, 6):
            fixed = run_simulation(cfg, SCENARIOS[scenario_name], FixedRulesPolicy(cfg), seed=seed, days=2)
            agents = run_simulation(cfg, SCENARIOS[scenario_name], AgentPolicy(cfg), seed=seed, days=2)
            warmup = cfg.sim.warmup_min
            f = [r.doctor_first-r.patient.arrival for r in fixed.records if r.patient.level is Level.L1 and r.patient.arrival >= warmup and r.doctor_first is not None]
            a = [r.doctor_first-r.patient.arrival for r in agents.records if r.patient.level is Level.L1 and r.patient.arrival >= warmup and r.doctor_first is not None]
            assert len(a) == len(f)
            if f and a:
                assert sum(a)/len(a) <= sum(f)/len(f) + 1
