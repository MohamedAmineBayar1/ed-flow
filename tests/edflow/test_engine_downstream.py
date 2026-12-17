import dataclasses

from edflow.model.triage import Level
from edflow.model.patient import PatientRecord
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
    c = dataclasses.replace(EDConfig.default(), durations=dataclasses.replace(
        EDConfig.default().durations, uhcd_cap=0.01, usr_cap=0.01))
    sim = EDSimulation(c, scen(arrival_multiplier=0.0), AllBox(c), 5)
    sim.add_patient(patient(1, 0, Level.L3A, outcome="uhcd"))
    sim.add_patient(patient(2, 0, Level.L2, outcome="usr"))
    sim.step(10000)
    for pid, unit in ((1, "UHCD"), (2, "USR")):
        record = sim.records[pid]
        interval = next((b-a for u, a, b in record.units if u == unit and b is not None), None)
        assert interval is not None and abs(interval - 0.01) < 1e-9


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
    snapshot = sim.snapshot()
    categories = {
        "departed": {pid for pid, r in sim.records.items() if r.departed is not None and not r.lwbs},
        "lwbs": {pid for pid, r in sim.records.items() if r.lwbs},
        "boarding": set(snapshot.boarders),
        "downstream": set(sim.beds["UHCD"].holders + sim.beds["USR"].holders),
        "waiting": {w.id for w in snapshot.waiting
                    if not any(end is None for _, _, end in sim.records[w.id].units)},
        "care": {pid for pid, r in sim.records.items()
                 if any(unit not in ("UHCD", "USR") and end is None for unit, _, end in r.units)
                 and pid not in snapshot.boarders},
    }
    assert all(not (categories[a] & categories[b]) for i, a in enumerate(categories)
               for b in list(categories)[i + 1:])
    assert sum(map(len, categories.values())) == len(sim.records)


def test_downstream_waiters_are_not_snapshot_waiting():
    base = EDConfig.default()
    c = dataclasses.replace(base, capacities=dataclasses.replace(base.capacities, uhcd=1))
    sim = EDSimulation(c, scen(arrival_multiplier=0.0), AllBox(c), 13)
    for pid in range(1, 5):
        sim.add_patient(patient(pid, 0, Level.L3A, outcome="uhcd"))
    sim.step(500)
    uhcd_waiting = set(sim.beds["UHCD"].waiting)
    assert uhcd_waiting
    assert not uhcd_waiting.intersection(w.id for w in sim.snapshot().waiting)


def test_occupancy_never_exceeds_one():
    metrics = run_simulation(EDConfig.default(), seed=23, days=2).metrics
    assert all(value is None or 0 <= value <= 1 for value in metrics["occupancy"].values())


def test_ward_zero_multiplier_and_boarders_not_lwbs():
    c = EDConfig.default()
    sim = EDSimulation(c, scen(arrival_multiplier=0.0, ward_release_multiplier=0.0), AllBox(c), 19)
    for pid in range(1, 5):
        sim.add_patient(patient(pid, 0, Level.L2, outcome="ward", patience=0.01))
    sim.step(500)
    assert len(sim.snapshot().boarders) >= 2
    assert all(not sim.records[pid].lwbs for pid in sim.snapshot().boarders)


def test_free_ward_beds_are_capped():
    c = EDConfig.default()
    sim = EDSimulation(c, scen(arrival_multiplier=0.0, ward_release_multiplier=1000.0), AllBox(c), 22)
    sim.step(10000)
    assert sim._free_ward_beds == c.ward.max_free_beds


def test_ward_releases_fifo_and_boarders_sorted_by_admit_decision():
    c = dataclasses.replace(EDConfig.default(), ward=dataclasses.replace(
        EDConfig.default().ward, release_rate_per_hour=0.0))
    sim = EDSimulation(c, scen(arrival_multiplier=0.0, ward_release_multiplier=0.0), AllBox(c), 29)
    for pid, arrival in ((1, 0), (2, 10), (3, 20)):
        sim.add_patient(patient(pid, arrival, Level.L2, outcome="ward"))
    sim.step(500)
    boarders = sim.snapshot().boarders
    decisions = [sim.records[pid].admit_decision for pid in boarders]
    assert decisions == sorted(decisions)
    first = boarders[0]
    sim._release_ward_bed()
    assert sim.records[first].departed == sim.now
    assert first not in sim.snapshot().boarders


def test_occupancy_integrates_used_and_capacity_over_time():
    base = EDConfig.default()
    config = dataclasses.replace(base, sim=dataclasses.replace(base.sim, warmup_min=0))
    sim = EDSimulation(config, scen(arrival_multiplier=0.0), AllBox(config), 37)
    p = patient(1, 0, Level.L2)
    sim.records[p.id] = PatientRecord(p)
    sim.enter(p.id, "SAUV")
    sim.step(10)
    sim.leave(p.id, "SAUV")
    sim.set_unit_capacity("SAUV", 8)
    sim.step(20)
    sim._accumulate_occupancy()
    assert sim._occupancy_used_area["SAUV"] == 10
    assert sim._occupancy_capacity_area["SAUV"] == 4 * 10 + 8 * 10


def test_departure_is_emitted_once_per_patient():
    sim = EDSimulation(EDConfig.default(), scen(arrival_multiplier=0.0), AllBox(EDConfig.default()), 31)
    sim.add_patient(patient(1, 0, Level.L5, outcome="home"))
    sim.step(1000)
    departures = [e for e in sim.log.all if e.kind == "departure"]
    assert len(departures) == len({e.patient_id for e in departures})


def test_metrics_sane():
    metrics = run_simulation(EDConfig.default(), None, seed=1, days=3).metrics
    assert 0 < metrics["door_to_triage_mean"] < 60
    assert 0 <= metrics["lwbs_rate"] <= 0.2
