"""Priority score used by agent queues."""

from edflow.model.triage import Level, TARGET_MIN
from edflow.model.patient import fast_track_eligible  # noqa: F401  (re-exported)
from edflow.params import Scoring


def priority_score(level: Level, waited: float, route_free: bool, cfg: Scoring) -> float:
    target = TARGET_MIN[level]
    rate_term = 0.0 if target == 0 else 100.0 / target * waited
    score = cfg.base[level] + rate_term + (cfg.contention_bonus if route_free else 0)
    return score if level in (Level.L1, Level.L2) else min(score, cfg.cap_below_l2)
