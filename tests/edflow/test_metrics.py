import json

from edflow.model.patient import Patient, PatientRecord
from edflow.model.triage import Level
from edflow.sim.events import Event, EventLog
from edflow.sim.metrics import compute_metrics


def record(patient_id, arrival, level, *, triage=None, doctor=None, admit=None, departed=None, lwbs=False, outcome="home"):
    patient = Patient(patient_id, arrival, level, True, False, False, False, None, outcome, None)
    return PatientRecord(patient, triage, triage, doctor, [], admit, departed, lwbs)


def test_door_to_doctor_excludes_lwbs():
    metrics = compute_metrics([
        record(1, 0, Level.L2, doctor=10, departed=50),
        record(2, 0, Level.L2, doctor=30, departed=50),
        record(3, 0, Level.L2, lwbs=True),
    ], {}, 0)
    assert metrics["door_to_doctor_mean"] == 20


def test_lwbs_counts_as_missed_target():
    metrics = compute_metrics([
        record(1, 0, Level.L4, doctor=100, departed=150),
        record(2, 0, Level.L4, lwbs=True),
    ], {}, 0)
    assert metrics["within_target_by_level"]["4"] == 0.5


def test_los_split():
    metrics = compute_metrics([
        record(1, 0, Level.L3A, departed=100, outcome="ward"),
        record(2, 0, Level.L3A, departed=200, outcome="icu"),
        record(3, 0, Level.L3A, departed=50),
        record(4, 0, Level.L3A, departed=150),
    ], {}, 0)
    assert metrics["los_admitted_mean"] == 150
    assert metrics["los_discharged_mean"] == 100


def test_boarding():
    metrics = compute_metrics([
        record(1, 10, Level.L2, admit=80, departed=140, outcome="ward"),
        record(2, 0, Level.L3A, admit=100, departed=110),
    ], {}, 0)
    assert metrics["boarding_mean"] == 60


def test_warmup_excluded():
    metrics = compute_metrics([
        record(1, 9, Level.L2, doctor=10, departed=30),
        record(2, 10, Level.L2, doctor=20, departed=30),
    ], {}, 10)
    assert metrics["n_patients"] == 1
    assert metrics["door_to_doctor_mean"] == 10


def test_empty_level_is_none():
    metrics = compute_metrics([record(1, 0, Level.L4, doctor=10, departed=20)], {"SAUV": 0.5}, 0)
    assert metrics["door_to_doctor_by_level"]["1"] is None
    assert "NaN" not in json.dumps(metrics)


def test_event_log_since_and_all():
    log = EventLog()
    first = Event(0, "arrival", 1, {})
    second = Event(1, "registered", 1, {"desk": "A"})
    log.emit(first)
    log.emit(second)
    assert log.all == [first, second]
    assert log.since(1) == [second]


def test_restricted_means_count_patients_still_waiting():
    records = [
        record(1, 0, Level.L2, triage=5, doctor=10, departed=60),           # seen, gone
        record(2, 0, Level.L2, triage=5),                                   # triaged, never seen
        record(3, 0, Level.L4, triage=20, doctor=50, admit=60, outcome="ward"),  # boarding at end
        record(4, 0, Level.L5, triage=5, lwbs=True),                        # left without being seen
        record(5, 200, Level.L4),                                           # outside the cohort
    ]
    live = compute_metrics(records, {}, 0, horizon=100)
    assert live["door_to_doctor_mean"] == 10  # only patients with a known outcome
    m = compute_metrics(records, {}, 0, horizon=100, observed_until=100)
    assert m["n_patients"] == 4 and m["n_censored"] == 2 and m["n_unseen"] == 1
    assert m["door_to_doctor_mean"] == (10 + 100 + 50) / 3  # unseen patient counts 100 min so far
    assert m["door_to_triage_mean"] == (5 + 5 + 20 + 5) / 4
    assert m["within_target_critical"] == 0.5  # the unseen L2 is a miss
    assert m["lwbs_rate"] == 0.25
    assert m["boarding_mean"] is None  # the boarder has not left yet: censored, not invented


def test_skipped_steps_are_not_counted_as_waits():
    records = [
        record(1, 0, Level.L1, doctor=0, departed=50),       # L1 straight to SAUV: no triage
        record(2, 0, Level.L4, triage=10, doctor=30, departed=60),
        record(3, 0, Level.L2, doctor=0),                    # still in the ED, seen, never triaged
    ]
    m = compute_metrics(records, {}, 0, horizon=100, observed_until=1000)
    assert m["door_to_triage_mean"] == 10
    assert m["door_to_doctor_mean"] == (0 + 30 + 0) / 3
