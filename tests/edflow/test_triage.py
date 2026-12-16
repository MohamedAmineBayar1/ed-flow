from dataclasses import FrozenInstanceError

import pytest

from edflow.model.triage import ADMISSION_MIN, RANK, TARGET_MIN, Level
from edflow.params import EDConfig


def test_targets():
    assert TARGET_MIN == {
        Level.L1: 0,
        Level.L2: 20,
        Level.L3A: 60,
        Level.L3B: 90,
        Level.L4: 120,
        Level.L5: 240,
    }


def test_rank_order():
    assert sorted(Level, key=RANK.get) == [
        Level.L1, Level.L2, Level.L3A, Level.L3B, Level.L4, Level.L5
    ]


def test_admission_rates():
    assert ADMISSION_MIN == {
        Level.L1: 0.90,
        Level.L2: 0.80,
        Level.L3A: 0.50,
        Level.L3B: 0.30,
        Level.L4: 0.10,
        Level.L5: 0.0,
    }


def test_mix_sums_to_one():
    assert abs(sum(EDConfig.default().mix.levels.values()) - 1) < 1e-9


def test_config_is_frozen():
    config = EDConfig.default()
    with pytest.raises(FrozenInstanceError):
        config.sim.days = 9
