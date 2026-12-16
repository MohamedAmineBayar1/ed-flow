"""Stress scenarios: named, versioned changes to the default ED configuration (§6.1).

Task 7 adds the fifteen instances; the engine reads every field below.
"""

from dataclasses import dataclass, field

from edflow.model.triage import Level
from edflow.params import Mix


@dataclass(frozen=True)
class Scenario:
    key: str
    title: str
    description: str
    version: int = 1
    arrival_multiplier: float = 1.0
    hourly_multiplier: dict[int, float] = field(default_factory=dict)  # hour of day -> factor
    bursts: tuple[tuple[float, int, Level], ...] = ()  # (start minute, count, level), spread over 60 min
    mix: Mix | None = None
    capacity_overrides: dict[str, int] = field(default_factory=dict)  # Capacities field -> value
    staff_overrides: dict[str, int] = field(default_factory=dict)  # Staff field -> value
    imaging_multiplier: float = 1.0
    imaging_window: tuple[float, float] | None = None  # (start, end) minutes; None = whole run
    ward_release_multiplier: float = 1.0  # consumed by the boarding phase (Task 6)
