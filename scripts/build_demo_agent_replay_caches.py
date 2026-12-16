"""Build deterministic demo replay caches from states encountered in a run."""

from __future__ import annotations

import json
from pathlib import Path
import random
import sys

PROJECT_SRC = Path(__file__).resolve().parents[1] / "src"
if str(PROJECT_SRC) not in sys.path:
    sys.path.insert(0, str(PROJECT_SRC))

from agents.ai_routing_agents import (  # noqa: E402
    ReplayClinicalRoutingAgent,
    ReplayResourceAllocationAgent,
)
from simulation.ed_simulation import SimulationConfig, run_ed_simulation  # noqa: E402
from agents.triage_agent import StaticTriagePolicy  # noqa: E402


def _clinical_response(key: tuple) -> dict:
    severity = key[1]
    sauv_occupancy = key[3]
    if severity == 1:
        destination, secondary = "SAUV", "EXIT"
    elif severity == 2 and sauv_occupancy < 80:
        destination, secondary = "SAUV", "EXIT"
    elif severity == 2:
        destination, secondary = "BOX", "UHD"
    elif severity == 3:
        destination, secondary = ("BOX", random.choice(["DESK", "UHD", "USR", "EXIT"]))
    elif severity == 4:
        destination, secondary = ("BOX", random.choice(["DESK", "USR", "EXIT"]))
    else:
        destination, secondary = "BOX", "EXIT"
    return {
        "destination": destination,
        "secondary_destination": secondary,
        "reasoning": "Demo replay decision generated from severity and current occupancy.",
    }


def _allocation_response(key: tuple) -> dict:
    severity = key[1]
    proposed_destination = key[2]
    sauv_occupancy = key[4]
    if severity == 1:
        destination = "SAUV"
        reason = "Severity 1 must wait for SAUV; reassignment is forbidden."
    elif severity == 2 and proposed_destination == "SAUV" and sauv_occupancy >= 80:
        destination = "BOX"
        reason = "Demo replay chooses the permitted BOX alternative because SAUV is full."
    else:
        destination = proposed_destination
        reason = "Demo replay keeps the proposed clinically permitted resource."
    return {
        "destination": destination,
        "wait_for_resource": True,
        "reasoning": reason,
    }


def _write_cache(path: Path, entries: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(entry, ensure_ascii=False) + "\n" for entry in entries),
        encoding="utf-8",
    )


def main() -> None:
    random.seed(20260907)
    config = SimulationConfig(
        run_length=360.0,
        morning_arrival_rate_per_hour=20.0,
        evening_arrival_rate_per_hour=20.0,
        seed=20260907,
    )
    routing_agent = ReplayClinicalRoutingAgent(sauv_capacity=config.sauv_capacity)
    allocation_agent = ReplayResourceAllocationAgent(
        sauv_capacity=config.sauv_capacity,
        box_capacity=config.box_capacity,
    )
    run_ed_simulation(
        config=config,
        triage_policy=StaticTriagePolicy(),
        clinical_routing_agent=routing_agent,
        resource_allocation_agent=allocation_agent,
    )

    routing_entries = [
        {"agent": "clinical_routing", "state_key": list(key), "response": _clinical_response(key)}
        for key in sorted(routing_agent.missed_keys, key=str)
    ]
    allocation_entries = [
        {"agent": "resource_allocation", "state_key": list(key), "response": _allocation_response(key)}
        for key in sorted(allocation_agent.missed_keys, key=str)
    ]
    _write_cache(Path("results/clinical_routing_validated_cache.jsonl"), routing_entries)
    _write_cache(Path("results/resource_allocation_validated_cache.jsonl"), allocation_entries)
    print(f"Clinical routing demo entries: {len(routing_entries)}")
    print(f"Resource allocation demo entries: {len(allocation_entries)}")


if __name__ == "__main__":
    main()