"""Read-only views the engine hands to policies, and the decisions they return."""

from dataclasses import dataclass, field
from typing import Literal

from edflow.model.triage import Level

UNITS = ("REG", "TRIAGE", "SAUV", "BOX", "FAST_TRACK", "OBS", "UHCD", "USR", "WARD_OVERFLOW")


@dataclass(frozen=True)
class WaitingInfo:
    id: int
    level: Level
    stage: Literal["triage", "doctor", "fast_track", "bed"]
    waited: float  # minutes since arrival
    stable: bool
    simple_case: bool
    over_target: bool  # not yet seen by a doctor and past the FRENCH target
    unit: str | None = None
    needs_stretcher: bool = False


@dataclass(frozen=True)
class EDState:
    now: float
    hour: int
    occupancy: dict[str, tuple[int, int]]  # unit -> (used, capacity)
    waiting: tuple[WaitingInfo, ...]
    boarders: tuple[int, ...]
    triage_delay_recent: float
    arrivals_last_hour: int
    door_to_doctor_recent: dict[str, float | None]  # level value -> minutes
    flex_free: dict[str, int]
    lent: tuple[str, ...]
    team_triage_on: bool
    extra_triage_posts: int
    hallway: tuple[int, ...] = ()
    stable_boarders: tuple[int, ...] = ()
    doctor_occupancy: tuple[int, int] = (0, 0)


@dataclass(frozen=True)
class PatientDecision:
    placement: Literal["SAUV", "BOX", "FAST_TRACK"]
    score: float
    reason: str


@dataclass(frozen=True)
class Move:
    kind: Literal["open_triage_post", "close_triage_post", "to_fast_track", "team_triage_on",
                  "team_triage_off", "move_boarders", "lend_bed", "return_bed"]
    patient_ids: tuple[int, ...] = ()
    params: dict = field(default_factory=dict)
    reason: str = ""
    triggers: tuple[str, ...] = ()
