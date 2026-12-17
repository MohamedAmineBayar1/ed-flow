from edflow.model.triage import Level
import dataclasses

from edflow.params import EDConfig
from edflow.scenarios import SCENARIOS
from edflow.sim.engine import EDSimulation
from edflow.sim.state import Move
from edflow.policy.fixed import FixedRulesPolicy
from test_engine_front import patient
from edflow.sim.state import PatientDecision


class BoxPolicy(FixedRulesPolicy):
    def on_arrival(self, p, s):
        return PatientDecision("BOX", 0.0, "forced for move test")


class ReclaimPolicy(FixedRulesPolicy):
    def on_arrival(self, p, s):
        return PatientDecision("SAUV" if p.level is Level.L2 else "BOX", 0.0, "test routing")


def simulation(config=None, scenario=None):
    config = config or EDConfig.default()
    return EDSimulation(config, scenario, FixedRulesPolicy(config), 7)


def test_stale_move_rejected_and_logged():
    sim = simulation()
    sim.add_patient(patient(5, 0, Level.L5, simple_case=True))
    sim.step(1000)
    ok, reason = sim.apply_move(Move("to_fast_track", (5,)))
    assert (ok, reason) == (False, "patient no longer eligible")
    assert sim.log.all[-1].kind == "move_rejected"


def test_open_triage_post_and_no_flex_twice():
    sim = simulation(scenario=SCENARIOS["triage_absent"])
    sim.step(1500)
    assert sim.apply_move(Move("open_triage_post")) == (True, "")
    assert sim.snapshot().extra_triage_posts == 1
    assert sim.apply_move(Move("open_triage_post")) == (False, "no flex staff available")


def test_lend_bed_and_return_bed():
    sim = simulation()
    assert sim.apply_move(Move("lend_bed", params={"from": "SAUV", "to": "UHCD"})) == (True, "")
    assert "SAUV->UHCD" in sim.snapshot().lent
    assert sim.apply_move(Move("return_bed", params={"direction": "SAUV->UHCD"})) == (True, "")
    assert not sim.snapshot().lent


def test_to_fast_track_requeues_a_box_waiter():
    cfg = dataclasses.replace(EDConfig.default(), capacities=dataclasses.replace(
        EDConfig.default().capacities, box=0, fast_track=1))
    sim = EDSimulation(cfg, None, BoxPolicy(cfg), 11)
    sim.add_patient(patient(21, 0, Level.L5, simple_case=True))
    sim.step(30)
    assert 21 in sim.beds["BOX"].waiting
    assert sim.apply_move(Move("to_fast_track", (21,))) == (True, "")
    assert sim.apply_move(Move("to_fast_track", (21,))) == (False, "patient no longer eligible")
    sim.step(500)
    assert any(unit == "FAST_TRACK" for unit, _, _ in sim.records[21].units)
    assert 21 not in sim.beds["BOX"].waiting


def test_duplicate_target_ids_rejected_without_interrupting_process():
    cfg = dataclasses.replace(EDConfig.default(), capacities=dataclasses.replace(
        EDConfig.default().capacities, box=0, fast_track=1))
    sim = EDSimulation(cfg, None, BoxPolicy(cfg), 11)
    sim.add_patient(patient(51, 0, Level.L5, simple_case=True))
    sim.step(30)
    move = Move("to_fast_track", (51, 51))
    assert sim.apply_move(move) == (False, "patient no longer eligible")
    sim.step(100)


def test_team_triage_costs_doctor_but_not_another_box():
    sim = simulation(scenario=SCENARIOS["triage_absent"])
    sim.step(1500)
    assert sim.apply_move(Move("open_triage_post")) == (True, "")
    assert sim.apply_move(Move("team_triage_on")) == (True, "")
    assert sim.beds["BOX"].capacity == 7
    assert sim.doctors.capacity == 2  # night shift has 3 doctors; team triage uses one


def test_l1_waits_ahead_of_queued_l2_without_a_lent_bed():
    base = EDConfig.default()
    cfg = dataclasses.replace(base,
        capacities=dataclasses.replace(base.capacities, sauv=1),
        staff=dataclasses.replace(base.staff, doctors_day=0, doctors_night=0))
    scenario = dataclasses.replace(SCENARIOS["normal_weekday"], arrival_multiplier=0,
                                   ward_release_multiplier=0)
    sim = EDSimulation(cfg, scenario, ReclaimPolicy(cfg), 37)
    sim.add_patient(patient(61, 0, Level.L2, outcome="home"))
    sim.step(40)
    assert sim.beds["SAUV"].holders == [61]
    sim.add_patient(patient(62, sim.now, Level.L2, outcome="home"))
    sim.step(sim.now + 40)
    assert 62 in sim.beds["SAUV"].waiting
    sim.add_patient(patient(63, sim.now, Level.L1, stable=False))
    sim.step(sim.now + 0.001)
    assert 63 in sim.beds["SAUV"].waiting
    assert sim._lent == []
    sim.beds["SAUV"].release(61)
    assert sim.beds["SAUV"].holders == [63]
    assert 62 in sim.beds["SAUV"].waiting


