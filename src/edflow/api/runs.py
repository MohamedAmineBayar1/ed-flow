"""Thread-safe run orchestration for the Simulation Lab and Control Room."""

import math
import json
import os
import threading
import time
import uuid
from dataclasses import asdict, dataclass, is_dataclass
from enum import Enum
from pathlib import Path
from typing import Literal

from edflow.agents.explain import Explainer
from edflow.agents.policy import AgentPolicy
from edflow.params import EDConfig
from edflow.policy.fixed import FixedRulesPolicy
from edflow.scenarios import SCENARIOS
from edflow.sim.engine import EDSimulation
from edflow.sim.metrics import compute_metrics
from edflow.sim.state import Move


def to_jsonable(obj):
    """Convert model values recursively into strict JSON-compatible values."""
    if is_dataclass(obj) and not isinstance(obj, type):
        return to_jsonable(asdict(obj))
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, dict):
        return {str(to_jsonable(k)): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [to_jsonable(value) for value in obj]
    if isinstance(obj, float) and not math.isfinite(obj):
        return None
    return obj


def _event_dict(event):
    return to_jsonable({"t": event.t, "kind": event.kind, "patient_id": event.patient_id, "data": event.data})


def _side_payload(sim, events, paused):
    snapshot = sim.snapshot()
    records = list(sim.records.values())
    metrics = compute_metrics(records, {}, warmup=0)
    metrics = {key: metrics[key] for key in ("door_to_doctor_mean", "door_to_triage_mean", "within_target_critical", "lwbs_rate")}
    metrics["waiting_count"] = len(snapshot.waiting)
    queued = sorted(snapshot.waiting,
                    key=lambda w: sim.policy.priority(sim.records[w.id].patient, w.waited, snapshot), reverse=True)
    queue = [{"id": w.id, "level": w.level, "stage": w.stage, "unit": w.unit, "waited": w.waited,
              "over_target": w.over_target} for w in queued[:50]]
    encoded_events = [_event_dict(event) for event in events]
    dropped = max(0, len(encoded_events) - 500)
    payload = {"events": encoded_events[-500:], "kpi": metrics,
               "occupancy": {unit: {"used": used, "capacity": capacity}
                             for unit, (used, capacity) in snapshot.occupancy.items()}, "queue": queue}
    payload["events_truncated"] = dropped
    return to_jsonable(payload)


class _BaseRun:
    def __init__(self, speed):
        self.speed = self._validate_speed(speed)
        self.paused = False
        self.lock = threading.Lock()
        self._last_advance = time.monotonic()

    MAX_STEP_SECONDS = 2.0  # cap one advance so a stalled client cannot make the sim jump

    def due_minutes(self) -> float:
        """Sim minutes owed since the last call: speed (sim-min per second) x wall time elapsed.

        Every stream client calls this before ticking, so the run advances at its speed however
        many clients are connected: each client gets only the time since the previous call."""
        with self.lock:
            now = time.monotonic()
            elapsed = min(max(0.0, now - self._last_advance), self.MAX_STEP_SECONDS)
            self._last_advance = now
            return 0.0 if self.paused else self.speed * elapsed

    @staticmethod
    def _validate_speed(value):
        value = float(value)
        if not 0 < value <= 1440:
            raise ValueError("speed must be greater than 0 and at most 1440")
        return value

    def set_speed(self, value):
        with self.lock:
            self.speed = self._validate_speed(value)

    def pause(self):
        with self.lock:
            self.paused = True

    def resume(self):
        with self.lock:
            self.paused = False
            self._last_advance = time.monotonic()  # time spent paused is not owed


class LabRun(_BaseRun):
    def __init__(self, scenario_key, seed, speed=60.0, config=None):
        if scenario_key not in SCENARIOS:
            raise KeyError(scenario_key)
        super().__init__(speed)
        self.scenario_key, self.seed = scenario_key, seed
        self.config = config or EDConfig.default()
        scenario = SCENARIOS[scenario_key]
        self.fixed = EDSimulation(self.config, scenario, FixedRulesPolicy(self.config), seed)
        self.agents = EDSimulation(self.config, scenario, AgentPolicy(self.config, mode="apply"), seed)

    @property
    def t(self):
        return self.fixed.now

    def tick(self, sim_minutes):
        with self.lock:
            events_fixed, events_agents = [], []
            finished_at = self.config.sim.warmup_min + self.config.sim.days * 1440  # warm-up + measured days, as in benchmarks
            if not self.paused and self.t < finished_at:
                target = min(finished_at, self.t + max(0.0, float(sim_minutes)))
                events_fixed = self.fixed.step(target)
                events_agents = self.agents.step(target)
            return to_jsonable({"t": self.t, "paused": self.paused, "finished": self.t >= finished_at,
                                "fixed": _side_payload(self.fixed, events_fixed, self.paused),
                                "agents": _side_payload(self.agents, events_agents, self.paused)})


@dataclass
class Suggestion:
    sid: str
    created_t: float
    move: Move
    explanation: str
    status: Literal["pending", "accepted", "rejected", "expired"] = "pending"
    rejected_reason: str = ""  # guardrail reason when an accepted move could not be applied


class ControlRun(_BaseRun):
    def __init__(self, scenario_key="normal_weekday", seed=101, speed=5.0, config=None,
                 cache_path="results/explain_cache.jsonl", use_llm=None):
        if scenario_key not in SCENARIOS:
            raise KeyError(scenario_key)
        super().__init__(speed)
        self.scenario_key, self.seed = scenario_key, seed
        self.config = config or EDConfig.default()
        self.explainer = Explainer(Path(cache_path), use_llm=(os.getenv("EDFLOW_USE_LLM") == "1" if use_llm is None else use_llm))
        self.policy = AgentPolicy(self.config, mode="suggest", explainer=self.explainer)
        self.sim = EDSimulation(self.config, SCENARIOS[scenario_key], self.policy, seed)
        self.suggestions: dict[str, Suggestion] = {}
        self._known_ids = set()

    @property
    def t(self):
        return self.sim.now

    @staticmethod
    def _move_key(move):
        return (move.kind, tuple(sorted(move.patient_ids)), json.dumps(move.params, sort_keys=True, default=str))

    def _duplicate_of_pending(self, move):
        key = self._move_key(move)
        return any(s.status == "pending" and self._move_key(s.move) == key for s in self.suggestions.values())

    def _expire(self):
        """Mark overdue suggestions expired. Their events go through the sim log only, so the
        next `sim.step` delivers each one exactly once."""
        for suggestion in self.suggestions.values():
            if suggestion.status == "pending" and self.t - suggestion.created_t > self.config.supervisor.suggestion_expiry:
                suggestion.status = "expired"
                self.sim.pending_suggestions.pop(int(suggestion.sid), None)
                self.sim.emit("suggestion_expired", None, suggestion_id=int(suggestion.sid))

    def tick(self, sim_minutes):
        with self.lock:
            # Events emitted between ticks (decisions, expiries) are collected by sim.step below.
            events = []
            finished_at = self.config.sim.warmup_min + self.config.sim.days * 1440  # warm-up + measured days, as in benchmarks
            if not self.paused and self.t < finished_at:
                new = self.sim.step(min(finished_at, self.t + max(0.0, float(sim_minutes))))
                events.extend(new)
                for event in new:
                    if event.kind != "suggestion":
                        continue
                    sid = str(event.data["suggestion_id"])
                    if sid in self._known_ids:
                        continue
                    move = self.sim.pending_suggestions.get(int(sid))
                    if move is None:
                        continue
                    self._known_ids.add(sid)
                    if self._duplicate_of_pending(move):
                        # The supervisor re-proposes the same move each cycle while it is pending;
                        # keep the first card (and its expiry clock) instead of stacking copies.
                        self.sim.pending_suggestions.pop(int(sid), None)
                        continue
                    # The policy's explain node has already turned move.reason into the explanation.
                    self.suggestions[sid] = Suggestion(sid, event.t, move, move.reason)
            self._expire()
            events.extend(self.sim.step(self.t))  # no time passes; returns events not yet sent
            pending = [to_jsonable(s) for s in self.suggestions.values() if s.status == "pending"]
            recent = [to_jsonable(s) for s in self.suggestions.values() if s.status != "pending"][-20:]
            side = _side_payload(self.sim, events, self.paused)
            return to_jsonable({"t": self.t, "paused": self.paused, "finished": self.t >= finished_at,
                                **side, "pending": pending, "recent_suggestions": recent})

    def decide(self, sid, accept):
        with self.lock:
            sid = str(sid)
            suggestion = self.suggestions.get(sid)
            if suggestion is None:
                return False, "unknown suggestion"
            if suggestion.status in ("accepted", "rejected"):
                return False, "suggestion already decided"
            if suggestion.status == "expired":
                return False, "suggestion expired"
            self._expire()
            if suggestion.status == "expired":
                return False, "suggestion expired"
            if not accept:
                suggestion.status = "rejected"
                self.sim.pending_suggestions.pop(int(sid), None)
                self.sim.emit("suggestion_rejected", None, suggestion_id=int(sid))
                return True, ""
            ok, reason = self.sim.apply_move(suggestion.move)
            self.sim.pending_suggestions.pop(int(sid), None)
            suggestion.status = "accepted" if ok else "rejected"
            if not ok:
                suggestion.rejected_reason = reason
                return False, reason
            return True, ""


@dataclass
class _RunMeta:
    last_seen: float
    clients: int = 0


class RunManager:
    def __init__(self, time_fn=time.monotonic, max_runs=20, config=None):
        self.time_fn, self.max_runs, self.config = time_fn, max_runs, config
        self.runs = {}
        self._meta = {}
        self._lock = threading.Lock()

    def _create(self, run):
        with self._lock:
            now = self.time_fn()
            if len(self.runs) >= self.max_runs:
                idle = [(meta.last_seen, rid) for rid, meta in self._meta.items() if meta.clients == 0]
                if idle:
                    _, oldest = min(idle)
                    self.runs.pop(oldest, None)
                    self._meta.pop(oldest, None)
                else:
                    raise RuntimeError("too many runs")
            run_id = uuid.uuid4().hex
            self.runs[run_id] = run
            self._meta[run_id] = _RunMeta(now)
            return run_id

    def create_lab(self, scenario_key, seed, speed=60.0):
        return self._create(LabRun(scenario_key, seed, speed, self.config))

    def create_control(self, scenario_key="normal_weekday", seed=101, speed=5.0):
        return self._create(ControlRun(scenario_key, seed, speed, self.config))

    def get(self, run_id):
        with self._lock:
            return self.runs.get(run_id)

    def touch(self, run_id):
        with self._lock:
            if run_id in self._meta:
                self._meta[run_id].last_seen = self.time_fn()

    def attach(self, run_id):
        with self._lock:
            if run_id not in self._meta:
                return False
            self._meta[run_id].clients += 1
            self._meta[run_id].last_seen = self.time_fn()
            return True

    def detach(self, run_id):
        with self._lock:
            if run_id not in self._meta:
                return False
            self._meta[run_id].clients = max(0, self._meta[run_id].clients - 1)
            self._meta[run_id].last_seen = self.time_fn()
            return True

    def reap(self, idle_seconds=600, now=None):
        with self._lock:
            current = self.time_fn() if now is None else now
            removed = [rid for rid, meta in self._meta.items()
                       if meta.clients == 0 and current - meta.last_seen > idle_seconds]
            for rid in removed:
                self.runs.pop(rid, None)
                self._meta.pop(rid, None)
            return removed
