"""FastAPI backend for Live Emergency Department Operational Tracking Board.

Exposes high-performance REST endpoints for real-time telemetry, bed tracking,
patient registration through the multi-agent pipeline, downstream transfers,
and decision audit trails.
"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from typing import Any

# Ensure src is in sys.path
PROJECT_SRC = Path(__file__).resolve().parents[1]
if str(PROJECT_SRC) not in sys.path:
    sys.path.insert(0, str(PROJECT_SRC))

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from live.db_access import DatabaseManager, default_db
from live.live_ed_state import LiveEDState
from live.live_pipeline import LiveOperationalPipeline

app = FastAPI(
    title="Emergency Department Live Operations API",
    description="Real-time clinical telemetry & multi-agent ED orchestration API",
    version="1.0.0",
)

# Enable CORS for local React / Vite dev server
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# SLA delay targets in minutes by gravity code 1-5
SLA_TARGETS_MINUTES = {
    1: 0.0,
    2: 15.0,
    3: 30.0,
    4: 60.0,
    5: 120.0,
}

UNIT_METADATA = {
    "SAUV": {"name": "Salle d'Accueil des Urgences Vitales (Déchocage)", "color": "#ef4444", "critical": True},
    "BOX": {"name": "Box de Consultation Médecin", "color": "#f59e0b", "critical": False},
    "DESK": {"name": "Circuit Court Ambulatoire", "color": "#3b82f6", "critical": False},
    "UHD": {"name": "Unité d'Hospitalisation de Courte Durée (<24h)", "color": "#8b5cf6", "critical": False},
    "USR": {"name": "Unité de Surveillance Rapprochée", "color": "#ec4899", "critical": False},
}

# Singleton instances
db = default_db
live_state = LiveEDState(db)
pipeline = LiveOperationalPipeline(db=db, live_state=live_state)


# -------------------------------------------------------------------
# Request Models
# -------------------------------------------------------------------
class PatientRegisterRequest(BaseModel):
    name: str = Field(..., min_length=1, example="Jean Dupont")
    age: int = Field(..., ge=1, le=125, example=58)
    chief_complaint: str = Field(..., example="Douleur rétro-sternale constrictive")
    severity: int = Field(..., ge=1, le=5, example=2)


class TransferRequest(BaseModel):
    patient_id: int
    from_resource_id: str
    to_unit: str


class DischargeRequest(BaseModel):
    resource_id: str


# -------------------------------------------------------------------
# Endpoints
# -------------------------------------------------------------------
@app.get("/api/status")
def get_status() -> dict[str, Any]:
    """Retrieve top-level clinical telemetry, census, and SLA counts."""
    now = datetime.now()
    now_ts = now.timestamp()
    occupancy_data = db.get_resource_occupancy()
    waiting_patients = db.get_waiting_patients()

    total_occupied = sum(u["occupied"] for u in occupancy_data.values())
    total_capacity = sum(u["total"] for u in occupancy_data.values())
    occupancy_rate = round((total_occupied / total_capacity * 100) if total_capacity else 0, 1)

    sla_breaches = 0
    sla_warning = 0
    for p in waiting_patients:
        sev = p["severity"]
        target = SLA_TARGETS_MINUTES.get(sev, 60.0)
        elapsed = (now_ts - p["arrival_timestamp"]) / 60.0
        if elapsed > target:
            sla_breaches += 1
        elif elapsed > (target * 0.7):
            sla_warning += 1

    return {
        "timestamp": now_ts,
        "clock_time": now.strftime("%H:%M:%S"),
        "date_str": now.strftime("%A %d %B %Y"),
        "census": {
            "total_waiting": len(waiting_patients),
            "total_occupied": total_occupied,
            "total_capacity": total_capacity,
            "occupancy_rate_percent": occupancy_rate,
            "sla_breaches": sla_breaches,
            "sla_warning": sla_warning,
        },
        "units": {
            unit: {
                **info,
                "occupied": occupancy_data.get(unit, {}).get("occupied", 0),
                "total": occupancy_data.get(unit, {}).get("total", 0),
                "available": occupancy_data.get(unit, {}).get("available", 0),
            }
            for unit, info in UNIT_METADATA.items()
        },
    }


@app.get("/api/beds")
def get_beds() -> dict[str, list[dict[str, Any]]]:
    """Retrieve detailed bed occupancy for all clinical units."""
    now_ts = datetime.now().timestamp()
    units = ["SAUV", "BOX", "DESK", "UHD", "USR"]
    result: dict[str, list[dict[str, Any]]] = {}

    for unit in units:
        slots = db.get_resources_by_unit(unit)
        unit_beds = []
        for s in slots:
            p = s.get("patient")
            patient_info = None
            if p:
                arr_ts = p.get("arrival_timestamp", now_ts)
                elapsed_min = max(0.0, (now_ts - arr_ts) / 60.0)
                patient_info = {
                    "patient_id": p["patient_id"],
                    "name": p["name"],
                    "age": p["age"],
                    "severity": p["severity"],
                    "triage_priority": p.get("triage_priority", p["severity"]),
                    "chief_complaint": p["chief_complaint"],
                    "secondary_destination": p.get("secondary_destination") or "EXIT",
                    "elapsed_treatment_minutes": round(elapsed_min, 1),
                }

            unit_beds.append({
                "resource_id": s["resource_id"],
                "unit": s["unit"],
                "status": s["status"],
                "assigned_at": s.get("assigned_at"),
                "patient": patient_info,
            })
        result[unit] = unit_beds

    return result


@app.get("/api/queue")
def get_queue() -> list[dict[str, Any]]:
    """Retrieve waiting patients sorted strictly by agent priority."""
    now_ts = datetime.now().timestamp()
    patients = db.get_waiting_patients()
    enriched = []

    for p in patients:
        sev = p["severity"]
        target = SLA_TARGETS_MINUTES.get(sev, 60.0)
        elapsed_min = max(0.0, (now_ts - p["arrival_timestamp"]) / 60.0)

        sla_status = "NORMAL"
        if elapsed_min > target:
            sla_status = "BREACHED"
        elif elapsed_min > (target * 0.7):
            sla_status = "WARNING"

        enriched.append({
            "patient_id": p["patient_id"],
            "name": p["name"],
            "age": p["age"],
            "severity": sev,
            "triage_priority": p.get("triage_priority", sev),
            "chief_complaint": p["chief_complaint"],
            "primary_destination": p.get("primary_destination") or "Pending",
            "secondary_destination": p.get("secondary_destination") or "EXIT",
            "arrival_time": p["arrival_time"],
            "elapsed_wait_minutes": round(elapsed_min, 1),
            "target_sla_minutes": target,
            "sla_status": sla_status,
        })

    return enriched


@app.post("/api/register")
def register_patient(req: PatientRegisterRequest) -> dict[str, Any]:
    """Register a new patient and execute the 3-stage agent pipeline."""
    try:
        outcome = pipeline.register_and_process({
            "name": req.name,
            "age": req.age,
            "chief_complaint": req.chief_complaint,
            "severity": req.severity,
        })
        return {"success": True, "outcome": outcome}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/transfer")
def transfer_patient(req: TransferRequest) -> dict[str, Any]:
    """Transfer patient from primary room to downstream unit, auto-admitting next in line."""
    try:
        result = pipeline.transfer_to_secondary(
            patient_id=req.patient_id,
            from_resource_id=req.from_resource_id,
            to_unit=req.to_unit,
        )
        if not result.get("new_resource_id"):
            raise HTTPException(
                status_code=400,
                detail=f"L'unité {req.to_unit} est saturée ! Impossible de transférer pour le moment.",
            )
        return {"success": True, "result": result}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/discharge")
def discharge_patient(req: DischargeRequest) -> dict[str, Any]:
    """Discharge occupant and auto-admit next waiting patient."""
    try:
        result = pipeline.manual_override_discharge(req.resource_id)
        return {"success": True, "result": result}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/seed")
def seed_demo_patients() -> dict[str, Any]:
    """Inject realistic emergency demo patients across all clinical units and the queue."""
    sample_patients = [
        {"name": "Robert Martin", "age": 72, "chief_complaint": "Choc cardiogénique avec détresse hémodynamique", "severity": 1},
        {"name": "Claire Bernard", "age": 55, "chief_complaint": "Suspicion AVC ischémique avec déficit moteur", "severity": 2},
        {"name": "Mohamed Benali", "age": 34, "chief_complaint": "Traumatisme crânien léger avec céphalées", "severity": 3},
        {"name": "Sarah Petit", "age": 24, "chief_complaint": "Crise d'asthme aiguë modérée", "severity": 3},
        {"name": "Thomas Leroy", "age": 41, "chief_complaint": "Entorse sévère avec impotence fonctionnelle", "severity": 4},
        {"name": "Emma Roux", "age": 19, "chief_complaint": "Plaie superficielle à la main nécessitant suture", "severity": 5},
        {"name": "Lucas Moreau", "age": 63, "chief_complaint": "Douleur thoracique atypique sous surveillance", "severity": 3},
        {"name": "Nathalie Dubois", "age": 48, "chief_complaint": "Colique néphrétique hyperalgique", "severity": 3},
        {"name": "Antoine Girard", "age": 29, "chief_complaint": "Brûlure thermique 2nd degré avant-bras", "severity": 4},
    ]
    created = []
    for p in sample_patients:
        res = pipeline.register_and_process(p)
        created.append(res)

    # Downstream clinical transfers: patients having completed initial BOX evaluation
    # are transferred to secondary units (DESK for bilans, UHD for short-stay, USR for close monitoring).
    # Each transfer frees a BOX bed and automatically admits the next waiting patient!
    transferred_units = ["DESK", "UHD", "USR"]
    for target_unit in transferred_units:
        # Find a patient currently in BOX to transfer
        for res in created:
            pid = res["patient_id"]
            pat = db.get_patient(pid)
            if pat and pat.get("allocated_resource_id", "").startswith("BOX"):
                pipeline.transfer_to_secondary(pid, pat["allocated_resource_id"], target_unit)
                break

    return {"success": True, "count": len(created), "patients": created}


@app.get("/api/decisions")
def get_decisions(limit: int = 50) -> list[dict[str, Any]]:
    """Retrieve decision audit log with clinical justifications."""
    return db.get_recent_decisions(limit=limit)


@app.post("/api/clear")
def clear_all() -> dict[str, Any]:
    """Reset the entire board: delete all patients, decision logs, and free all beds."""
    try:
        result = db.clear_all_data()
        return {
            "success": True,
            "message": "Tableau de bord réinitialisé avec succès.",
            "deleted_patients": result["deleted_patients"],
            "deleted_decisions": result["deleted_decisions"],
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
