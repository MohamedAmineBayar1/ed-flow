"""Steppable SimPy model of the emergency department (§4.2).

`EDSimulation` owns the clock, the pools, the random streams, arrivals, shift
changes and the state snapshot. The per-patient phases (registration, triage,
SAUV / box / fast track, tests, disposition) live in `edflow.sim.flow`.
"""

import dataclasses
import math
import random
from collections import deque
from dataclasses import dataclass
from statistics import fmean

import simpy

from edflow.model.arrivals import arrival_rate_per_hour
from edflow.model.patient import Patient, PatientGenerator, PatientRecord
from edflow.model.triage import Level, TARGET_MIN
from edflow.params import EDConfig, Mix
from edflow.policy.base import Policy
from edflow.scenarios import Scenario
from edflow.sim.beds import BedPool
from edflow.sim.events import Event, EventLog
from edflow.sim import flow
from edflow.sim.metrics import compute_metrics
from edflow.sim.state import UNITS, EDState, WaitingInfo, Move


@dataclass
class SimResult:
    records: list[PatientRecord]
    metrics: dict
    log: EventLog
    sim: "EDSimulation"


@dataclass(order=True)
class WardBoarder:
    admit_decision: float
    sequence: int
    patient_id: int
    unit: str
    outcome: str


def apply_overrides(config: EDConfig, scenario: Scenario | None) -> EDConfig:
    """Return `config` with the scenario's capacity and staff overrides applied."""
    if scenario is None:
        return config
    return dataclasses.replace(
        config,
        capacities=dataclasses.replace(config.capacities, **scenario.capacity_overrides),
        staff=dataclasses.replace(config.staff, **scenario.staff_overrides),
    )


