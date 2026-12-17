import dataclasses
from statistics import fmean

from edflow.model.patient import Patient
from edflow.model.triage import Level
from edflow.params import EDConfig
from edflow.policy.fixed import FixedRulesPolicy
from edflow.scenarios import Scenario
from edflow.sim.engine import EDSimulation, run_simulation
from edflow.sim.state import PatientDecision, UNITS


def cfg(**groups):
    """EDConfig.default() with fields replaced per group, e.g. staff={"doctors_day": 0}."""
    c = EDConfig.default()
    for group, values in groups.items():
        c = dataclasses.replace(c, **{group: dataclasses.replace(getattr(c, group), **values)})
    return c


def scen(**kw):
    return Scenario(key="test", title="Test", description="test scenario", **kw)


def run(config=None, scenario=None, policy=None, until=1440, seed=1):
    config = config or EDConfig.default()
    sim = EDSimulation(config, scenario, policy or FixedRulesPolicy(config), seed)
    sim.step(until)
    return sim


def events(sim, kind, pid=None):
    return [e for e in sim.log.all if e.kind == kind and (pid is None or e.patient_id == pid)]


def placements(sim):
    return {e.patient_id: e.data["placement"] for e in events(sim, "placement")}


class AllBox(FixedRulesPolicy):
    def on_arrival(self, p, s):
        return PatientDecision("BOX", 0.0, "forced box")


def patient(pid, arrival, level, **kw):
    base = dict(stable=True, needs_stretcher=True, simple_case=False, needs_lab=False,
                imaging=None, outcome="home", patience=None)
    base.update(kw)
    return Patient(pid, arrival, level, base["stable"], base["needs_stretcher"], base["simple_case"],
                   base["needs_lab"], base["imaging"], base["outcome"], base["patience"])


# --- The seven tests from the task brief -------------------------------------------------------

def test_l1_never_waits_for_registration():
    # Two extra L1 (one by night, one by day) so the run surely has some.
    sim = run(cfg(capacities={"sauv": 20}), scenario=scen(bursts=((100.0, 1, Level.L1), (700.0, 1, Level.L1))))
    l1 = [pid for pid, r in sim.records.items() if r.patient.level is Level.L1]
    assert l1
    for pid in l1:
        enters = events(sim, "unit_enter", pid)
        assert enters[0].data["unit"] == "SAUV"
        assert enters[0].t == sim.records[pid].patient.arrival
        assert not any(e.data["unit"] == "REG" for e in enters)


def test_l5_goes_to_fast_track():
    sim = run()
    l5 = [pid for pid, place in placements(sim).items() if sim.records[pid].patient.level is Level.L5]
    assert l5 and all(placements(sim)[pid] == "FAST_TRACK" for pid in l5)


def test_box_needs_doctor():
    sim = run()
    box = [pid for pid, place in placements(sim).items() if place == "BOX"]
    seen = [pid for pid in box if sim.records[pid].doctor_first is not None]
    assert seen
    for pid in seen:
        first_box = next(e.t for e in events(sim, "unit_enter", pid) if e.data["unit"] == "BOX")
        assert sim.records[pid].doctor_first >= first_box

    sim = run(cfg(staff={"doctors_day": 0, "doctors_night": 0}))
    box = [pid for pid, place in placements(sim).items() if place == "BOX"]
    assert box
    assert all(sim.records[pid].doctor_first is None for pid in box)


def test_zero_triage_capacity_no_crash():
    sim = run(cfg(capacities={"triage_day": 0, "triage_night": 0}))
    assert sim.now == 1440
    assert not [e for e in events(sim, "unit_enter") if e.data["unit"] == "TRIAGE"]
    waiting = sim.snapshot().waiting
    assert waiting and any(w.stage == "triage" for w in waiting)


def test_strict_baseline_order():
    # One box, blocked by a long consultation; an L4 then a later L2 queue for it.
    c = cfg(capacities={"box": 1}, durations={"consult_mean": 600, "consult_sigma": 0.01})
    sim = EDSimulation(c, scen(arrival_multiplier=0.0), AllBox(c), 1)
    sim.add_patient(patient(0, 0.0, Level.L3B))
    sim.add_patient(patient(1, 30.0, Level.L4))
    sim.add_patient(patient(2, 60.0, Level.L2))
    sim.step(300)
    assert sim.snapshot().occupancy["BOX"] == (1, 1)
    assert {w.id for w in sim.snapshot().waiting} == {1, 2}
    sim.step(20000)
    starts = [e.patient_id for e in events(sim, "doctor_start") if e.data["unit"] == "BOX"]
    assert starts == [0, 2, 1]


def test_deterministic():
    assert run().log.all == run().log.all


