"""Hourly arrival profile derived from the configured daily block shares."""

from edflow.params import EDConfig


def arrival_rate_per_hour(hour: int, config: EDConfig, multiplier: float = 1.0) -> float:
    """Return the expected arrivals during an hour of the day."""
    hour %= 24
    for start, end, share in config.arrivals.blocks:
        in_block = start <= hour < end if start < end else hour >= start or hour < end
        if in_block:
            hours = (end - start) % 24
            return config.arrivals.per_day * share / hours * multiplier
    return 0.0
