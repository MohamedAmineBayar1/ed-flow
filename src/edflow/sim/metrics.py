"""Aggregate patient records into JSON-safe run metrics."""

from statistics import fmean

from edflow.model.patient import PatientRecord
from edflow.model.triage import Level, TARGET_MIN

_LEVELS = tuple(Level)


def _mean(values: list[float]) -> float | None:
    return fmean(values) if values else None


def compute_metrics(records: list[PatientRecord], occupancy: dict[str, float], warmup: float) -> dict:
    completed = [r for r in records if r.patient.arrival >= warmup and (r.departed is not None or r.lwbs)]
    seen = [r for r in completed if r.doctor_first is not None]
    door_doctor = [r.doctor_first - r.patient.arrival for r in seen]
    door_triage = [r.triage_start - r.patient.arrival for r in completed if r.triage_start is not None]

    by_level: dict[str, float | None] = {}
    within_by_level: dict[str, float | None] = {}
    for level in _LEVELS:
        key = level.value
        cohort = [r for r in completed if r.patient.level is level]
        waits = [r.doctor_first - r.patient.arrival for r in cohort if r.doctor_first is not None]
        by_level[key] = _mean(waits)
        if not cohort:
            within_by_level[key] = None
        else:
            target = TARGET_MIN[level]
            hits = sum(
                r.doctor_first is not None
                and ((r.doctor_first == r.patient.arrival) if target == 0 else (r.doctor_first - r.patient.arrival <= target))
                for r in cohort
            )
            within_by_level[key] = hits / len(cohort)

    critical = [r for r in completed if r.patient.level in (Level.L1, Level.L2)]
    critical_hits = sum(
        r.doctor_first is not None
        and ((r.doctor_first == r.patient.arrival) if TARGET_MIN[r.patient.level] == 0
             else (r.doctor_first - r.patient.arrival <= TARGET_MIN[r.patient.level]))
        for r in critical
    )
    admitted_los = [r.departed - r.patient.arrival for r in completed if not r.lwbs and r.departed is not None and r.patient.outcome != "home"]
    discharged_los = [r.departed - r.patient.arrival for r in completed if not r.lwbs and r.departed is not None and r.patient.outcome == "home"]
    boarding = [r.departed - r.admit_decision for r in completed
                if not r.lwbs and r.departed is not None and r.admit_decision is not None and r.patient.outcome != "home"]

    return {
        "door_to_triage_mean": _mean(door_triage),
        "door_to_doctor_mean": _mean(door_doctor),
        "door_to_doctor_by_level": by_level,
        "within_target_by_level": within_by_level,
        "within_target_critical": critical_hits / len(critical) if critical else None,
        "los_admitted_mean": _mean(admitted_los),
        "los_discharged_mean": _mean(discharged_los),
        "boarding_mean": _mean(boarding),
        "lwbs_rate": sum(r.lwbs for r in completed) / len(completed) if completed else None,
        "occupancy": occupancy,
        "n_patients": len(completed),
    }