def test_step_is_incremental():
    c = EDConfig.default()
    a = EDSimulation(c, None, FixedRulesPolicy(c), 1)
    x = a.step(600) + a.step(1440)
    b = EDSimulation(c, None, FixedRulesPolicy(c), 1)
    assert x == b.step(1440)
    assert a.step(1440) == []


# --- Additional behaviour ---------------------------------------------------------------------

def test_l1_registration_runs_in_parallel():
    sim = run(scenario=scen(bursts=((100.0, 3, Level.L1),)))
    for pid, r in sim.records.items():
        if r.patient.level is Level.L1:
            assert "REG" not in [u for u, _, _ in r.units]
            assert events(sim, "registered", pid)


def test_tests_path_goes_through_obs_and_reassessment():
    sim = run(policy=AllBox(EDConfig.default()), until=2880)
    tested = [pid for pid, r in sim.records.items() if r.patient.needs_lab and r.departed is not None
              and not r.lwbs and r.patient.level is not Level.L1]
    assert tested
    for pid in tested:
        units = [u for u, _, _ in sim.records[pid].units]
        assert units.index("OBS") == units.index("BOX") + 1
        starts = events(sim, "doctor_start", pid)
        assert [e.data["kind"] for e in starts] == ["first", "reassess"]
        obs_enter = next(e.t for e in events(sim, "unit_enter", pid) if e.data["unit"] == "OBS")
        (t_start,), (t_end,) = ([e.t for e in events(sim, "test_start", pid)],
                                [e.t for e in events(sim, "test_end", pid)])
        assert obs_enter <= t_start <= t_end <= starts[1].t
    untested = [pid for pid, r in sim.records.items() if not r.patient.needs_lab and r.departed is not None
                and not r.lwbs and r.patient.level is not Level.L1]
    assert all("OBS" not in [u for u, _, _ in sim.records[pid].units] for pid in untested)


def test_imaging_multiplier_slows_imaging():
    def mean_test_delay(scenario):
        sim = run(scenario=scenario, policy=AllBox(EDConfig.default()), until=2880)
        ends = {e.patient_id: e.t for e in events(sim, "test_end")}
        return fmean(ends[e.patient_id] - e.t for e in events(sim, "test_start")
                     if e.patient_id in ends and sim.records[e.patient_id].patient.imaging)
    base = mean_test_delay(scen())
    slow = mean_test_delay(scen(imaging_multiplier=3.0, imaging_window=(0.0, 2880.0)))
    assert slow > 1.5 * base


def test_lwbs_for_patient_l4_l5_only():
    sim = run(cfg(staff={"doctors_day": 0, "doctors_night": 0, "fast_track_staff": 0}))
    left = [r for r in sim.records.values() if r.lwbs]
    assert left
    for r in left:
        assert r.patient.level in (Level.L4, Level.L5)
        assert r.doctor_first is None
        deadline = r.patient.arrival + r.patient.patience
        # Leaves at the deadline if waiting then; if still being registered or triaged,
        # at the start of the next wait.
        last_exit = max((end for _, _, end in r.units), default=None)
        assert abs(r.departed - deadline) < 1e-6 or (r.departed > deadline and r.departed == last_exit)
        assert events(sim, "lwbs", r.patient.id)[0].t == r.departed
    waiting_ids = {w.id for w in sim.snapshot().waiting}
    assert not waiting_ids & {r.patient.id for r in left}
    assert all(not r.lwbs for r in sim.records.values() if r.patient.level not in (Level.L4, Level.L5))
    # Nobody holds a bed after leaving.
    occ = sim.snapshot().occupancy
    in_units = sum(1 for r in sim.records.values() for u in r.units if u[2] is None)
    assert in_units == sum(used for used, _ in occ.values())


def test_shift_switch_at_7_and_19():
    c = cfg(staff={"doctors_day": 5, "doctors_night": 2}, capacities={"triage_day": 3, "triage_night": 1})
    sim = EDSimulation(c, None, FixedRulesPolicy(c), 1)
    sim.step(419)
    assert (sim.doctors.capacity, sim.triage_nurses.capacity) == (2, 1)
    sim.step(421)
    assert (sim.doctors.capacity, sim.triage_nurses.capacity) == (5, 3)
    sim.step(1141)
    assert (sim.doctors.capacity, sim.triage_nurses.capacity) == (2, 1)
    changes = [e.t for e in events(sim, "staff_change")]
    assert 420 in changes and 1140 in changes


def test_capacity_increase_at_shift_serves_waiting_immediately():
    c = cfg(capacities={"triage_day": 2, "triage_night": 0})
    sim = EDSimulation(c, None, FixedRulesPolicy(c), 1)
    sim.step(420)
    assert len([w for w in sim.snapshot().waiting if w.stage == "triage"]) >= 2
    sim.step(420.001)
    triage_starts = [e.t for e in events(sim, "unit_enter") if e.data["unit"] == "TRIAGE"]
    assert triage_starts.count(420) == 2


