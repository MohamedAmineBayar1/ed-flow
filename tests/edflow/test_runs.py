import json
import threading
import time
from dataclasses import dataclass
from math import inf, nan

import pytest

from edflow.api.runs import ControlRun, LabRun, RunManager, to_jsonable
from edflow.model.triage import Level
from edflow.scenarios import SCENARIOS
from edflow.sim.events import Event
from edflow.sim.state import Move


def test_to_jsonable_handles_common_python_values():
    @dataclass
    class Item:
        level: Level
        values: tuple
        bad: float

    value = to_jsonable(Item(Level.L1, (1, (2,)), nan))
    assert value == {"level": "1", "values": [1, [2]], "bad": None}
    json.dumps(value, allow_nan=False)


def test_lab_lockstep_same_arrivals_and_json_tick():
    run = LabRun("normal_weekday", 1, speed=60)
    payload = run.tick(600)
    fixed = [(r.patient.id, r.patient.arrival) for r in run.fixed.records.values()]
    agents = [(r.patient.id, r.patient.arrival) for r in run.agents.records.values()]
    assert fixed == agents
    assert payload["t"] == 600
    json.dumps(payload, allow_nan=False)


@pytest.mark.slow
def test_pause_stops_time_and_lab_finished_flag():
    run = LabRun("normal_weekday", 1)
    run.pause()
    assert run.tick(60)["t"] == 0
    run.resume()
    payload = run.tick(5760)  # 1440 warm-up + 3 measured days
    assert payload["finished"] is True
    assert run.tick(60)["t"] == 5760


def test_lab_set_speed_bounds():
    run = LabRun("normal_weekday", 1)
    run.set_speed(1440)
    assert run.speed == 1440
    for value in (0, -1, 1440.1):
        with pytest.raises(ValueError):
            run.set_speed(value)


def test_control_decision_status_and_expiry(monkeypatch):
    monkeypatch.setenv("EDFLOW_USE_LLM", "0")
    run = ControlRun(seed=1)
    run.sim._supervise("timer")
    # Force a suggestion through the engine's public simulation event/move state
    # so this test is independent of supervisor trigger timing.
    move = Move("open_triage_post", reason="test")
    sid = 991
    run.sim.pending_suggestions[sid] = move
    run.sim.log.emit(Event(run.sim.now, "suggestion", None, {"suggestion_id": sid, "kind": move.kind,
        "patient_ids": [], "params": {}, "reason": move.reason, "triggers": [], "expires_at": 10}))
    # On the next tick the event cursor should materialize it as a suggestion.
    payload = run.tick(1)
    suggestion = next(s for s in payload["pending"] if s["sid"] == str(sid))
    assert run.decide(str(sid), False) == (True, "")
    assert run.decide(str(sid), False) == (False, "suggestion already decided")
    assert suggestion["status"] == "pending"
    json.dumps(payload, allow_nan=False)



def test_accept_applies_once(monkeypatch):
    monkeypatch.setenv("EDFLOW_USE_LLM", "0")
    run = ControlRun(seed=1)
    move = Move("open_triage_post", reason="test")
    sid = 990
    run.sim.pending_suggestions[sid] = move
    run.sim.log.emit(Event(run.sim.now, "suggestion", None, {"suggestion_id": sid, "kind": move.kind,
        "patient_ids": [], "params": {}, "reason": move.reason, "triggers": [], "expires_at": 10}))
    run.tick(1)
    assert run.decide(str(sid), True) == (True, "")
    assert run.suggestions[str(sid)].status == "accepted"
    assert str(sid) not in [s["sid"] for s in run.tick(1)["pending"]]
    assert run.decide(str(sid), True) == (False, "suggestion already decided")


def test_control_suggestion_expires_in_sim_time(monkeypatch):
    monkeypatch.setenv("EDFLOW_USE_LLM", "0")
    run = ControlRun(seed=1)
    move = Move("open_triage_post", reason="test")
    sid = 992
    run.sim.pending_suggestions[sid] = move
    run.sim.log.emit(Event(run.sim.now, "suggestion", None, {"suggestion_id": sid, "kind": move.kind,
        "patient_ids": [], "params": {}, "reason": move.reason, "triggers": [], "expires_at": 10}))
    run.tick(11)
    assert run.suggestions[str(sid)].status == "expired"
    assert run.decide(str(sid), True) == (False, "suggestion expired")


def test_control_stale_patient_rejection(monkeypatch):
    monkeypatch.setenv("EDFLOW_USE_LLM", "0")
    run = ControlRun(seed=1)
    move = Move("to_fast_track", patient_ids=(999999,), reason="test")
    sid = 993
    run.sim.pending_suggestions[sid] = move
    run.sim.log.emit(Event(run.sim.now, "suggestion", None, {"suggestion_id": sid, "kind": move.kind,
        "patient_ids": list(move.patient_ids), "params": {}, "reason": move.reason, "triggers": [], "expires_at": 10}))
    run.tick(1)
    assert run.decide(str(sid), True) == (False, "patient no longer eligible")


