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
    override_window: tuple[float, float] | None = None  # [A] Temporary staffing window in simulation minutes.


_DEFAULT_MIX = Mix()


def _mix(**overrides: float) -> Mix:
    levels = dict(_DEFAULT_MIX.levels)
    levels.update({Level[key]: value for key, value in overrides.items()})
    return Mix(levels)


# [A] Baseline case; no stressor is applied.
SCENARIOS: dict[str, Scenario] = {
    "normal_weekday": Scenario("normal_weekday", "Normal weekday", "Default arrivals and staffing provide the reference load."),
    "weekend": Scenario("weekend", "Weekend", "Fewer arrivals and one fewer doctor per shift test reduced weekend staffing.", arrival_multiplier=0.85, staff_overrides={"doctors_day": 3, "doctors_night": 2}),  # [A] Weekend arrivals fall 15% and each shift loses one doctor.
    "morning_peak": Scenario("morning_peak", "Morning peak", "Higher morning arrivals test whether daytime capacity handles a concentrated surge.", hourly_multiplier={hour: 1.4 for hour in range(7, 12)}),  # [A] Arrival rate rises 40% from 07:00 through 11:59.
    "night_shift": Scenario("night_shift", "Night shift", "One triage nurse and two doctors test overnight staffing pressure.", capacity_overrides={"triage_night": 1}, staff_overrides={"doctors_night": 2}),  # [A] Night configuration uses one triage post and two doctors.
    "low_volume": Scenario("low_volume", "Low volume", "Reduced arrivals test operations during a quiet period.", arrival_multiplier=0.4),  # [A] 100 patients per day is 40% of the 250-patient default.
    "flu_surge": Scenario("flu_surge", "Flu surge", "More arrivals and more level-3 cases test medical and diagnostic capacity.", arrival_multiplier=1.4, mix=_mix(L3A=0.16, L3B=0.29, L4=0.40)),  # [A] Shift ten percentage points from L4 to level 3, split 4:6.
    "heat_wave": Scenario("heat_wave", "Heat wave", "More arrivals and more level-3A cases test higher-acuity capacity.", arrival_multiplier=1.2, mix=_mix(L3A=0.20, L4=0.42)),  # [A] Arrival rate rises 20%, with eight points moved from L4 to 3A.
    "mci_small": Scenario("mci_small", "Small mass casualty", "Ten additional high-acuity arrivals test rapid triage during an incident.", bursts=((2040, 3, Level.L1), (2040, 7, Level.L2))),  # [A] Add three L1 and seven L2 arrivals at day 1 10:00.
    "mci_large": Scenario("mci_large", "Large mass casualty", "Twenty additional high-acuity arrivals test emergency capacity during an incident.", bursts=((2040, 6, Level.L1), (2040, 14, Level.L2))),  # [A] Add six L1 and fourteen L2 arrivals at day 1 10:00.
    "staff_sickness": Scenario("staff_sickness", "Staff sickness", "Fewer doctors test service capacity when staff are unavailable.", staff_overrides={"doctors_day": 3, "doctors_night": 2}),  # [A] Floor 75% of default doctor counts (4 day, 3 night), with a minimum of one.
    "triage_absent": Scenario("triage_absent", "Triage absence", "No night triage post on day 1 tests a temporary zero-capacity service.", capacity_overrides={"triage_day": 1, "triage_night": 0}, override_window=(1440, 2880)),  # [A] Day 1 has one day post and no night post; other days use defaults.
    "imaging_downtime": Scenario("imaging_downtime", "Imaging downtime", "Triple imaging duration during four hours tests diagnostic congestion.", imaging_multiplier=3.0, imaging_window=(1920, 2160)),  # [A] Imaging time triples from day 1 08:00 to 12:00.
    "bed_block": Scenario("bed_block", "Bed block", "Slower ward releases test how boarding constrains ED beds.", ward_release_multiplier=0.4),  # [A] Ward release rate falls to 40% of its baseline.
    "boarding_crisis": Scenario("boarding_crisis", "Boarding crisis", "Slower ward releases and more arrivals combine to test sustained congestion.", arrival_multiplier=1.3, ward_release_multiplier=0.4),  # [A] Arrivals rise 30% while ward releases fall to 40%.
    "flu_plus_bed_block": Scenario("flu_plus_bed_block", "Flu surge with bed block", "A flu-like case mix and slower ward releases test combined demand and boarding pressure.", arrival_multiplier=1.4, mix=_mix(L3A=0.16, L3B=0.29, L4=0.40), ward_release_multiplier=0.4),  # [A] Combines flu-surge assumptions with 40% ward release rate.
}