def test_move_boarders_releases_ed_bed():
    sim = simulation(scenario=dataclasses.replace(SCENARIOS["normal_weekday"],
                                                   arrival_multiplier=0, ward_release_multiplier=0))
    sim.add_patient(patient(31, 0, Level.L2, outcome="ward"))
    sim.step(500)
    assert 31 in sim.snapshot().boarders
    old_unit = next(unit for unit, _, end in sim.records[31].units if end is None)
    before = sim.snapshot().occupancy[old_unit][0]
    assert sim.apply_move(Move("move_boarders", (31,))) == (True, "")
    snap = sim.snapshot()
    after = snap.occupancy[old_unit][0]
    assert after == before - 1
    assert snap.occupancy["WARD_OVERFLOW"][0] == 1
    assert 31 not in snap.boarders
    assert sim.records[31].departed == sim.now
    sim._release_ward_bed()
    assert sim.records[31].departed == sim.now
    assert sim.snapshot().occupancy["WARD_OVERFLOW"][0] == 0
    assert any(e.kind == "overflow_exit" and e.patient_id == 31 for e in sim.log.all)


def test_l1_reclaims_lent_sauv_bed_immediately():
    base = EDConfig.default()
    cfg = dataclasses.replace(base,
        capacities=dataclasses.replace(base.capacities, sauv=2, uhcd=1),
        durations=dataclasses.replace(base.durations, sauv=(300, 300, 300)))
    scenario = dataclasses.replace(SCENARIOS["normal_weekday"], arrival_multiplier=0,
                                   ward_release_multiplier=0)
    sim = EDSimulation(cfg, scenario, ReclaimPolicy(cfg), 17)
    sim.add_patient(patient(41, 0, Level.L2, outcome="home"))
    sim.add_patient(patient(42, 0, Level.L3A, outcome="uhcd"))
    sim.add_patient(patient(43, 0, Level.L3A, outcome="uhcd"))
    for minute in range(1, 301):
        sim.step(float(minute))
        if len(sim.beds["UHCD"].holders) == 1 and sim.beds["UHCD"].waiting and sim.beds["SAUV"].used == 1:
            break
    assert len(sim.beds["UHCD"].holders) == 1
    assert sim.beds["UHCD"].waiting
    waiter = sim.beds["UHCD"].waiting[0]
    assert sim.apply_move(Move("lend_bed", params={"from": "SAUV", "to": "UHCD"})) == (True, "")
    assert waiter in sim.beds["UHCD"].holders
    assert not any(unit == "UHCD" and end is None for unit, _, end in sim.records[waiter].units)
    arrival_time = sim.now
    sim.add_patient(patient(44, arrival_time, Level.L1, stable=False))
    sim.step(arrival_time + 0.001)
    sauv_start = next(start for unit, start, _ in sim.records[44].units if unit == "SAUV")
    assert sauv_start == arrival_time
    assert "SAUV->UHCD" not in sim.snapshot().lent
    assert sim.snapshot().hallway


def test_reclaimed_sauv_bed_goes_to_the_l1_not_a_waiting_l2():
    base = EDConfig.default()
    cfg = dataclasses.replace(base,
        capacities=dataclasses.replace(base.capacities, sauv=2, uhcd=1),
        durations=dataclasses.replace(base.durations, sauv=(300, 300, 300)))
    scenario = dataclasses.replace(SCENARIOS["normal_weekday"], arrival_multiplier=0,
                                   ward_release_multiplier=0)
    sim = EDSimulation(cfg, scenario, ReclaimPolicy(cfg), 17)
    sim.add_patient(patient(41, 0, Level.L2, outcome="home"))
    sim.add_patient(patient(42, 0, Level.L3A, outcome="uhcd"))
    sim.add_patient(patient(43, 0, Level.L3A, outcome="uhcd"))
    for minute in range(1, 301):
        sim.step(float(minute))
        if len(sim.beds["UHCD"].holders) == 1 and sim.beds["UHCD"].waiting and sim.beds["SAUV"].used == 1:
            break
    assert sim.apply_move(Move("lend_bed", params={"from": "SAUV", "to": "UHCD"})) == (True, "")
    # An L2 now waits for the only SAUV bed (held by 41) when the L1 arrives and reclaims the lent bed.
    sim.add_patient(patient(45, sim.now, Level.L2, outcome="home"))
    sim.step(sim.now + 30)
    assert 45 in sim.beds["SAUV"].waiting
    arrival_time = sim.now
    sim.add_patient(patient(44, arrival_time, Level.L1, stable=False))
    sim.step(arrival_time + 0.001)
    assert 44 in sim.beds["SAUV"].holders
    assert 45 not in sim.beds["SAUV"].holders
