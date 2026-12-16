"""Policy hook the engine calls for placement, queue priority and supervision."""

from typing import Protocol

from edflow.model.patient import Patient
from edflow.sim.state import EDState, Move, PatientDecision


class Policy(Protocol):
    name: str
    supervise_interval: float | None

    def on_arrival(self, p: Patient, s: EDState) -> PatientDecision: ...

    def priority(self, p: Patient, waited: float, s: EDState) -> float:
        """Higher is served first."""
        ...

    def supervise(self, s: EDState, trigger: str) -> list[Move]: ...