def test_common_random_numbers_across_policies():
    a = run()
    b = run(policy=AllBox(EDConfig.default()))
    arrivals = lambda s: [(e.t, e.patient_id, e.data["level"]) for e in events(s, "arrival")]
    assert arrivals(a) == arrivals(b)
    assert [r.patient for r in a.records.values()] == [r.patient for r in b.records.values()]

    def durations(sim, unit):
        return {pid: round(end - start, 9) for pid, r in sim.records.items()
                for u, start, end in r.units if u == unit and end is not None}

    for unit in ("REG", "TRIAGE"):
        da, db = durations(a, unit), durations(b, unit)
        shared = da.keys() & db.keys()
        assert len(shared) > 50
        assert all(da[pid] == db[pid] for pid in shared)


def test_routing_rng_is_injected_into_policy():
    c = EDConfig.default()
    shared = FixedRulesPolicy(c)
    first = placements(run(policy=shared))
    second = placements(run(policy=shared))
    assert first == second


def test_scenario_hooks():
    base = run()
    n_base = len(events(base, "arrival"))
    double = run(scenario=scen(arrival_multiplier=2.0))
    assert len(events(double, "arrival")) > 1.6 * n_base

    quiet = run(scenario=scen(hourly_multiplier={h: 0.0 for h in range(10, 12)}))
    assert not [e for e in events(quiet, "arrival") if 600 <= e.t < 720]

    burst = run(scenario=scen(arrival_multiplier=0.0, bursts=((600.0, 12, Level.L2),)))
    times = [e.t for e in events(burst, "arrival")]
    assert len(times) == 12 and all(600 <= t < 660 for t in times)
    assert all(r.patient.level is Level.L2 for r in burst.records.values())

    from edflow.params import Mix
    only5 = run(scenario=scen(mix=Mix(levels={Level.L5: 1.0})))
    assert all(r.patient.level is Level.L5 for r in only5.records.values())

    sized = run(scenario=scen(capacity_overrides={"box": 3, "triage_day": 4},
                              staff_overrides={"doctors_day": 6}), until=600)
    assert sized.snapshot().occupancy["BOX"][1] == 3
    assert sized.triage_nurses.capacity == 4 and sized.doctors.capacity == 6


def test_snapshot_fills_every_field():
    sim = run(until=900)
    s = sim.snapshot()
    assert s.now == 900 and s.hour == 15
    assert set(s.occupancy) == set(UNITS)
    assert all(0 <= used for used, cap in s.occupancy.values())
    assert set(s.door_to_doctor_recent) == {lv.value for lv in Level}
    assert s.arrivals_last_hour > 0
    assert s.triage_delay_recent >= 0
    assert set(s.flex_free) == {"doctor", "nurse"}
    assert all(pid in sim.records for pid in s.boarders)
    assert s.lent == () and s.team_triage_on is False and s.extra_triage_posts == 0
    for w in s.waiting:
        assert w.stage in ("triage", "doctor", "fast_track", "bed")
        assert w.waited >= 0


def test_doctor_first_recorded_at_consultation_start():
    sim = run()
    for pid, r in sim.records.items():
        if r.doctor_first is not None:
            first = events(sim, "doctor_start", pid)[0]
            assert first.t == r.doctor_first and first.data["kind"] == "first"
            assert first.data["unit"] in ("SAUV", "BOX", "FAST_TRACK")


def test_run_simulation_days():
    cfg = EDConfig.default()
    result = run_simulation(cfg, None, FixedRulesPolicy(), seed=1, days=1)
    arrival_end = cfg.sim.warmup_min + 1440  # `days` counts measured days after the warm-up
    assert result.records and result.metrics and result.log.all
    assert max(r.patient.arrival for r in result.records) < arrival_end  # drain admits no one
    assert arrival_end <= result.sim.now <= arrival_end + cfg.sim.drain_max_min
    cohort = [r for r in result.records if cfg.sim.warmup_min <= r.patient.arrival < arrival_end]
    assert result.metrics["n_patients"] == len(cohort)
    assert result.metrics["n_censored"] == 0  # normal load: the whole cohort finishes in the drain


def test_drain_disabled_reports_censored_patients():
    from dataclasses import replace
    from edflow.scenarios import SCENARIOS
    cfg = EDConfig.default()
    cfg = replace(cfg, sim=replace(cfg.sim, drain_max_min=0))
    result = run_simulation(cfg, SCENARIOS["boarding_crisis"], FixedRulesPolicy(), seed=1, days=1)
    assert result.sim.now == cfg.sim.warmup_min + 1440
    assert result.metrics["n_censored"] > 0
    assert result.metrics["door_to_doctor_mean"] is not None
