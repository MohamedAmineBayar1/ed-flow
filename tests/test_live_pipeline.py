"""Unit tests for the LiveOperationalPipeline using in-memory SQLite."""

from __future__ import annotations

import random
from pathlib import Path
import sys

PROJECT_SRC = Path(__file__).resolve().parents[1] / "src"
if str(PROJECT_SRC) not in sys.path:
    sys.path.insert(0, str(PROJECT_SRC))

import pytest

from live.db_access import DatabaseManager
from live.live_ed_state import LiveEDState
from live.live_pipeline import LiveOperationalPipeline


@pytest.fixture
def pipeline() -> LiveOperationalPipeline:
    db = DatabaseManager(patients_db_path=":memory:", resources_db_path=":memory:")
    live_state = LiveEDState(db)
    return LiveOperationalPipeline(
        db=db,
        live_state=live_state,
        log_jsonl_path="results/test_live_logs.jsonl",
    )


def test_register_and_process_critical_patient(pipeline: LiveOperationalPipeline):
    # Critical patient (Severity 1)
    data = {
        "name": "Jean Dupont",
        "age": 65,
        "chief_complaint": "Arrêt cardiaque ressuscité",
        "severity": 1,
    }
    result = pipeline.register_and_process(data)

    assert result["severity"] == 1
    assert result["priority"] == 1
    assert result["route_plan"]["destination"] == "SAUV"
    assert result["allocation"]["destination"] == "SAUV"
    assert result["status"] == "IN_TREATMENT"
    assert result["assigned_resource_id"] == "SAUV-1"

    # Verify patient in DB
    record = pipeline.db.get_patient(result["patient_id"])
    assert record["status"] == "IN_TREATMENT"
    assert record["allocated_unit"] == "SAUV"
    assert record["allocated_resource_id"] == "SAUV-1"


def test_register_and_process_sauv_full_severity2_fallback(pipeline: LiveOperationalPipeline):
    # First, fill all 4 SAUV beds with severity 1 patients
    for i in range(4):
        pipeline.register_and_process({
            "name": f"Critique_{i}",
            "age": 50,
            "chief_complaint": "Polytraumatisme",
            "severity": 1,
        })

    assert pipeline.live_state.sauv_beds_occupied == 4

    # Now register Severity 2 patient
    # In ClinicalRoutingAgent: if SAUV is full, severity 2 routes to RoutePlan("BOX", "UHD")
    # ResourceAllocationAgent allows BOX for severity 2
    res_s2 = pipeline.register_and_process({
        "name": "Marc",
        "age": 42,
        "chief_complaint": "Douleur thoracique intense",
        "severity": 2,
    })

    assert res_s2["route_plan"]["destination"] == "BOX"
    assert res_s2["allocation"]["destination"] == "BOX"
    assert res_s2["assigned_resource_id"] == "BOX-1"
    assert res_s2["status"] == "IN_TREATMENT"


def test_register_and_process_all_full_enqueues_patient(pipeline: LiveOperationalPipeline):
    # Fill SAUV (4) and BOX (4)
    for i in range(4):
        pipeline.register_and_process({
            "name": f"Critique_{i}",
            "age": 50,
            "chief_complaint": "Polytraumatisme",
            "severity": 1,
        })
    for i in range(4):
        pipeline.register_and_process({
            "name": f"BoxPatient_{i}",
            "age": 35,
            "chief_complaint": "Fracture ouverte",
            "severity": 3,
        })

    assert pipeline.live_state.sauv_beds_occupied == 4
    assert pipeline.live_state.doctors_occupied == 4

    # Now register another severity 3 patient: BOX is full
    res_queued = pipeline.register_and_process({
        "name": "Sophie",
        "age": 28,
        "chief_complaint": "Abdomen aigu",
        "severity": 3,
    })

    # Patient cannot be assigned immediately -> WAITING
    assert res_queued["status"] == "WAITING"
    assert res_queued["assigned_resource_id"] is None

    waiting_list = pipeline.db.get_waiting_patients()
    assert any(p["patient_id"] == res_queued["patient_id"] for p in waiting_list)


