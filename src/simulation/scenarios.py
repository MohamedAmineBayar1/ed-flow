"""Named simulation presets for the ED baseline and stress scenarios."""

from __future__ import annotations

from simulation.ed_simulation import SimulationConfig


"""Low Volume: ~100 patients per day."""
LOW_VOLUME = SimulationConfig(
    morning_arrival_rate_per_hour=4.2,   # ~50 morning
    evening_arrival_rate_per_hour=4.2,   # ~50 evening
    triage_nurse_capacity=2,
    inscription_capacity=2,
    payment_capacity=2,
    box_capacity=3,
    sauv_capacity=3,
    desk_capacity=8,
    uhd_capacity=4,
    usr_capacity=3,
)

"""Baseline Real: ~250 patients per day (Matin peak)."""
BASELINE_REAL = SimulationConfig(
    morning_arrival_rate_per_hour=12.0,  # ~144 morning
    evening_arrival_rate_per_hour=8.0,   # ~96 evening
    triage_nurse_capacity=3,
    inscription_capacity=3,
    payment_capacity=3,
    box_capacity=5,
    sauv_capacity=5,
    desk_capacity=12,
    uhd_capacity=8,
    usr_capacity=5,
)

"""Normal load: ~250 patients per day (used for standard comparisons)."""
NORMAL_LOAD = SimulationConfig(
    morning_arrival_rate_per_hour=12.0,
    evening_arrival_rate_per_hour=8.0,
    triage_nurse_capacity=3,
    inscription_capacity=3,
    payment_capacity=3,
    box_capacity=5,
    sauv_capacity=5,
    desk_capacity=12,
    uhd_capacity=8,
    usr_capacity=5,
)

"""Stable surge: ~400 patients per day. Capacities kept tight to cause higher LOS."""
STABLE_SURGE = SimulationConfig(
    morning_arrival_rate_per_hour=20.0,
    evening_arrival_rate_per_hour=13.0,
    triage_nurse_capacity=3,
    inscription_capacity=3,
    payment_capacity=3,
    box_capacity=5,
    sauv_capacity=5,
    desk_capacity=12,
    uhd_capacity=8,
    usr_capacity=5,
)

"""Busy stable: ~400 patients per day but slightly tighter capacities."""
BUSY_STABLE = SimulationConfig(
    morning_arrival_rate_per_hour=20.0,
    evening_arrival_rate_per_hour=13.0,
    triage_nurse_capacity=3,
    inscription_capacity=3,
    payment_capacity=3,
    box_capacity=6,
    sauv_capacity=6,
    desk_capacity=14,
    uhd_capacity=8,
    usr_capacity=5,
)

"""Busy stable v2: ~400 patients with even higher desk capacity."""
BUSY_STABLE_V2 = SimulationConfig(
    morning_arrival_rate_per_hour=20.0,
    evening_arrival_rate_per_hour=13.0,
    triage_nurse_capacity=4,
    inscription_capacity=4,
    payment_capacity=4,
    box_capacity=8,
    sauv_capacity=8,
    desk_capacity=22,
    uhd_capacity=10,
    usr_capacity=6,
)

"""Bed constrained: ~400 patients but severe bottlenecks in BOX/SAUV."""
BED_CONSTRAINED = SimulationConfig(
    morning_arrival_rate_per_hour=20.0,
    evening_arrival_rate_per_hour=13.0,
    triage_nurse_capacity=4,
    inscription_capacity=4,
    payment_capacity=4,
    box_capacity=4,
    sauv_capacity=4,
    desk_capacity=10,
    uhd_capacity=6,
    usr_capacity=4,
)

"""Overloaded: ~500 patients per day with completely insufficient capacity."""
OVERLOADED = SimulationConfig(
    morning_arrival_rate_per_hour=25.0,  # ~300 morning
    evening_arrival_rate_per_hour=17.0,  # ~204 evening
    triage_nurse_capacity=3,
    inscription_capacity=3,
    payment_capacity=3,
    box_capacity=5,
    sauv_capacity=5,
    desk_capacity=12,
    uhd_capacity=8,
    usr_capacity=5,
)