import random

import pytest

from edflow.model.arrivals import arrival_rate_per_hour
from edflow.model.patient import PatientGenerator
from edflow.model.triage import ADMISSION_MIN, Level
from edflow.params import EDConfig, Mix


def test_arrival_blocks():
    config = EDConfig.default()
    rate = lambda hour: arrival_rate_per_hour(hour, config)
    assert rate(8) == pytest.approx(14.4, rel=0.01)
    assert rate(15) == pytest.approx(10.5, rel=0.01)
    assert rate(22) == pytest.approx(8.4, rel=0.01)
    assert sum(rate(hour) for hour in range(24)) == pytest.approx(250)


def test_l1_always_unstable():
    generator = PatientGenerator(EDConfig.default(), random.Random(1))
    mix = Mix(levels={level: float(level is Level.L1) for level in Level})
    patients = [generator.make(i, float(i), mix) for i in range(2000)]
    assert all(not p.stable and p.outcome in {"icu", "usr"} for p in patients)


def test_admission_rates():
    generator = PatientGenerator(EDConfig.default(), random.Random(1))
    patients = [generator.make(i, float(i)) for i in range(50000)]
    for level, expected in ADMISSION_MIN.items():
        sample = [p for p in patients if p.level is level]
        admitted = sum(p.outcome != "home" for p in sample) / len(sample)
        if level is Level.L1:
            # Controller ruling: FRENCH L1 admission is a >=90% floor, so L1 is always admitted.
            assert admitted >= expected
        else:
            assert admitted == pytest.approx(expected, abs=0.03)


def test_uhcd_share():
    generator = PatientGenerator(EDConfig.default(), random.Random(1))
    patients = [generator.make(i, float(i)) for i in range(50000)]
    share = sum(p.outcome == "uhcd" for p in patients) / len(patients)
    assert share == pytest.approx(0.09, abs=0.02)


def test_deterministic():
    config = EDConfig.default()
    g1, g2 = PatientGenerator(config, random.Random(42)), PatientGenerator(config, random.Random(42))
    assert [g1.make(i, float(i)) for i in range(100)] == [g2.make(i, float(i)) for i in range(100)]


def test_patience_only_low_acuity():
    generator = PatientGenerator(EDConfig.default(), random.Random(11))
    patients = [generator.make(i, float(i)) for i in range(5000)]
    assert all(p.patience is None for p in patients if p.level in {Level.L1, Level.L2, Level.L3A, Level.L3B})


def test_unstable_never_uhcd():
    generator = PatientGenerator(EDConfig.default(), random.Random(3))
    patients = [generator.make(i, float(i)) for i in range(50000)]
    assert any(not p.stable and p.level is Level.L3A for p in patients)
    assert all(p.outcome != "uhcd" for p in patients if not p.stable)