def test_manual_override_discharge(pipeline: LiveOperationalPipeline):
    # Register and allocate patient to SAUV-1
    res = pipeline.register_and_process({
        "name": "Lucie",
        "age": 70,
        "chief_complaint": "Détresse respiratoire",
        "severity": 1,
    })
    res_id = res["assigned_resource_id"]
    assert res_id == "SAUV-1"
    assert pipeline.live_state.sauv_beds_occupied == 1

    # Manually discharge
    rel_dict = pipeline.manual_override_discharge(res_id)
    freed_pid = rel_dict["freed_patient_id"]
    assert freed_pid == res["patient_id"]
    assert pipeline.live_state.sauv_beds_occupied == 0

    record = pipeline.db.get_patient(freed_pid)
    assert record["status"] == "DISCHARGED"
    assert record["discharge_time"] is not None

    # Check decision log for manual override
    logs = pipeline.db.get_recent_decisions()
    assert any(l["decision_type"] == "manual_override" for l in logs)


def test_auto_admission_on_discharge(pipeline: LiveOperationalPipeline):
    # Fill SAUV with 4 patients
    pids = []
    for i in range(4):
        res = pipeline.register_and_process({
            "name": f"Critique_{i}",
            "age": 50,
            "chief_complaint": "Trauma",
            "severity": 1,
        })
        pids.append(res["patient_id"])

    assert pipeline.live_state.sauv_beds_occupied == 4

    # 5th patient arrives (Severity 1) -> Must wait for SAUV
    queued_res = pipeline.register_and_process({
        "name": "Patient_En_Attente",
        "age": 60,
        "chief_complaint": "Detresse vitale",
        "severity": 1,
    })
    assert queued_res["status"] == "WAITING"
    queued_pid = queued_res["patient_id"]

    # Now discharge one of the SAUV patients (e.g. SAUV-1)
    rel_result = pipeline.manual_override_discharge("SAUV-1")
    assert rel_result["freed_patient_id"] == pids[0]

    # Queued patient should be automatically admitted into SAUV-1!
    auto_adm = rel_result["auto_admitted"]
    assert auto_adm is not None
    assert auto_adm["patient_id"] == queued_pid

    # Check patient record in DB is now IN_TREATMENT in SAUV-1
    record = pipeline.db.get_patient(queued_pid)
    assert record["status"] == "IN_TREATMENT"
    assert record["allocated_resource_id"] == "SAUV-1"

    # SAUV is still full (4/4) because the waiting patient took the bed immediately
    assert pipeline.live_state.sauv_beds_occupied == 4


def test_transfer_to_secondary_and_auto_admit(pipeline: LiveOperationalPipeline):
    # Register patient into BOX
    res = pipeline.register_and_process({
        "name": "BoxPatient_1",
        "age": 45,
        "chief_complaint": "Douleur abdominale",
        "severity": 3,
    })
    p1_id = res["patient_id"]
    box_slot = res["assigned_resource_id"]
    assert box_slot is not None
    assert box_slot.startswith("BOX-")

    # Transfer patient to UHD (Short-stay hospital unit)
    tx_result = pipeline.transfer_to_secondary(
        patient_id=p1_id,
        from_resource_id=box_slot,
        to_unit="UHD",
    )
    new_slot = tx_result["new_resource_id"]
    assert new_slot is not None
    assert new_slot.startswith("UHD-")

    # Patient is now in UHD
    record = pipeline.db.get_patient(p1_id)
    assert record["allocated_unit"] == "UHD"
    assert record["allocated_resource_id"] == new_slot
    assert record["status"] == "IN_TREATMENT"

    # BOX slot is now available
    assert pipeline.live_state.is_at_capacity(box_slot) is False

