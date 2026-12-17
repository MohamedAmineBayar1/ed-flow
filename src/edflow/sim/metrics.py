"""Aggregate patient records into JSON-safe run metrics.

Censoring. A benchmark run measures the cohort of patients who arrive in [warmup, horizon), then
drains (no new arrivals) for a while. In gridlocked scenarios some cohort patients are still in the
ED when observation ends at `observed_until`. Dropping them would hide the worst waits, and how many
are dropped depends on the policy. So, when `observed_until` is given:

- door-to-triage and door-to-doctor are restricted means: a patient not yet triaged / seen counts
  with the wait so far (`observed_until - arrival`), which makes the mean a lower bound;
- a patient never seen counts as a miss for the within-target shares;
- LWBS rate is over the whole cohort;
- length of stay and boarding cover departed patients only (`n_censored` says how many are missing).

Without `observed_until` (live runs) only patients with an observed time count.
"""

from statistics import fmean

from edflow.model.patient import PatientRecord
from edflow.model.triage import Level, TARGET_MIN

_LEVELS = tuple(Level)


def _mean(values: list[float]) -> float | None:
    return fmean(values) if values else None


def _wait(r: PatientRecord, at: float | None, observed_until: float | None,
          later: float | None = None) -> float | None:
    """Wait from arrival to `at`. If `at` never happened, the wait so far (restricted mean) only
    when the patient is still in the ED and has not reached a later step (`later`); otherwise the
    step was skipped (e.g. L1 straight to SAUV skips triage) or abandoned (LWBS) and is not a wait."""
    if at is not None:
        return at - r.patient.arrival
    if observed_until is not None and not r.lwbs and r.departed is None and later is None:
        return observed_until - r.patient.arrival
    return None


def _within_target(r: PatientRecord) -> bool:
    if r.doctor_first is None:
        return False
    target = TARGET_MIN[r.patient.level]
    waited = r.doctor_first - r.patient.arrival
    return waited == 0 if target == 0 else waited <= target


def compute_metrics(
    records: list[PatientRecord],
    occupancy: dict[str, float],
    warmup: float,
    horizon: float | None = None,
    observed_until: float | None = None,
) -> dict:
    cohort = [r for r in records if r.patient.arrival >= warmup and (horizon is None or r.patient.arrival < horizon)]
    completed = [r for r in cohort if r.departed is not None or r.lwbs]
    # Patients judged on time-to-doctor targets: everyone in a restricted (benchmark) run, otherwise
    # those whose outcome is known.
    judged = cohort if observed_until is not None else completed

    def waits(rows, attr, later_attr=None):
        values = (_wait(r, getattr(r, attr), observed_until, getattr(r, later_attr) if later_attr else None)
                  for r in rows)
        return [v for v in values if v is not None]

    door_triage = waits(judged, "triage_start", "doctor_first")
    door_doctor = waits([r for r in judged if not r.lwbs], "doctor_first")

    by_level: dict[str, float | None] = {}
    within_by_level: dict[str, float | None] = {}
    for level in _LEVELS:
        rows = [r for r in judged if r.patient.level is level]
        by_level[level.value] = _mean(waits([r for r in rows if not r.lwbs], "doctor_first"))
        within_by_level[level.value] = (sum(_within_target(r) for r in rows) / len(rows)) if rows else None

    critical = [r for r in judged if r.patient.level in (Level.L1, Level.L2)]
    departed = [r for r in completed if not r.lwbs and r.departed is not None]
    admitted_los = [r.departed - r.patient.arrival for r in departed if r.patient.outcome != "home"]
    discharged_los = [r.departed - r.patient.arrival for r in departed if r.patient.outcome == "home"]
    boarding = [r.departed - r.admit_decision for r in departed
                if r.admit_decision is not None and r.patient.outcome != "home"]

    return {
        "door_to_triage_mean": _mean(door_triage),
        "door_to_doctor_mean": _mean(door_doctor),
        "door_to_doctor_by_level": by_level,
        "within_target_by_level": within_by_level,
        "within_target_critical": sum(_within_target(r) for r in critical) / len(critical) if critical else None,
        "los_admitted_mean": _mean(admitted_los),
        "los_discharged_mean": _mean(discharged_los),
        "boarding_mean": _mean(boarding),
        "lwbs_rate": sum(r.lwbs for r in judged) / len(judged) if judged else None,
        "occupancy": occupancy,
        "n_censored": len(cohort) - len(completed),  # still in the ED when observation ended
        "n_unseen": sum(1 for r in cohort if not r.lwbs and r.doctor_first is None),  # never saw a doctor
        "n_patients": len(cohort),
    }
