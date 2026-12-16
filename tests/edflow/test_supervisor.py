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


def state(**changes):
    base = EDState(0, 0, {u: (0, 10) for u in ("TRIAGE", "BOX", "DOCTORS", "FAST_TRACK", "SAUV", "UHCD", "WARD_OVERFLOW")}, (), (), 0, 0,
                   {"2": None, "3A": None, "3B": None}, {"nurse": 1, "doctor": 1}, (), False, 0)
    return replace(base, **changes)


def moves(s, trigger="timer", **extra):
    return build_supervisor_graph(EDConfig.default()).invoke({"ed_state": s, "trigger": trigger, **extra})["approved"]


def test_trigger_moves():
    wait = WaitingInfo(4, Level.L5, "doctor", 30, True, True, False, "BOX")
    cases = [
        (state(triage_delay_recent=21), "open_triage_post"),
        (state(extra_triage_posts=1), "close_triage_post"),
        (state(waiting=tuple(replace(wait, id=i) for i in range(6)), occupancy={**state().occupancy, "FAST_TRACK": (0, 2)}), "to_fast_track"),
        (state(door_to_doctor_recent={"2": 21, "3A": None, "3B": None}), "team_triage_on"),
        (state(boarders=(1, 2, 3), stable_boarders=(1, 2, 3), occupancy={**state().occupancy, "SAUV": (4, 4), "BOX": (8, 8)}), "move_boarders"),
        (state(occupancy={**state().occupancy, "UHCD": (10, 10), "SAUV": (1, 4)}), "lend_bed"),
        (state(lent=("SAUV->UHCD",), occupancy={**state().occupancy, "UHCD": (9, 10)}), "return_bed"),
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
