"""FRENCH triage levels and their reference targets."""

from enum import Enum


class Level(str, Enum):
    L1 = "1"
    L2 = "2"
    L3A = "3A"
    L3B = "3B"
    L4 = "4"
    L5 = "5"


# [S] FRENCH IOA targets, design spec §4.1.
TARGET_MIN: dict[Level, int] = {
    Level.L1: 0,
    Level.L2: 20,
    Level.L3A: 60,
    Level.L3B: 90,
    Level.L4: 120,
    Level.L5: 240,
}

# [S] FRENCH severity ordering, design spec §4.1.
RANK: dict[Level, int] = {
    Level.L1: 0,
    Level.L2: 1,
    Level.L3A: 2,
    Level.L3B: 3,
    Level.L4: 4,
    Level.L5: 5,
}

# [S] Expected admission rates per FRENCH level, design spec §4.1.
ADMISSION_MIN: dict[Level, float] = {
    Level.L1: 0.90,
    Level.L2: 0.80,
    Level.L3A: 0.50,
    Level.L3B: 0.30,
    Level.L4: 0.10,
    Level.L5: 0.0,
}

# UI display colours (plan Global Constraints); not a model parameter.
LEVEL_COLOURS: dict[Level, str] = {
    Level.L1: "#dc2626",
    Level.L2: "#f59e0b",
    Level.L3A: "#eab308",
    Level.L3B: "#16a34a",
    Level.L4: "#0ea5e9",
    Level.L5: "#8b5cf6",
}
