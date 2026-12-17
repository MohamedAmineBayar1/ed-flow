from edflow.agents.policy import AgentPolicy
from edflow.model.patient import Patient
from edflow.model.triage import Level
from edflow.params import EDConfig
from edflow.sim.engine import run_simulation
from edflow.sim.state import EDState, PatientDecision


def state(occupancy=None, waiting=()):
    capacities = {"REG": 2, "TRIAGE": 2, "SAUV": 4, "BOX": 8, "FAST_TRACK": 2,
                  "OBS": 18, "UHCD": 20, "USR": 6, "WARD_OVERFLOW": 4}
    occ = {unit: (0, cap) for unit, cap in capacities.items()}
    occ.update(occupancy or {})
    return EDState(0, 0, occ, tuple(waiting), (), 0, 0, {},
                   {"doctor": 1, "nurse": 1}, (), False, 0)


def patient(pid=1, level=Level.L4, stable=True, simple=True, stretcher=False):
    return Patient(pid, 0, level, stable, stretcher, simple, False, None, "home", None)


def test_graph_nodes():
    graph = AgentPolicy(EDConfig.default()).graph
    assert set(graph.nodes) - {"__start__"} == {"triage", "routing", "resource", "guardrail"}


def test_l1_goes_sauv():
    decision = AgentPolicy(EDConfig.default()).on_arrival(
        patient(level=Level.L1, stable=False), state())
    assert decision.placement == "SAUV"


def test_guardrail_fallback():
    cfg = EDConfig.default()

    def bad_routing(s):
        s["placement"] = "FAST_TRACK"
        return s

    policy = AgentPolicy(cfg, routing=bad_routing)
    decision = policy.on_arrival(patient(level=Level.L2, simple=False), state())
    assert decision.placement == "BOX"
    assert "fast track only for L4-L5" in decision.reason


def test_deterministic():
    policy = AgentPolicy(EDConfig.default())
    p, s = patient(), state()
    assert policy.on_arrival(p, s) == policy.on_arrival(p, s)


def test_runs_in_sim():
    result = run_simulation(EDConfig.default(), None, AgentPolicy(EDConfig.default()), seed=1, days=1)
    placements = [e for e in result.log.all if e.kind == "placement"]
    assert placements
    assert all(e.data.get("reason") for e in placements)



