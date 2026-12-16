"""Operational agent execution pipeline for real patient registrations.

Connects the existing agent layer (TriageAgent/LLMTriagePolicy, ClinicalRoutingAgent,
ResourceAllocationAgent) to LiveEDState and SQLite.
"""

from __future__ import annotations

import json
import logging
import random
from datetime import datetime
from pathlib import Path
from typing import Any

from agents.triage_agent import RuleBasedAdaptiveTriagePolicy, TriagePolicy
from agents.clinical_routing_agent import ClinicalRoutingAgent
from agents.resource_allocation_agent import ResourceAllocationAgent
from simulation.ed_simulation import RoutePlan
from live.db_access import DatabaseManager, default_db
from live.live_ed_state import LiveEDState

logger = logging.getLogger("LivePipeline")


class LiveOperationalPipeline:
    """Orchestrates live patient flow and agent decisions."""

    def __init__(
        self,
        db: DatabaseManager | None = None,
        live_state: LiveEDState | None = None,
        triage_policy: TriagePolicy | None = None,
        routing_agent: ClinicalRoutingAgent | None = None,
        allocation_agent: ResourceAllocationAgent | None = None,
        log_jsonl_path: str = "results/llm_triage_logs.jsonl",
    ) -> None:
        self.db = db or default_db
        self.live_state = live_state or LiveEDState(self.db)
        self.triage_policy = triage_policy or RuleBasedAdaptiveTriagePolicy()
        self.routing_agent = routing_agent or ClinicalRoutingAgent(sauv_capacity=4)
        self.allocation_agent = allocation_agent or ResourceAllocationAgent(sauv_capacity=4, box_capacity=4)
        self.log_jsonl_path = Path(log_jsonl_path)
        self.rng = random.Random()

    def register_and_process(
        self,
        patient_data: dict[str, Any],
        custom_rng: random.Random | None = None,
    ) -> dict[str, Any]:
        """Register a patient and immediately execute the 3-stage agent pipeline.
        
        Steps:
        1. Insert patient into SQLite with real arrival timestamp -> WAITING.
        2. TriageAgent / Policy assigns priority score (1-5).
        3. ClinicalRoutingAgent decides primary & secondary destinations.
        4. ResourceAllocationAgent decides resource allocation / wait / fallback.
        5. Atomically allocate resource if available, or keep in waiting queue.
        6. Persist decisions to DB and decision logs.
        """
        rng = custom_rng or self.rng

        # 1. Insert patient
        name = patient_data.get("name", "Anonyme")
        age = int(patient_data.get("age", 40))
        complaint = patient_data.get("chief_complaint", "Non spécifié")
        severity = int(patient_data.get("severity", 3))

        patient_id = self.db.insert_patient(
            name=name,
            age=age,
            chief_complaint=complaint,
            severity=severity,
        )
        patient_record = self.db.get_patient(patient_id)
        if not patient_record:
            raise RuntimeError(f"Failed to retrieve registered patient #{patient_id}")

        agent_patient = self.live_state.build_agent_patient(patient_record)

        # Snapshot of state prior to decisions
        state_snapshot = {
            "queue_length": self.live_state.current_queue_length,
            "sauv_occupied": self.live_state.sauv_beds_occupied,
            "box_occupied": self.live_state.doctors_occupied,
            "desk_occupied": self.live_state.desk_beds_occupied,
            "uhd_occupied": self.live_state.uhd_beds_occupied,
            "usr_occupied": self.live_state.usr_beds_occupied,
            "time_of_day": round(self.live_state.time_of_day, 2),
        }

        # 2. Stage 1: Triage Priority Assignment
        triage_priority = self.triage_policy.assign_priority(agent_patient, self.live_state)
        triage_source = "agent" if not getattr(self.triage_policy, "fallback_count", 0) else "rule_fallback"
        triage_reason = (
            f"Escalated from severity {severity} to priority {triage_priority} due to congestion"
            if triage_priority < severity
            else f"Maintained standard priority {triage_priority} matching severity"
        )

        self.db.log_decision(
            patient_id=patient_id,
            decision_type="triage",
            decision_value=str(triage_priority),
            source=triage_source,
            reasoning=triage_reason,
            state_snapshot=state_snapshot,
        )

        # 3. Stage 2: Clinical Routing
        route_plan: RoutePlan = self.routing_agent.plan(agent_patient, self.live_state, rng)
        routing_source = "agent" if not getattr(self.routing_agent, "fallback_count", 0) else "rule_fallback"
        routing_reason = f"Routed to {route_plan.destination} (secondary: {route_plan.secondary_destination})"

        self.db.log_decision(
            patient_id=patient_id,
            decision_type="routing",
            decision_value=f"{route_plan.destination} -> {route_plan.secondary_destination}",
            source=routing_source,
            reasoning=routing_reason,
            state_snapshot=state_snapshot,
        )

        # 4. Stage 3: Resource Allocation
        allocation = self.allocation_agent.allocate(agent_patient, route_plan, self.live_state)
        allocation_source = "fallback" if allocation.fallback_used else "agent"
        alloc_dest = allocation.destination

        self.db.log_decision(
            patient_id=patient_id,
            decision_type="allocation",
            decision_value=f"{alloc_dest} (wait={allocation.wait_for_resource})",
            source=allocation_source,
            reasoning=allocation.reason,
            state_snapshot=state_snapshot,
        )

        # Append to JSONL log matching llm_triage_agent format
        self._append_jsonl_log(
            patient_id=patient_id,
            severity=severity,
            priority=triage_priority,
            route=f"{route_plan.destination}->{route_plan.secondary_destination}",
            destination=alloc_dest,
            source=allocation_source,
            reasoning=f"{triage_reason} | {allocation.reason}",
            state_snapshot=state_snapshot,
        )

        # 5. Attempt Immediate Bed Assignment if Slot Available
        secondary = (
            "UHD"
            if alloc_dest == "BOX" and severity == 2
            else (route_plan.secondary_destination or "EXIT")
        )

        assigned_resource_id = None
        status = "WAITING"

        # Check if the allocated destination currently has available capacity
        if self.live_state.available_capacity(alloc_dest) > 0:
            assigned_resource_id = self.db.assign_resource(
                patient_id=patient_id,
                unit=alloc_dest,
            )
            if assigned_resource_id:
                status = "IN_TREATMENT"

        # Update patient status in DB
        self.db.update_patient_triage(
            patient_id=patient_id,
            triage_priority=triage_priority,
            primary_destination=alloc_dest,
            secondary_destination=secondary,
            allocated_unit=alloc_dest if assigned_resource_id else None,
            allocated_resource_id=assigned_resource_id,
            status=status,
        )

        capacity_alert = False
        alert_message = ""
        if not assigned_resource_id:
            capacity_alert = True
            alert_message = (
                f"ALERTE CAPACITE: L'unite {alloc_dest} est saturee! "
                f"Le patient #{patient_id} ({name}, Gravite {severity}) est place en file d'attente prioritaire."
            )

        # ---- Real-Time Terminal Output (ASCII safe for Windows console) ----
        print("\n" + "=" * 70, flush=True)
        print(f"[LIVE AGENT PIPELINE] Patient #{patient_id}: {name} (Age: {age}, Severity: {severity})", flush=True)
        print(f"  |-- [TRIAGE]     Priority {triage_priority} (Severity {severity}) | {triage_reason}", flush=True)
        print(f"  |-- [ROUTING]    Destination: {route_plan.destination} (Secondary: {route_plan.secondary_destination})", flush=True)
        print(f"  |-- [ALLOCATION] Unit: {alloc_dest} (Source: {allocation_source}) | {allocation.reason}", flush=True)
        if assigned_resource_id:
            print(f"  +-- [ASSIGNMENT] Assigned to {assigned_resource_id} -> Status: IN_TREATMENT", flush=True)
        else:
            print(f"  +-- [CAPACITY ALERT] {alloc_dest} is FULL! Patient queued in WAITING list.", flush=True)
        print("=" * 70 + "\n", flush=True)

        return {
            "patient_id": patient_id,
            "name": name,
            "age": age,
            "chief_complaint": complaint,
            "severity": severity,
            "priority": triage_priority,
            "route_plan": {
                "destination": route_plan.destination,
                "secondary": route_plan.secondary_destination,
            },
            "allocation": {
                "destination": alloc_dest,
                "wait_for_resource": allocation.wait_for_resource,
                "fallback_used": allocation.fallback_used,
                "reason": allocation.reason,
                "source": allocation_source,
            },
            "assigned_resource_id": assigned_resource_id,
            "status": status,
            "capacity_alert": capacity_alert,
            "alert_message": alert_message,
        }

    def manual_override_discharge(self, resource_id: str) -> dict[str, Any]:
        """Staff manually discharges patient, freeing bed and auto-admitting next waiting patient."""
        freed_pid, auto_admitted = self.db.release_and_auto_admit(resource_id, discharge_patient=True)
        if freed_pid:
            self.db.log_decision(
                patient_id=freed_pid,
                decision_type="manual_override",
                decision_value=f"Discharge from {resource_id}",
                source="manual_override",
                reasoning="ED staff manually discharged patient and released resource.",
            )
            print(f"\n[MANUAL DISCHARGE] Patient #{freed_pid} discharged from {resource_id}.", flush=True)

        if auto_admitted:
            admitted_pid = auto_admitted["patient_id"]
            admitted_prio = auto_admitted.get("triage_priority", "?")
            self.db.log_decision(
                patient_id=admitted_pid,
                decision_type="auto_admission",
                decision_value=f"Auto-admitted to {resource_id}",
                source="agent",
                reasoning=f"Auto-admitted from priority queue (Priority {admitted_prio}) into newly freed bed {resource_id}.",
            )
            print(f"[AUTO-ADMISSION] Patient #{admitted_pid} ({auto_admitted.get('name')}) automatically admitted to {resource_id} from waiting queue!\n", flush=True)

        return {
            "freed_patient_id": freed_pid,
            "auto_admitted": auto_admitted,
        }

    def transfer_to_secondary(
        self, patient_id: int, from_resource_id: str, to_unit: str
    ) -> dict[str, Any]:
        """Transfer patient from primary room (e.g. BOX) to downstream unit (e.g. UHD/DESK/USR).
        
        Frees the primary room and automatically admits the next waiting patient into it!
        """
        new_resource_id, auto_admitted = self.db.transfer_patient(
            patient_id=patient_id,
            from_resource_id=from_resource_id,
            to_unit=to_unit,
        )

        if new_resource_id:
            self.db.log_decision(
                patient_id=patient_id,
                decision_type="transfer",
                decision_value=f"{from_resource_id} -> {new_resource_id}",
                source="agent",
                reasoning=f"Transferred patient to secondary unit {to_unit} ({new_resource_id}).",
            )
            print(f"\n[TRANSFER] Patient #{patient_id} transferred from {from_resource_id} to {new_resource_id}.", flush=True)

        if auto_admitted:
            admitted_pid = auto_admitted["patient_id"]
            admitted_prio = auto_admitted.get("triage_priority", "?")
            self.db.log_decision(
                patient_id=admitted_pid,
                decision_type="auto_admission",
                decision_value=f"Auto-admitted to {from_resource_id}",
                source="agent",
                reasoning=f"Auto-admitted from priority queue (Priority {admitted_prio}) into bed {from_resource_id} freed by patient transfer.",
            )
            print(f"[AUTO-ADMISSION] Patient #{admitted_pid} ({auto_admitted.get('name')}) automatically admitted to {from_resource_id} from waiting queue!\n", flush=True)

        return {
            "new_resource_id": new_resource_id,
            "auto_admitted": auto_admitted,
        }

    def manual_override_assign(
        self, patient_id: int, unit: str, resource_id: str | None = None
    ) -> str | None:
        """Staff manually assigns a specific resource slot to a patient."""
        assigned_id = self.db.assign_resource(patient_id, unit, resource_id)
        if assigned_id:
            self.db.log_decision(
                patient_id=patient_id,
                decision_type="manual_override",
                decision_value=f"Assigned to {assigned_id}",
                source="manual_override",
                reasoning="ED staff manually assigned bed slot.",
            )
        return assigned_id

    def _append_jsonl_log(
        self,
        patient_id: int,
        severity: int,
        priority: int,
        route: str,
        destination: str,
        source: str,
        reasoning: str,
        state_snapshot: dict[str, Any],
    ) -> None:
        """Append log entry matching the llm_triage_agent JSONL schema."""
        try:
            self.log_jsonl_path.parent.mkdir(parents=True, exist_ok=True)
            log_entry = {
                "timestamp": datetime.now().isoformat(),
                "model": f"live_pipeline_{source}",
                "patient_id": patient_id,
                "prompt": f"Live registration: severity={severity}, snapshot={state_snapshot}",
                "response": {
                    "priority": priority,
                    "route": route,
                    "destination": destination,
                    "reasoning": reasoning,
                },
                "state_key": [
                    severity,
                    state_snapshot.get("queue_length"),
                    state_snapshot.get("sauv_occupied"),
                    state_snapshot.get("box_occupied"),
                    state_snapshot.get("desk_occupied"),
                    state_snapshot.get("uhd_occupied"),
                    state_snapshot.get("usr_occupied"),
                ],
            }
            with open(self.log_jsonl_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(log_entry) + "\n")
        except Exception as exc:
            logger.warning(f"Could not append to JSONL log: {exc}")


# Module-level convenience function
_default_pipeline = LiveOperationalPipeline()


def register_and_process(
    patient_data: dict[str, Any],
    live_state: LiveEDState | None = None,
) -> dict[str, Any]:
    """Convenience functional wrapper for the live registration pipeline."""
    if live_state is not None:
        pipeline = LiveOperationalPipeline(db=live_state.db, live_state=live_state)
        return pipeline.register_and_process(patient_data)
    return _default_pipeline.register_and_process(patient_data)