def is_day(t: float, config: EDConfig) -> bool:
    tm = config.timing
    return tm.day_start_h <= (t // 60) % 24 < tm.night_start_h


class EDSimulation:
    def __init__(self, config: EDConfig, scenario: Scenario | None, policy: Policy | None, seed: int):
        self.scenario = scenario
        self._base_config = config
        self._override_config = apply_overrides(config, scenario)
        self.config = (config if scenario and scenario.override_window is not None
                       else self._override_config)
        if scenario and scenario.override_window is not None:
            allowed_capacity = {"triage_day", "triage_night"}
            allowed_staff = {"doctors_day", "doctors_night"}
            if (set(scenario.capacity_overrides) - allowed_capacity or
                    set(scenario.staff_overrides) - allowed_staff):
                raise ValueError("windowed scenario may override only triage and doctor shift fields")
            start, end = scenario.override_window
            if start < 0 or end <= start:
                raise ValueError("scenario override_window must have increasing nonnegative bounds")
        self.seed = seed
        self.env = simpy.Environment()
        self.log = EventLog()
        self.records: dict[int, PatientRecord] = {}
        self._cursor = 0

        # Independent streams (common random numbers): the arrival stream draws every
        # arrival time and patient attribute and nothing else, so the same seed gives the
        # same patients whatever the policy does. Routing randomness goes to the policy.
        self.arrival_rng = random.Random(f"{seed}:arrivals")
        self.burst_rng = random.Random(f"{seed}:bursts")
        # Service times come from one stream per patient, so a patient's durations do not
        # depend on the order in which the policy makes events happen.
        self._service_rngs: dict[int, random.Random] = {}
        self.routing_rng = random.Random(f"{seed}:routing")
        if policy is None:
            from edflow.policy.fixed import FixedRulesPolicy  # lazy: policy.fixed imports sim.state
            policy = FixedRulesPolicy(self.config)
        self.policy = policy
        if hasattr(self.policy, "rng"):
            self.policy.rng = self.routing_rng
        self._generator = PatientGenerator(self.config, self.arrival_rng)
        self._burst_generator = PatientGenerator(self.config, self.burst_rng)

        caps, staff = self.config.capacities, self.config.staff
        env = self.env
        self.registration = BedPool(env, "REG", caps.registration)
        self.triage_nurses = BedPool(env, "TRIAGE", 0)
        self.doctors = BedPool(env, "DOCTORS", 0)
        self.fast_track_staff = BedPool(env, "FAST_TRACK_STAFF", staff.fast_track_staff)
        self.beds = {
            "SAUV": BedPool(env, "SAUV", caps.sauv),
            "BOX": BedPool(env, "BOX", caps.box),
            "FAST_TRACK": BedPool(env, "FAST_TRACK", caps.fast_track),
            "OBS": BedPool(env, "OBS", caps.obs),
            "UHCD": BedPool(env, "UHCD", caps.uhcd),
            "USR": BedPool(env, "USR", caps.usr),
        }
        self._next_id = 0
        self._processes = {}
        self._extra_triage_posts = 0
        self._team_triage_on = False
        self._lent: list[tuple[str, str]] = []
        self._flex_used = {"nurse": 0, "doctor": 0}
        self._uhcd_hallway: set[int] = set()
        self._hallway_requests = {}
        self._test_delays: dict[int, tuple[float, float]] = {}
        self._team_triage_patients: set[int] = set()
        self._test_ready_at: dict[int, float] = {}
        self._unit_count = {u: 0 for u in UNITS}
        self._stage: dict[int, str] = {}  # patient -> waiting stage
        self._waiting_unit: dict[int, str] = {}
        self.pending_suggestions = {}
        self._suggestion_id = 0
        self._last_event_supervision = float("-inf")
        self._arrivals: deque[float] = deque()
        self._triage_delays: deque[tuple[float, float]] = deque()  # (triage start, delay)
        self._doctor_delays: deque[tuple[float, Level, float]] = deque()  # (doctor_first, level, delay)
        self._version = 0
        self._ward_rng = random.Random(f"{seed}:ward")
        self._ward_boarders: list[WardBoarder] = []
        self._board_events = {}
        self._board_seq = 0
        self._free_ward_beds = 0
        self._occupancy_used_area = {u: 0.0 for u in UNITS}
        self._occupancy_capacity_area = {u: 0.0 for u in UNITS}
        self._occupancy_last_t = 0.0
        self._snap_key: tuple | None = None
        self._snap: EDState | None = None
        self._arrivals_stop_at: float | None = None

        self._apply_shift()

        env.process(self._shift_loop())
        if scenario and scenario.override_window is not None:
            env.process(self._override_window_loop(*scenario.override_window))
        env.process(self._arrival_loop())
        env.process(self._ward_release_loop())
        self._supervision_enabled = getattr(self.policy, "supervise_interval", None) is not None
        if self._supervision_enabled:
            env.process(self._supervisor_timer())
        for start, count, level in (scenario.bursts if scenario else ()):
            env.process(self._burst(start, count, level))

    # --- public API ------------------------------------------------------------------------

    @property
    def now(self) -> float:
        return self.env.now

    def step(self, until: float) -> list[Event]:
        """Advance to `until` (resumable) and return the events emitted since the last step."""
        if until > self.env.now:
            self.env.run(until=until)
        new = self.log.since(self._cursor)
        self._cursor = len(self.log.all)
        return new

    def _unit_capacity(self, unit: str) -> int:
        if unit == "REG":
            return self.registration.capacity
        if unit == "TRIAGE":
            return self.triage_nurses.capacity
        if unit == "WARD_OVERFLOW":
            return self.config.capacities.ward_overflow
        return self.beds[unit].capacity

    def set_unit_capacity(self, unit: str, capacity: int) -> None:
        """Change a unit capacity after closing its occupancy integral interval."""
        self._accumulate_occupancy()
        if unit == "TRIAGE":
            self.triage_nurses.capacity = capacity
        elif unit in self.beds:
            self.beds[unit].capacity = capacity
        else:
            raise KeyError(f"unit capacity is not adjustable: {unit}")

    def _accumulate_occupancy(self) -> None:
        now = self.env.now
        start = max(self._occupancy_last_t, self.config.sim.warmup_min)
        elapsed = max(0.0, now - start)
        if elapsed:
            for unit in UNITS:
                self._occupancy_used_area[unit] += self._unit_count[unit] * elapsed
                self._occupancy_capacity_area[unit] += self._unit_capacity(unit) * elapsed
        self._occupancy_last_t = now

    def _ward_release_loop(self):
        multiplier = self.scenario.ward_release_multiplier if self.scenario else 1.0
        rate = self.config.ward.release_rate_per_hour * multiplier / 60
        if rate <= 0:
            return
        while True:
            yield self.env.timeout(self._ward_rng.expovariate(rate))
            if self._ward_boarders:
                self._release_ward_bed()
            elif self._free_ward_beds < self.config.ward.max_free_beds:
                self._free_ward_beds += 1

    def add_patient(self, p: Patient) -> None:
        """Inject a patient who arrives at `p.arrival` (now, with arrival reset, if already past)."""
        if p.id in self.records:
            raise ValueError(f"patient {p.id} already exists")
        self._next_id = max(self._next_id, p.id + 1)
        if p.arrival <= self.env.now:
            # A past arrival time would make waits and the LWBS deadline start in the past.
            self._admit(dataclasses.replace(p, arrival=self.env.now))
        else:
            def later():
                yield self.env.timeout(p.arrival - self.env.now)
                self._admit(p)
            self.env.process(later())

    def snapshot(self) -> EDState:
        key = (self.env.now, self._version)
        if key != self._snap_key:
            self._snap, self._snap_key = self._build_snapshot(), key
        return self._snap

    def apply_move(self, m: Move) -> tuple[bool, str]:
        from edflow.agents.guardrails import check_move
        ok, reason = check_move(m, self.snapshot(), self.records)
        if ok and m.kind == "to_fast_track" and any(pid not in self.beds["BOX"].waiting for pid in m.patient_ids):
            ok, reason = False, "patient no longer eligible"
        if ok:
            if m.kind == "open_triage_post":
                self._flex_used["nurse"] += 1; self._extra_triage_posts += 1; self._apply_shift()
            elif m.kind == "close_triage_post":
                self._flex_used["nurse"] -= 1; self._extra_triage_posts -= 1; self._apply_shift()
            elif m.kind == "team_triage_on":
                self._flex_used["doctor"] += 1; self._team_triage_on = True; self._apply_shift()
            elif m.kind == "team_triage_off":
                self._flex_used["doctor"] -= 1; self._team_triage_on = False; self._apply_shift()
            elif m.kind == "lend_bed":
                src, dst = m.params["from"], m.params["to"]
                self._lent.append((src, dst))
                self._apply_shift()
            elif m.kind == "return_bed":
                direction = m.params.get("direction")
                if m.params.get("from") and m.params.get("to"):
                    direction = f"{m.params['from']}->{m.params['to']}"
                index = next(i for i, pair in enumerate(self._lent) if not direction or f"{pair[0]}->{pair[1]}" == direction)
                self._lent.pop(index)
                self._apply_shift()
            elif m.kind == "to_fast_track":
                for pid in m.patient_ids:
                    cancelled = self.beds["BOX"].cancel(pid)
                    if cancelled:
                        self.set_stage(pid, None)
                        proc = self._processes.get(pid)
                        if proc and proc.is_alive:
                            proc.interrupt("to_fast_track")
            elif m.kind == "move_boarders":
                selected = set(m.patient_ids)
                updated = []
                for boarder in self._ward_boarders:
                    if boarder.patient_id not in selected:
                        updated.append(boarder); continue
                    pid, unit = boarder.patient_id, boarder.unit
                    self.leave(pid, unit); self.beds[unit].release(pid)
                    self.enter(pid, "WARD_OVERFLOW")
                    self.records[pid].departed = self.env.now
                    self.emit("departure", pid, outcome=boarder.outcome, from_unit=unit, to="WARD_OVERFLOW")
                    updated.append(dataclasses.replace(boarder, unit="WARD_OVERFLOW"))
                    board_event = self._board_events.pop(pid, None)
                    if board_event is not None and not board_event.triggered:
                        board_event.succeed()
                self._ward_boarders = sorted(updated)
            self.emit("move_applied", None, kind=m.kind, reason=m.reason, triggers=m.triggers, patient_ids=m.patient_ids)
            note_applied = getattr(self.policy, "note_move_applied", None)
            if note_applied:
                note_applied(m, self.env.now)
        else:
            self.emit("move_rejected", None, kind=m.kind, reason=reason, patient_ids=m.patient_ids)
        return ok, reason

    # --- helpers used by the flow phases -------------------------------------------------

    def service_rng(self, pid: int) -> random.Random:
        """The patient's own service-time stream (common random numbers across policies)."""
        rng = self._service_rngs.get(pid)
        if rng is None:
            rng = self._service_rngs[pid] = random.Random(f"{self.seed}:service:{pid}")
        return rng

    def emit(self, kind: str, pid: int | None, /, **data) -> None:
        self._version += 1
        self.log.emit(Event(self.env.now, kind, pid, data))
        if self._supervision_enabled and kind in ("staff_change",):
            self._queue_supervision(kind)

    def enter(self, pid: int, unit: str) -> None:
        self._accumulate_occupancy()
        was_below_capacity = self._unit_count[unit] < self._unit_capacity(unit)
        self.records[pid].units.append((unit, self.env.now, None))
        self._unit_count[unit] += 1
        self.emit("unit_enter", pid, unit=unit)
        if (self._supervision_enabled and was_below_capacity and unit in ("BOX", "SAUV", "OBS", "FAST_TRACK", "UHCD")
                and self._unit_count[unit] >= self._unit_capacity(unit)):
            self._queue_supervision("unit_full")

    def leave(self, pid: int, unit: str) -> None:
        self._accumulate_occupancy()
        units = self.records[pid].units
        for i in range(len(units) - 1, -1, -1):
            name, start, end = units[i]
            if name == unit and end is None:
                units[i] = (name, start, self.env.now)
                break
        else:
            raise RuntimeError(f"patient {pid} is not in {unit}")
        self._unit_count[unit] -= 1
        self.emit("unit_exit", pid, unit=unit)

    def set_stage(self, pid: int, stage: str | None, unit: str | None = None) -> None:
        self._version += 1
        if stage is None:
            self._stage.pop(pid, None)
            self._waiting_unit.pop(pid, None)
        else:
            self._stage[pid] = stage
            self._waiting_unit[pid] = {"FAST_TRACK_STAFF": "FAST_TRACK"}.get(unit or stage, unit or stage)

    def priority_fn(self, pid: int) -> float:
        """Policy priority, evaluated when a place frees."""
        p = self.records[pid].patient
        return self.policy.priority(p, self.env.now - p.arrival, self.snapshot())

    def note_triage_start(self, pid: int) -> None:
        r = self.records[pid]
        r.triage_start = self.env.now
        self._triage_delays.append((self.env.now, self.env.now - r.patient.arrival))

    def _queue_supervision(self, trigger: str) -> None:
        if self.env.now - self._last_event_supervision < self.config.supervisor.event_min_gap:
            return
        self._last_event_supervision = self.env.now
        def later():
            yield self.env.timeout(0)
            self._supervise(trigger)
        self.env.process(later())

    def _supervisor_timer(self):
        interval = self.policy.supervise_interval
        while True:
            yield self.env.timeout(interval)
            self._supervise("timer")

    def _supervise(self, trigger: str) -> None:
        moves = self.policy.supervise(self.snapshot(), trigger)
        fired = getattr(self.policy, "last_fired", None)
        if fired is None:
            fired = sorted({name for move in moves for name in move.triggers})
        if fired:
            self.emit("supervisor", None, trigger=trigger, fired=fired, moves=len(moves))
        for move in moves:
            if getattr(self.policy, "mode", "apply") == "suggest":
                self._suggestion_id += 1
                sid = self._suggestion_id
                self.pending_suggestions[sid] = move
                self.emit("suggestion", None, suggestion_id=sid, kind=move.kind, patient_ids=move.patient_ids,
                          params=move.params, reason=move.reason, triggers=move.triggers,
                          expires_at=self.env.now + self.config.supervisor.suggestion_expiry)
            else:
                self.apply_move(move)

    def note_doctor_first(self, pid: int) -> None:
        r = self.records[pid]
        if r.doctor_first is not None:
            return
        r.doctor_first = self.env.now
        self._doctor_delays.append((self.env.now, r.patient.level, self.env.now - r.patient.arrival))

    def imaging_multiplier(self) -> float:
        sc = self.scenario
        if sc is None:
            return 1.0
        window = sc.imaging_window
        if window is None or window[0] <= self.env.now < window[1]:
            return sc.imaging_multiplier
        return 1.0

    # --- processes -------------------------------------------------------------------------

    def _apply_shift(self) -> None:
        active = (self._override_config if self._window_active(self.env.now)
                  else self._base_config) if self.scenario and self.scenario.override_window is not None else self.config
        caps, staff = active.capacities, active.staff
        day = is_day(self.env.now, self.config)
        self.set_unit_capacity("TRIAGE", max(0, caps.triage_day if day else caps.triage_night) + self._extra_triage_posts)
        self.doctors.capacity = max(0, (staff.doctors_day if day else staff.doctors_night) - int(self._team_triage_on))
        self.set_unit_capacity("BOX", max(0, caps.box - self._extra_triage_posts))
        for unit in ("SAUV", "UHCD"):
            delta = sum((1 if dst == unit else 0) - (1 if src == unit else 0) for src, dst in self._lent)
            self.set_unit_capacity(unit, getattr(caps, unit.lower()) + delta)

    def _window_active(self, t: float) -> bool:
        window = self.scenario.override_window if self.scenario else None
        return window is not None and window[0] <= t < window[1]

    def _override_window_loop(self, start: float, end: float):
        for boundary in (start, end):
            if boundary > self.env.now:
                yield self.env.timeout(boundary - self.env.now)
            self._apply_shift()
            self.emit("staff_change", None,
                      shift="day" if is_day(self.env.now, self.config) else "night",
                      doctors=self.doctors.capacity, triage_nurses=self.triage_nurses.capacity,
                      window=True)

    def board_for_ward(self, pid: int, unit: str, outcome: str):
        """Board a completed admission in its current ED bed until a ward bed frees."""
        rec = self.records[pid]
        rec.admit_decision = self.env.now
        if self._free_ward_beds:
            self._free_ward_beds -= 1
            self.leave(pid, unit)
            self.beds[unit].release(pid)
            self._depart(pid, outcome, unit)
            return
        self._ward_boarders.append(WardBoarder(rec.admit_decision, self._board_seq, pid, unit, outcome))
        self._board_seq += 1
        self._ward_boarders.sort()
        self.emit("board", pid, outcome=outcome, from_unit=unit)
        self._board_events[pid] = self.env.event()
        yield self._board_events[pid]

    def _release_ward_bed(self) -> None:
        boarder = self._ward_boarders.pop(0)
        pid, unit = boarder.patient_id, boarder.unit
        if unit == "WARD_OVERFLOW":
            self.leave(pid, "WARD_OVERFLOW")
            self.emit("overflow_exit", pid, to=boarder.outcome)
            return
        self.leave(pid, unit)
        self.beds[unit].release(pid)
        self._depart(pid, boarder.outcome, unit)

    def _depart(self, pid: int, outcome: str, from_unit: str) -> None:
        rec = self.records[pid]
        if rec.departed is not None:
            raise RuntimeError(f"patient {pid} departed more than once")
        rec.departed = self.env.now
        self.emit("departure", pid, outcome=outcome, from_unit=from_unit)

    def _shift_loop(self):
        while True:
            t = self.env.now
            minute_of_day = t % 1440
            day_start, night_start = self.config.timing.day_start_h * 60, self.config.timing.night_start_h * 60
            if minute_of_day < day_start:
                nxt = t - minute_of_day + day_start
            elif minute_of_day < night_start:
                nxt = t - minute_of_day + night_start
            else:
                nxt = t - minute_of_day + 1440 + day_start
            yield self.env.timeout(nxt - t)
            self._apply_shift()  # a capacity increase serves waiting requests at once
            self.emit("staff_change", None, shift="day" if is_day(self.env.now, self.config) else "night",
                      doctors=self.doctors.capacity, triage_nurses=self.triage_nurses.capacity)

    def _arrival_loop(self):
        sc = self.scenario
        mix = sc.mix if sc else None
        while True:
            if self._arrivals_stop_at is not None and self.env.now >= self._arrivals_stop_at:
                return
            hour_index = int(self.env.now // 60)
            hour = hour_index % 24
            mult = (sc.arrival_multiplier * sc.hourly_multiplier.get(hour, 1.0)) if sc else 1.0
            rate = arrival_rate_per_hour(hour, self.config, mult) / 60
            to_boundary = (hour_index + 1) * 60 - self.env.now
            if self._arrivals_stop_at is not None:
                to_boundary = min(to_boundary, self._arrivals_stop_at - self.env.now)
                if to_boundary <= 0:
                    return
            if rate <= 0:
                yield self.env.timeout(to_boundary)
                continue
            gap = self.arrival_rng.expovariate(rate)
            if gap >= to_boundary:  # memoryless: redraw at the next hour's rate
                yield self.env.timeout(to_boundary)
                continue
            yield self.env.timeout(gap)
            if self._arrivals_stop_at is not None and self.env.now >= self._arrivals_stop_at:
                return
            self._admit(self._generator.make(self._new_id(), self.env.now, mix))

    def _burst(self, start: float, count: int, level: Level):
        """`count` extra patients of `level`, evenly spread over `timing.burst_spread_min` from `start`."""
        mix = Mix(levels={level: 1.0})
        for i in range(count):
            t = start + self.config.timing.burst_spread_min * i / count
            if t > self.env.now:
                yield self.env.timeout(t - self.env.now)
            if self._arrivals_stop_at is not None and self.env.now >= self._arrivals_stop_at:
                return
            self._admit(self._burst_generator.make(self._new_id(), self.env.now, mix))

    def _new_id(self) -> int:
        self._next_id += 1
        return self._next_id - 1

    def _admit(self, p: Patient) -> None:
        self.records[p.id] = PatientRecord(p)
        # In apply mode team triage stops automatically when an L1 arrives, freeing its doctor.
        # In suggest mode (Control Room) nothing changes without the operator: team triage stays on
        # until they stop it or accept the supervisor's team_triage_off suggestion.
        if self._supervision_enabled and p.level is Level.L1 and getattr(self.policy, "mode", "apply") == "apply":
            if self._team_triage_on:
                self.apply_move(Move("team_triage_off", reason="L1 needs a doctor", triggers=("l1_priority",)))
        self._arrivals.append(self.env.now)
        self.emit("arrival", p.id, level=p.level.value)
        if self._supervision_enabled:
            window = self.config.supervisor.burst_window
            recent = sum(t >= self.env.now - window for t in self._arrivals)
            # Supervisor must not read scenario parameters; compare against base arrival profile.
            expected = arrival_rate_per_hour(int(self.env.now // 60) % 24, self.config, 1.0) * window / 60
            if recent > self.config.supervisor.burst_factor * expected:
                self._queue_supervision("arrival_burst")
            if p.level is not Level.L1:
                delay = TARGET_MIN[p.level]
                def target_check(pid=p.id, delay=delay):
                    yield self.env.timeout(max(0, p.arrival + delay - self.env.now))
                    rec = self.records.get(pid)
                    if rec and rec.departed is None and rec.doctor_first is None:
                        self._queue_supervision("over_target")
                self.env.process(target_check())
        self._test_delays[p.id] = flow.draw_test_delays(self, p.id)
        self._processes[p.id] = self.env.process(flow.patient_flow(self, p.id))

    # --- snapshot --------------------------------------------------------------------------

    def _build_snapshot(self) -> EDState:
        now = self.env.now
        horizon = now - self.config.timing.recent_window_min
        while self._arrivals and self._arrivals[0] <= horizon:
            self._arrivals.popleft()
        for q in (self._triage_delays, self._doctor_delays):
            while q and q[0][0] <= horizon:
                q.popleft()

        caps = self.config.capacities
        capacity = {
            "REG": self.registration.capacity, "TRIAGE": self.triage_nurses.capacity,
            **{unit: pool.capacity for unit, pool in self.beds.items()},
            "WARD_OVERFLOW": caps.ward_overflow,
        }
        occupancy = {u: (self._unit_count[u], capacity[u]) for u in UNITS}

        waiting = []
        for pid, stage in self._stage.items():
            r = self.records[pid]
            p = r.patient
            waited = now - p.arrival
            over = r.doctor_first is None and waited > TARGET_MIN[p.level]
            waiting.append(WaitingInfo(pid, p.level, stage, waited, p.stable, p.simple_case, over,
                                       self._waiting_unit.get(pid), p.needs_stretcher))
        for pid in self._uhcd_hallway:
            p = self.records[pid].patient
            waiting.append(WaitingInfo(pid, p.level, "bed", now - p.arrival, p.stable, p.simple_case,
                                        False, "UHCD", p.needs_stretcher))

        # Recent indicators include patients still waiting, so a stalled stage (e.g. no
        # triage nurse) shows up as a growing delay instead of an empty window.
        triage = [d for _, d in self._triage_delays]
        triage += [w.waited for w in waiting if w.stage == "triage"]
        unseen = [(self.records[w.id].patient.level, w.waited) for w in waiting
                  if self.records[w.id].doctor_first is None]
        d2d = {}
        for level in Level:
            values = [d for _, lv, d in self._doctor_delays if lv is level]
            values += [d for lv, d in unseen if lv is level]
            d2d[level.value] = fmean(values) if values else None

        staff = self.config.staff
        return EDState(
            now=now,
            hour=int(now // 60) % 24,
            occupancy=occupancy,
            waiting=tuple(sorted(waiting, key=lambda w: w.id)),
            boarders=tuple(item.patient_id for item in sorted(self._ward_boarders) if item.unit != "WARD_OVERFLOW"),
            triage_delay_recent=fmean(triage) if triage else 0.0,
            arrivals_last_hour=len(self._arrivals),
            door_to_doctor_recent=d2d,
            flex_free={"doctor": staff.flex_doctor - self._flex_used["doctor"], "nurse": staff.flex_nurse - self._flex_used["nurse"]},
            lent=tuple(f"{src}->{dst}" for src, dst in self._lent),
            team_triage_on=self._team_triage_on,
            extra_triage_posts=self._extra_triage_posts,
            hallway=tuple(sorted(self._uhcd_hallway)),
            stable_boarders=tuple(item.patient_id for item in sorted(self._ward_boarders) if item.unit != "WARD_OVERFLOW" and self.records[item.patient_id].patient.stable),
            doctor_occupancy=(self.doctors.used, self.doctors.capacity),
        )


def run_simulation(config: EDConfig, scenario: Scenario | None = None, policy: Policy | None = None,
                   seed: int = 1, days: int | None = None) -> SimResult:
    sim = EDSimulation(config, scenario, policy, seed)
    warmup = config.sim.warmup_min
    measured_days = days if days is not None else config.sim.days
    # `days` is the number of measured days after warm-up.
    arrival_end = warmup + measured_days * 1440
    sim._arrivals_stop_at = arrival_end
    sim.step(arrival_end)

    # Time-weighted occupancy covers the measured window [warmup, arrival_end) only: freeze it here.
    sim._accumulate_occupancy()
    occupancy = {}
    for unit in UNITS:
        capacity_area = sim._occupancy_capacity_area[unit]
        occupancy[unit] = (sim._occupancy_used_area[unit] / capacity_area if capacity_area else None)

    # Drain: no new arrivals, but service, ward releases, supervision and LWBS keep running until
    # every patient who arrived in the measured window has finished, or drain_max_min has passed.
    # Without it, patients still in the ED at the horizon would silently drop out of the metrics.
    drain_deadline = arrival_end + config.sim.drain_max_min
    pending = [r for r in sim.records.values()
               if warmup <= r.patient.arrival < arrival_end and r.departed is None and not r.lwbs]
    while pending and sim.env.now < drain_deadline:
        sim.step(min(sim.env.now + 60, drain_deadline))
        pending = [r for r in pending if r.departed is None and not r.lwbs]

    return SimResult(list(sim.records.values()),
                     compute_metrics(list(sim.records.values()), occupancy, warmup, arrival_end,
                                     observed_until=sim.now),
                     sim.log, sim)
