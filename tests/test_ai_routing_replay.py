from __future__ import annotations

from pathlib import Path
import json
import random
import sys

PROJECT_SRC = Path(__file__).resolve().parents[1] / "src"
if str(PROJECT_SRC) not in sys.path:
    sys.path.insert(0, str(PROJECT_SRC))

from agents.ai_routing_agents import ReplayClinicalRoutingAgent, ReplayResourceAllocationAgent
from agents.triage_agent import EDState
from simulation.ed_simulation import Patient, RoutePlan


def _state() -> EDState:
    return EDState(0, 0, 0, 0, 0, 12.0)


def test_clinical_replay_uses_cached_decision_and_builds_prompt(tmp_path: Path):
    patient = Patient(1, 0.0, 2)
    state = _state()
    agent = ReplayClinicalRoutingAgent(tmp_path / "clinical.jsonl")
    key = agent._state_key(patient, state)
    (tmp_path / "clinical.jsonl").write_text(
        json.dumps({"state_key": list(key), "response": {"destination": "SAUV", "secondary_destination": "EXIT"}}) + "\n",
        encoding="utf-8",
    )
    agent = ReplayClinicalRoutingAgent(tmp_path / "clinical.jsonl")

    assert agent.plan(patient, state, random.Random(1)) == RoutePlan("SAUV", "EXIT")
    assert agent.replay_hits == 1
    assert "Clinical Routing Decision" in agent.build_prompt(patient, state)


def test_resource_replay_falls_back_when_cache_misses(tmp_path: Path):
    agent = ReplayResourceAllocationAgent(tmp_path / "resource.jsonl")
    decision = agent.allocate(Patient(1, 0.0, 2), RoutePlan("SAUV", "EXIT"), _state())

    assert decision.destination == "SAUV"
    assert agent.replay_misses == 1
    assert "Resource Allocation Decision" in agent.build_prompt(Patient(1, 0.0, 2), RoutePlan("SAUV", "EXIT"), _state())