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
