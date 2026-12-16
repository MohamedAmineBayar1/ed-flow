import dataclasses

from edflow.model.triage import Level
from edflow.params import EDConfig
from edflow.sim.engine import EDSimulation, run_simulation
from edflow.sim.state import PatientDecision
from test_engine_front import patient, scen


class AllBox:
    def __init__(self, config):
        self.config = config
        self.rng = None

    def priority(self, p, waited, state):
        return 0

    def on_arrival(self, p, state):
        return PatientDecision("BOX", 0.0, "forced")


def test_uhcd_only_stable():
    c = EDConfig.default()
    sim = EDSimulation(c, scen(arrival_multiplier=0.0), AllBox(c), 2)
    sim.add_patient(patient(1, 0, Level.L2, stable=False, outcome="uhcd"))
    sim.add_patient(patient(2, 0, Level.L3A, stable=True, outcome="uhcd"))
    sim.step(5000)
    assert not any(u == "UHCD" for u, _, _ in sim.records[1].units)
    assert any(u == "UHCD" for u, _, _ in sim.records[2].units)
    assert any(e.patient_id == 1 for e in [e for e in sim.log.all if e.kind == "safety_reroute"])


def test_stay_caps():
    c = EDConfig.default()
    sim = EDSimulation(c, scen(arrival_multiplier=0.0), AllBox(c), 5)
    sim.add_patient(patient(1, 0, Level.L3A, outcome="uhcd"))
    sim.add_patient(patient(2, 0, Level.L2, outcome="usr"))
    sim.step(10000)
    for pid, unit in ((1, "UHCD"), (2, "USR")):
        record = sim.records[pid]
        interval = next((b-a for u, a, b in record.units if u == unit and b is not None), None)
        assert interval is not None and interval <= 1440


def test_boarding_blocks_bed():
    c = dataclasses.replace(EDConfig.default(), ward=dataclasses.replace(EDConfig.default().ward,
                                                release_rate_per_hour=0.0001))
    sim = EDSimulation(c, scen(arrival_multiplier=0.0), AllBox(c), 7)
    sim.add_patient(patient(1, 0, Level.L2, outcome="ward"))
    sim.step(2000)
    assert sim.snapshot().boarders
    assert sim.snapshot().occupancy["BOX"][0] > 0


def test_conservation():
    result = run_simulation(EDConfig.default(), None, seed=11, days=2)
    sim = result.sim
    present = {w.id for w in sim.snapshot().waiting} | set(sim.snapshot().boarders)
    present |= {pid for pid, r in sim.records.items() if any(end is None for _, _, end in r.units)}
    assert all(r.departed is not None or r.lwbs or pid in present for pid, r in sim.records.items())


def test_metrics_sane():
    metrics = run_simulation(EDConfig.default(), None, seed=1, days=3).metrics
    assert 0 < metrics["door_to_triage_mean"] < 60
    assert 0 <= metrics["lwbs_rate"] <= 0.2
