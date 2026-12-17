"""Central configuration and documented parameter assumptions for ED Flow."""

from dataclasses import dataclass, field

from edflow.model.triage import Level


@dataclass(frozen=True)
class Mix:
    # [A] Adapted from CH Vienne 2016; level-3 split is an assumption (§4.1).
    levels: dict[Level, float] = field(default_factory=lambda: {
        Level.L1: 0.005,
        Level.L2: 0.045,
        Level.L3A: 0.12,
        Level.L3B: 0.23,
        Level.L4: 0.50,
        Level.L5: 0.10,
    })


@dataclass(frozen=True)
class Capacities:
    # [A] Starting capacities; design spec §4.2.
    registration: int = 2
    triage_day: int = 2  # [A] two day posts (§4.2a).
    triage_night: int = 1  # [A] Starting value within the 1–2 night-post range (§4.2).
    sauv: int = 4
    box: int = 8
    fast_track: int = 2
    obs: int = 18
    uhcd: int = 20
    usr: int = 6  # [S] Charles Nicolle and Monastir (§4.2).
    ward_overflow: int = 4  # [A] Small overflow capacity (§4.2b).


@dataclass(frozen=True)
class Staff:
    # [A] Starting staffing levels; design spec §4.2a.
    doctors_day: int = 4
    doctors_night: int = 3
    fast_track_staff: int = 1
    flex_doctor: int = 1
    flex_nurse: int = 1


@dataclass(frozen=True)
class Durations:
    # [A] Triangular estimates; design spec §4.2.
    registration: tuple[float, float, float] = (2, 3, 5)
    triage: tuple[float, float, float] = (3, 5.5, 10)  # [S] ~5–6 min IOA (§4.2).
    sauv: tuple[float, float, float] = (30, 90, 120)  # [A] Duration (§4.2).
    fast_track: tuple[float, float, float] = (5, 13, 25)  # [S] Guide p.40–41; Charles Nicolle (§4.2).
    consult_mean: float = 20  # [A] Lognormal mean, sigma 0.5 (§4.2).
    consult_sigma: float = 0.5  # [A] Lognormal sigma (§4.2).
    lab_mean: float = 59  # [S] Sousse (§4.2).
    imaging_mean: dict[str, float] = field(default_factory=lambda: {
        "xray": 20,
        "ultrasound": 86,
        "ct": 118,
    })  # [S] Sousse (§4.2).
    uhcd_median: float = 720  # [S] UHCD guide 2024, DREES 2023 (§4.2).
    uhcd_sigma: float = 0.5  # [A] Lognormal spread for UHCD stay (§4.2).
    uhcd_cap: float = 1440  # [S] UHCD stays under 24 h (UHCD guide 2024, §4.2).
    usr_mean: float = 960  # [S] Charles Nicolle, Monastir (§4.2).
    usr_sigma: float = 0.5  # [A] Lognormal spread for USR stay (§4.2).
    usr_cap: float = 1440  # [S] 24 h cap per §4.2 (Charles Nicolle, Monastir).
    obs_total_typical: float = 200  # [S] Sousse 201 min (§4.2).


@dataclass(frozen=True)
class Arrivals:
    per_day: int = 250  # [S] Approximate Grand Tunis daily volume (§4.2).
    blocks: tuple[tuple[int, int, float], ...] = (
        (7, 13, 0.345),
        (13, 19, 0.253),
        (19, 7, 0.402),
    )  # [S] Approximate Grand Tunis arrival split (§4.2).


@dataclass(frozen=True)
class Probabilities:
    # [A] Patient attribute and routing rates; design spec §4.2–§4.2c.
    p_unstable: dict[Level, float] = field(default_factory=lambda: {
        Level.L2: 0.3,
        Level.L3A: 0.1,
    })
    p_stretcher: dict[Level, float] = field(default_factory=lambda: {
        Level.L3A: 0.6,
        Level.L3B: 0.4,
        Level.L4: 0.15,
    })
    p_simple_l4: float = 0.6
    p_tests_box: float = 0.375
    p_imaging_given_tests: float = 0.6
    uhcd_share: float = 0.09  # [S] Approximate share, design spec §4.2.
    p_sauv_l2: float = 0.7  # [S] Approximate share, design spec §4.2.
    # [A] Admitted destination weights calibrated to the default UHCD share.
    admitted_outcomes: dict[Level, dict[str, float]] = field(default_factory=lambda: {
        Level.L1: {"icu": 0.5, "usr": 0.5},
        Level.L2: {"usr": 0.28, "ward": 0.28, "uhcd": 0.44},
        Level.L3A: {"uhcd": 0.44, "ward": 0.56},
        Level.L3B: {"uhcd": 0.44, "ward": 0.56},
        Level.L4: {"uhcd": 0.44, "ward": 0.56},
        Level.L5: {"home": 1.0},
    })