def test_pause_does_not_expire_suggestion(monkeypatch):
    monkeypatch.setenv("EDFLOW_USE_LLM", "0")
    run = ControlRun(seed=1)
    move = Move("open_triage_post", reason="test")
    sid = 994
    run.sim.pending_suggestions[sid] = move
    run.sim.log.emit(Event(run.sim.now, "suggestion", None, {"suggestion_id": sid, "kind": move.kind,
        "patient_ids": [], "params": {}, "reason": move.reason, "triggers": [], "expires_at": 10}))
    run.tick(1)
    run.pause()
    time.sleep(2)
    assert run.tick(60)["t"] == 1
    assert run.suggestions[str(sid)].status == "pending"


def test_run_manager_reap_and_capacity():
    now = [0.0]
    manager = RunManager(time_fn=lambda: now[0], max_runs=1)
    run_id = manager.create_lab("normal_weekday", 1)
    assert manager.get(run_id) is not None
    now[0] = 5
    assert manager.reap(idle_seconds=4) == [run_id]
    run_id = manager.create_lab("normal_weekday", 1)
    manager.attach(run_id)
    with pytest.raises(RuntimeError, match="too many runs"):
        manager.create_lab("normal_weekday", 2)
    manager.detach(run_id)
    assert manager.get(run_id) is not None
    assert manager.create_control() != run_id


def test_unknown_scenario():
    with pytest.raises(KeyError):
        RunManager().create_lab("missing", 1)


def test_concurrent_tick_and_decide_do_not_raise(monkeypatch):
    monkeypatch.setenv("EDFLOW_USE_LLM", "0")
    run = ControlRun(seed=1)
    errors = []
    def tick():
        try:
            run.tick(2)
        except Exception as exc:
            errors.append(exc)
    def decide():
        try:
            run.decide("missing", True)
        except Exception as exc:
            errors.append(exc)
    threads = [threading.Thread(target=fn) for fn in (tick, decide)]
    for thread in threads: thread.start()
    for thread in threads: thread.join()
    assert not errors


def test_control_run_does_not_stack_duplicate_suggestions():
    from edflow.api.runs import ControlRun
    run = ControlRun("boarding_crisis", seed=1, speed=60, use_llm=False)
    seen = []
    for _ in range(12):
        tick = run.tick(30)
        keys = [(s["move"]["kind"], tuple(s["move"]["patient_ids"]), json.dumps(s["move"]["params"], sort_keys=True))
                for s in tick["pending"]]
        assert len(keys) == len(set(keys))
        seen.extend(tick["pending"])
    assert seen, "expected at least one suggestion in 6 sim-hours of boarding_crisis"
    assert all("because Opened" not in s["explanation"] for s in seen)


def _inject_suggestion(run, sid, move):
    run.sim.pending_suggestions[sid] = move
    run.sim.log.emit(Event(run.sim.now, "suggestion", None, {"suggestion_id": sid, "kind": move.kind,
        "patient_ids": list(move.patient_ids), "params": {}, "reason": move.reason, "triggers": [],
        "expires_at": 10}))


def test_each_suggestion_event_is_delivered_once(monkeypatch):
    monkeypatch.setenv("EDFLOW_USE_LLM", "0")
    run = ControlRun(seed=1)
    _inject_suggestion(run, 995, Move("open_triage_post", reason="test"))
    _inject_suggestion(run, 996, Move("close_triage_post", reason="test"))
    delivered = run.tick(1)["events"]
    assert run.decide("996", False) == (True, "")
    for _ in range(4):
        delivered += run.tick(5)["events"]
    assert run.suggestions["995"].status == "expired"
    expired = [e for e in delivered if e["kind"] == "suggestion_expired" and e["data"]["suggestion_id"] == 995]
    rejected = [e for e in delivered if e["kind"] == "suggestion_rejected" and e["data"]["suggestion_id"] == 996]
    assert len(expired) == 1 and len(rejected) == 1


def test_rejected_on_apply_keeps_the_guardrail_reason(monkeypatch):
    monkeypatch.setenv("EDFLOW_USE_LLM", "0")
    run = ControlRun(seed=1)
    _inject_suggestion(run, 997, Move("to_fast_track", patient_ids=(999999,), reason="Queue is long."))
    run.tick(1)
    assert run.decide("997", True) == (False, "patient no longer eligible")
    card = next(s for s in run.tick(1)["recent_suggestions"] if s["sid"] == "997")
    assert card["status"] == "rejected"
    assert card["rejected_reason"] == "patient no longer eligible"
    assert card["explanation"] == "Queue is long."


def test_due_minutes_shares_wall_time_between_clients(monkeypatch):
    import edflow.api.runs as runs_module
    clock = [100.0]
    monkeypatch.setattr(runs_module.time, "monotonic", lambda: clock[0])
    run = ControlRun(seed=1, speed=60, use_llm=False)
    clock[0] += 1.0
    first = run.due_minutes()   # client A
    second = run.due_minutes()  # client B, same instant: nothing more is owed
    assert first == 60.0 and second == 0.0
    clock[0] += 10.0
    assert run.due_minutes() == 60.0 * run.MAX_STEP_SECONDS  # capped
    run.pause()
    clock[0] += 1.0
    assert run.due_minutes() == 0.0
    clock[0] += 50.0
    run.resume()
    clock[0] += 0.5
    assert run.due_minutes() == 30.0  # time spent paused is not owed
