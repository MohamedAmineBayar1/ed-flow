from __future__ import annotations

from pathlib import Path
import sys
import pytest

PROJECT_SRC = Path(__file__).resolve().parents[1] / "src"
if str(PROJECT_SRC) not in sys.path:
    sys.path.insert(0, str(PROJECT_SRC))

from agents.llm_triage_agent import LLMTriagePolicy
from agents.triage_agent import EDState
from simulation.ed_simulation import Patient


def _patient(severity: int, arrival_time: float = 0.0) -> Patient:
    return Patient(patient_id=1, arrival_time=arrival_time, severity=severity)


def _base_state(**overrides) -> EDState:
    defaults = dict(
        current_queue_length=0,
        ed_beds_occupied=0,
        doctors_occupied=0,
        imaging_slots_occupied=0,
        admission_beds_occupied=0,
        time_of_day=1.0,
        inscription_desks_occupied=0,
        payment_desks_occupied=0,
        sauv_beds_occupied=0,
        desk_beds_occupied=0,
        uhd_beds_occupied=0,
        usr_beds_occupied=0,
    )
    defaults.update(overrides)
    return EDState(**defaults)


def test_state_bucketing_and_rounding():
    """Verify that queue bucketing and occupancy rounding behave correctly."""
    policy = LLMTriagePolicy(mock_responses={})
    
    # Queue bucketing
    assert policy._bucket_queue(0) == "0"
    assert policy._bucket_queue(2) == "1-3"
    assert policy._bucket_queue(5) == "4-7"
    assert policy._bucket_queue(10) == "8-12"
    assert policy._bucket_queue(15) == "13+"

    # Rounding occupancy to nearest 10%
    # Sauv capacity = 4. 1 occupied -> 25% -> rounded to nearest 10% is 20% in python (bankers rounding)
    assert policy._round_occupancy(1, 4) == 20
    assert policy._round_occupancy(2, 4) == 50
    assert policy._round_occupancy(3, 4) == 80
    assert policy._round_occupancy(4, 4) == 100
    assert policy._round_occupancy(0, 4) == 0


def test_mock_responses_mechanism():
    """Verify that Mock responses are correctly matched and returned."""
    # Build a specific cache key configuration:
    # Key: (severity, queue_bucket, sauv_occ, box_occ, desk_occ, uhd_occ, usr_occ)
    # Severity 3, queue length 5 ("4-7"), sauv beds occupied 2/4 (50%), box 2/4 (50%), others 0
    mock_responses = {
        (3, "4-7", 50, 50, 0, 0, 0): {"priority": 2, "reasoning": "Escalated due to high capacity"}
    }
    policy = LLMTriagePolicy(mock_responses=mock_responses)

    patient = _patient(severity=3)
    state = _base_state(
        current_queue_length=5,
        sauv_beds_occupied=2,
        doctors_occupied=2
    )

    priority = policy.assign_priority(patient, state)
    assert priority == 2


def test_cache_hits_work_correctly():
    """Verify that once a priority is fetched, it is cached and retrieved directly."""
    policy = LLMTriagePolicy()
    
    # Manually populate cache for a key
    cache_key = (4, "0", 0, 0, 0, 0, 0)
    policy.cache[cache_key] = {"priority": 3, "reasoning": "Cached escalation"}

    patient = _patient(severity=4)
    state = _base_state()

    # The policy should return the cached priority instead of falling back or calling API
    priority = policy.assign_priority(patient, state)
    assert priority == 3
    assert policy.fallback_count == 0


def test_fallback_when_api_missing_or_fails():
    """Verify that the policy falls back to rule-based triage when LLM is unavailable."""
    policy = LLMTriagePolicy(api_key="INVALID")
    policy.client = None  # Force client to be None to simulate initialization failure or missing key
    assert policy.client is None

    patient = _patient(severity=4)
    
    # High congestion state that forces escalation to priority 3
    state = _base_state(
        current_queue_length=14,
        ed_beds_occupied=10,
        doctors_occupied=4,
        imaging_slots_occupied=2,
        admission_beds_occupied=9,
        time_of_day=18.0,
        sauv_beds_occupied=4,
        desk_beds_occupied=10,
        uhd_beds_occupied=6,
    )

    # RuleBasedAdaptiveTriagePolicy should determine priority, incrementing fallback count
    priority = policy.assign_priority(patient, state)
    
    # ESI 4 patient under high congestion escalates to priority 3
    assert priority == 3
    assert policy.fallback_count == 1


def test_get_cache_stats_includes_fallback_count():
    """Verify that get_cache_stats() returns the correct hit, miss, and fallback metrics."""
    policy = LLMTriagePolicy()
    policy.cache_hits = 10
    policy.cache_misses = 5
    policy.fallback_count = 3
    
    stats = policy.get_cache_stats()
    assert stats["cache_hits"] == 10
    assert stats["cache_misses"] == 5
    assert stats["hit_rate_percentage"] == pytest.approx(66.67, abs=0.01)
    assert stats["fallback_count"] == 3
