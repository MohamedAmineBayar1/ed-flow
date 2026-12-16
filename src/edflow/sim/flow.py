"""Per-patient phases of the ED front door (§4.2), run as SimPy processes.

Each care phase ends with the patient still in their last unit, holding its place;
`disposition` then decides where they go. Task 6 extends `disposition` with UHCD,
USR and ward boarding; for now every patient leaves after front-door care.

The functions take the `EDSimulation` (`sim`) and use its helpers: `enter`,
`leave`, `emit`, `set_stage`, `priority_fn`, the pools and `service_rng(pid)`.
"""

import math

from edflow.model.triage import Level


def _fifo(_pid: int) -> float:
    """Queue order before triage: the level is not known yet, so first come first served."""
    return 0.0


def _triangular(rng, spec: tuple[float, float, float]) -> float:
    low, mode, high = spec
    return rng.triangular(low, high, mode)


def _lognormal(rng, mean: float, sigma: float) -> float:
    return rng.lognormvariate(math.log(mean) - sigma ** 2 / 2, sigma)


def _lwbs_deadline(sim, pid: int) -> float | None:
    """Time an L4–5 patient not yet seen by a doctor gives up, or None if they never do."""
    r = sim.records[pid]
    p = r.patient
    if r.doctor_first is not None or p.patience is None or p.level not in sim.config.patience.lwbs_levels:
        return None
    return p.arrival + p.patience


def acquire(sim, pid: int, pool, stage: str, priority=None, held: tuple = ()):
    """Wait for a place in `pool`. Returns True when granted.

    A patient who may leave without being seen (L4–5, before doctor contact) gives up
    at their patience deadline: the request is withdrawn, every place in `held`
    ((unit, pool) pairs) is released, and False is returned.
    """
    req = pool.request(pid, priority or sim.priority_fn)
    if req.triggered:
        return True
    sim.set_stage(pid, stage)
    deadline = _lwbs_deadline(sim, pid)
    if deadline is None:
        yield req
    else:
        yield req | sim.env.timeout(max(0.0, deadline - sim.env.now))
        if not req.triggered:
            pool.cancel(pid)
            sim.set_stage(pid, None)
            for unit, held_pool in held:
                sim.leave(pid, unit)
                held_pool.release(pid)
            r = sim.records[pid]
            r.lwbs = True
            r.departed = sim.env.now
            sim.emit("lwbs", pid, stage=stage)
            return False
    sim.set_stage(pid, None)
    return True


def patient_flow(sim, pid: int):
    p = sim.records[pid].patient
    if p.level is Level.L1:
        # Straight to SAUV; registration runs in parallel and never delays care.
        sim.env.process(_parallel_registration(sim, pid))
        sim.emit("placement", pid, placement="SAUV", score=0.0, reason="level 1: straight to SAUV")
        placement = "SAUV"
    else:
        if not (yield from registration(sim, pid)):
            return
        if not (yield from triage(sim, pid)):
            return
        decision = sim.policy.on_arrival(p, sim.snapshot())
        placement = decision.placement
        sim.emit("placement", pid, placement=placement, score=decision.score, reason=decision.reason)

    care = {"SAUV": sauv, "BOX": box, "FAST_TRACK": fast_track}[placement]
    unit = yield from care(sim, pid)
    if unit is None:  # left without being seen
        return
    yield from disposition(sim, pid, unit)


def _parallel_registration(sim, pid: int):
    yield sim.registration.request(pid, _fifo)
    yield sim.env.timeout(_triangular(sim.service_rng(pid), sim.config.durations.registration))
    sim.registration.release(pid)
    sim.emit("registered", pid, parallel=True)


def registration(sim, pid: int):
    if not (yield from acquire(sim, pid, sim.registration, "triage", _fifo)):
        return False
    sim.enter(pid, "REG")
    yield sim.env.timeout(_triangular(sim.service_rng(pid), sim.config.durations.registration))
    sim.leave(pid, "REG")
    sim.registration.release(pid)
    sim.emit("registered", pid, parallel=False)
    return True


def triage(sim, pid: int):
    if not (yield from acquire(sim, pid, sim.triage_nurses, "triage", _fifo)):
        return False
    sim.note_triage_start(pid)
    sim.enter(pid, "TRIAGE")
    yield sim.env.timeout(_triangular(sim.service_rng(pid), sim.config.durations.triage))
    sim.leave(pid, "TRIAGE")
    sim.triage_nurses.release(pid)
    sim.records[pid].triage_end = sim.env.now
    return True


def _see_doctor(sim, pid: int, unit: str, mean: float, kind: str):
    """Hold a doctor for one consultation (lognormal) starting now."""
    if kind == "first":
        sim.note_doctor_first(pid)
    sim.emit("doctor_start", pid, unit=unit, kind=kind)
    d = sim.config.durations
    yield sim.env.timeout(_lognormal(sim.service_rng(pid), mean, d.consult_sigma))
    sim.doctors.release(pid)