@dataclass(frozen=True)
class Patience:
    lwbs_levels: tuple[Level, ...] = (Level.L4, Level.L5)  # [A] Only L4–L5 may leave (§4.3).
    patience_mean: float = 180  # [A] Patience distribution mean (§4.3).


@dataclass(frozen=True)
class Supervisor:
    interval: int = 5  # [A] Supervisor interval (§5.2).
    fast_track_waiting_threshold: int = 6  # [A] Starting threshold (§5.3).
    triage_delay_trigger: int = 20  # [S] SFMU IOA referential p.19 (§5.3).
    triage_rate_trigger: int = 8  # [S] SFMU IOA referential p.19 (§5.3).
    boarders_trigger: int = 3  # [S] Full-capacity protocols, weaker evidence (§5.3).
    suggestion_expiry: int = 10  # [A] Suggestion expiry (§7).
    triage_calm_delay: int = 10  # [A] Delay below which an extra triage post may close.
    team_triage_off_hold: int = 30  # [A] Hold under targets before team triage closes.
    bed_share_min_free_sauv: int = 2  # [A] Minimum SAUV beds retained before sharing.
    burst_factor: float = 2.0  # [A] Arrival burst multiplier over expected volume.
    burst_window: int = 30  # [A] Arrival burst observation window in minutes.
    event_min_gap: int = 1  # [A] Minimum delay between event-triggered supervisor calls.
    triage_post_min_hold: int = 60  # [A] Minimum open duration before an extra triage post closes.
    lend_min_hold: int = 60  # [A] Minimum bed-lend duration before a bed may return.
    sauv_l1_reserve: int = 2  # [A] SAUV beds held free for L1; tuned from 1 on seeds 1–5.


@dataclass(frozen=True)
class Scoring:
    # [A] Starting score weights; ordering is grounded in FRENCH severity (§5.3).
    base: dict[Level, int] = field(default_factory=lambda: {
        Level.L1: 1000,
        Level.L2: 800,
        Level.L3A: 400,
        Level.L3B: 300,
        Level.L4: 200,
        Level.L5: 100,
    })
    contention_bonus: int = 15  # [A] Small resource-contention bonus (§5.3).
    cap_below_l2: int = 799  # [A] Prevents L3A–L5 overtaking L1–L2 (§5.3).


@dataclass(frozen=True)
class Ward:
    # [A] Aggregate ward bed releases include ICU admissions folded into ward capacity (§4.2b).
    release_rate_per_hour: float = 1.4  # [A] Calibrated on tuning seeds 1–5 (§4.2b).
    max_free_beds: int = 2  # [A] Retained free ward beds (§4.2b).


@dataclass(frozen=True)
class Timing:
    day_start_h: int = 7  # [A] Day shift start hour (§4.2a).
    night_start_h: int = 19  # [A] Night shift start hour (§4.2a).
    recent_window_min: int = 60  # [A] Window of the "recent" snapshot indicators (§5.3).
    burst_spread_min: float = 60  # [A] A scenario burst is spread over this many minutes (§6.1).


@dataclass(frozen=True)
class Sim:
    days: int = 3  # [A] Measured benchmark duration after warm-up (§6.2).
    warmup_min: int = 1440  # [A] Warm-up duration (§6.2).
    drain_max_min: int = 2880  # [A] Max post-arrival drain to let cohort complete.


@dataclass(frozen=True)
class Explain:
    model: str = "gemini-3.6-flash"  # [A]
    max_chars: int = 240  # [A]
    timeout_s: int = 10  # [A]


@dataclass(frozen=True)
class EDConfig:
    mix: Mix = field(default_factory=Mix)
    capacities: Capacities = field(default_factory=Capacities)
    staff: Staff = field(default_factory=Staff)
    durations: Durations = field(default_factory=Durations)
    arrivals: Arrivals = field(default_factory=Arrivals)
    probabilities: Probabilities = field(default_factory=Probabilities)
    patience: Patience = field(default_factory=Patience)
    supervisor: Supervisor = field(default_factory=Supervisor)
    scoring: Scoring = field(default_factory=Scoring)
    ward: Ward = field(default_factory=Ward)
    timing: Timing = field(default_factory=Timing)
    sim: Sim = field(default_factory=Sim)
    explain: Explain = field(default_factory=Explain)

    @classmethod
    def default(cls) -> "EDConfig":
        return cls()
