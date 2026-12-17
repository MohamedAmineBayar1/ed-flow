"""Reproducible patient attribute and destination generation."""

import random
from dataclasses import dataclass, field
from typing import Literal

from edflow.model.triage import ADMISSION_MIN, Level
from edflow.params import EDConfig, Mix


@dataclass(frozen=True)
class Patient:
    id: int
    arrival: float
    level: Level
    stable: bool
    needs_stretcher: bool
    simple_case: bool
    needs_lab: bool
    imaging: str | None
    outcome: Literal["home", "uhcd", "usr", "ward", "icu"]
    patience: float | None


@dataclass
class PatientRecord:
    patient: Patient
    triage_start: float | None = None
    triage_end: float | None = None
    doctor_first: float | None = None
    units: list[tuple[str, float, float | None]] = field(default_factory=list)
    admit_decision: float | None = None
    departed: float | None = None
    lwbs: bool = False


class PatientGenerator:
    def __init__(self, config: EDConfig, rng: random.Random):
        self.config = config
        self.rng = rng

    def make(self, patient_id: int, arrival: float, mix: Mix | None = None) -> Patient:
        probabilities = self.config.probabilities
        weights = (mix or self.config.mix).levels
        levels = list(weights)
        level = self.rng.choices(levels, weights=[weights[item] for item in levels], k=1)[0]

        if level is Level.L1:
            stable = False
        else:
            stable = self.rng.random() >= probabilities.p_unstable.get(level, 0.0)
        needs_stretcher = self.rng.random() < probabilities.p_stretcher.get(level, 0.0)
        simple_case = level is Level.L4 and self.rng.random() < probabilities.p_simple_l4
        needs_lab = self.rng.random() < probabilities.p_tests_box
        imaging = None
        if needs_lab and self.rng.random() < probabilities.p_imaging_given_tests:
            imaging = self.rng.choice(tuple(self.config.durations.imaging_mean))

        if level is not Level.L1 and self.rng.random() >= ADMISSION_MIN[level]:
            outcome = "home"
        else:
            destinations = probabilities.admitted_outcomes[level]
            if not stable:
                destinations = {key: value for key, value in destinations.items() if key != "uhcd"}
            outcome = self.rng.choices(list(destinations), weights=list(destinations.values()), k=1)[0]

        patience = None
        if level in self.config.patience.lwbs_levels:
            patience = self.rng.expovariate(1 / self.config.patience.patience_mean)

        return Patient(patient_id, arrival, level, stable, needs_stretcher, simple_case,
                       needs_lab, imaging, outcome, patience)  # type: ignore[arg-type]


def fast_track_eligible(level, simple_case: bool, needs_stretcher: bool) -> bool:
    """Fast-track rule shared by the baseline, agent routing, guardrails and supervisor:
    level 5, or level 4 with a simple case that needs no stretcher."""
    from edflow.model.triage import Level
    return level is Level.L5 or (level is Level.L4 and simple_case and not needs_stretcher)