def sauv(sim, pid: int):
    bed = sim.beds["SAUV"]
    if not (yield from acquire(sim, pid, bed, "bed")):
        return None
    sim.enter(pid, "SAUV")
    if not (yield from acquire(sim, pid, sim.doctors, "doctor", held=(("SAUV", bed),))):
        return None
    start = sim.env.now
    stay = _triangular(sim.service_rng(pid), sim.config.durations.sauv)
    yield from _see_doctor(sim, pid, "SAUV", sim.config.durations.consult_mean, "first")
    remaining = start + stay - sim.env.now
    if remaining > 0:
        yield sim.env.timeout(remaining)
    return "SAUV"


def box(sim, pid: int):
    bed = sim.beds["BOX"]
    if not (yield from acquire(sim, pid, bed, "bed")):
        return None
    sim.enter(pid, "BOX")
    if not (yield from acquire(sim, pid, sim.doctors, "doctor", held=(("BOX", bed),))):
        return None
    d = sim.config.durations
    yield from _see_doctor(sim, pid, "BOX", d.consult_mean, "first")
    if not sim.records[pid].patient.needs_lab:  # drawn with p_tests_box (§4.2c)
        return "BOX"
    return (yield from tests(sim, pid))


def tests(sim, pid: int):
    """Lab and/or imaging in an observation bed, then a short reassessment."""
    p = sim.records[pid].patient
    d = sim.config.durations
    obs = sim.beds["OBS"]
    yield from acquire(sim, pid, obs, "bed")  # keeps the box until an OBS bed frees
    sim.leave(pid, "BOX")
    sim.beds["BOX"].release(pid)
    sim.enter(pid, "OBS")
    sim.emit("test_start", pid, lab=p.needs_lab, imaging=p.imaging)
    # Lab and imaging run in parallel; results are ready when the slower one is.
    delay = sim.service_rng(pid).expovariate(1 / d.lab_mean) if p.needs_lab else 0.0
    if p.imaging:
        mean = d.imaging_mean[p.imaging] * sim.imaging_multiplier()
        delay = max(delay, sim.service_rng(pid).expovariate(1 / mean))
    yield sim.env.timeout(delay)
    sim.emit("test_end", pid)
    yield from acquire(sim, pid, sim.doctors, "doctor")
    yield from _see_doctor(sim, pid, "OBS", d.consult_mean / 2, "reassess")
    return "OBS"


def fast_track(sim, pid: int):
    room = sim.beds["FAST_TRACK"]
    if not (yield from acquire(sim, pid, room, "fast_track")):
        return None
    sim.enter(pid, "FAST_TRACK")
    if not (yield from acquire(sim, pid, sim.fast_track_staff, "fast_track",
                               held=(("FAST_TRACK", room),))):
        return None
    sim.note_doctor_first(pid)
    sim.emit("doctor_start", pid, unit="FAST_TRACK", kind="first")
    yield sim.env.timeout(_triangular(sim.service_rng(pid), sim.config.durations.fast_track))
    sim.fast_track_staff.release(pid)
    return "FAST_TRACK"


def disposition(sim, pid: int, unit: str):
    """Route completed front-door care to home, downstream units, or ward boarding."""
    r = sim.records[pid]
    outcome = r.patient.outcome
    if outcome == "uhcd" and not r.patient.stable:
        sim.emit("safety_reroute", pid, from_outcome="uhcd", to_outcome="ward")
        outcome = "ward"
    if outcome in ("uhcd", "usr"):
        target = outcome.upper()
        pool = sim.beds[target]
        if not (yield from acquire(sim, pid, pool, "bed")):
            return
        sim.leave(pid, unit)
        sim.beds[unit].release(pid)
        sim.enter(pid, target)
        if target == "UHCD":
            mean, sigma = sim.config.durations.uhcd_median, sim.config.durations.uhcd_sigma
            mu = math.log(mean)
        else:
            mean, sigma = sim.config.durations.usr_mean, sim.config.durations.usr_sigma
            mu = math.log(mean) - sigma ** 2 / 2
        stay = min(sim.service_rng(pid).lognormvariate(mu, sigma),
                   sim.config.durations.uhcd_cap if target == "UHCD" else sim.config.durations.usr_cap)
        yield sim.env.timeout(stay)
        sim.leave(pid, target)
        pool.release(pid)
        r.departed = sim.env.now
        sim.emit("departure", pid, outcome=outcome, from_unit=target)
        return
    if outcome in ("ward", "icu"):
        r.admit_decision = sim.env.now
        if sim._free_ward_beds:
            sim._free_ward_beds -= 1
            sim.leave(pid, unit)
            sim.beds[unit].release(pid)
            r.departed = sim.env.now
            sim.emit("departure", pid, outcome=outcome, from_unit=unit)
            return
        sim._ward_boarders.append((r.admit_decision, sim._board_seq, pid, unit, outcome))
        sim._board_seq += 1
        sim._ward_boarders.sort()
        sim.emit("board", pid, outcome=outcome, from_unit=unit)
        yield sim.env.event()
        return
    sim.leave(pid, unit)
    sim.beds[unit].release(pid)
    r.departed = sim.env.now
    sim.emit("departure", pid, outcome=outcome, from_unit=unit)
    return
