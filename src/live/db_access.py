"""Data access layer for live ED operations using SQLite.

Handles patient records, resource statuses, and audit logging with strict
transactional isolation (BEGIN IMMEDIATE) to prevent concurrent assignment race conditions.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Any

# Default unit capacities matching ED configuration
DEFAULT_UNIT_CAPACITIES: dict[str, int] = {
    "SAUV": 4,
    "BOX": 4,
    "DESK": 10,
    "UHD": 6,
    "USR": 5,
}

SCHEMA_PATIENTS = """
CREATE TABLE IF NOT EXISTS patients (
    patient_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    age INTEGER NOT NULL,
    chief_complaint TEXT NOT NULL,
    severity INTEGER NOT NULL CHECK (severity BETWEEN 1 AND 5),
    arrival_time TEXT NOT NULL,
    arrival_timestamp REAL NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('WAITING', 'IN_TREATMENT', 'DISCHARGED')),
    triage_priority INTEGER,
    primary_destination TEXT,
    secondary_destination TEXT,
    allocated_unit TEXT,
    allocated_resource_id TEXT,
    assignment_time TEXT,
    discharge_time TEXT
);

CREATE TABLE IF NOT EXISTS decision_logs (
    log_id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient_id INTEGER NOT NULL,
    timestamp TEXT NOT NULL,
    decision_type TEXT NOT NULL,
    decision_value TEXT NOT NULL,
    source TEXT NOT NULL,
    reasoning TEXT,
    state_snapshot TEXT,
    FOREIGN KEY(patient_id) REFERENCES patients(patient_id)
);

CREATE INDEX IF NOT EXISTS idx_patients_status ON patients(status);
CREATE INDEX IF NOT EXISTS idx_patients_priority ON patients(triage_priority, arrival_timestamp);
"""

SCHEMA_RESOURCES = """
CREATE TABLE IF NOT EXISTS resources (
    resource_id TEXT PRIMARY KEY,
    unit TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('AVAILABLE', 'OCCUPIED', 'MAINTENANCE')),
    current_patient_id INTEGER,
    assigned_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_resources_unit_status ON resources(unit, status);
"""


class DatabaseManager:
    """Manages SQLite connections and queries for patients and resources."""

    def __init__(
        self,
        patients_db_path: str = "data/patients.db",
        resources_db_path: str = "data/resources.db",
        init_schema: bool = True,
    ) -> None:
        self.patients_db_path = patients_db_path
        self.resources_db_path = resources_db_path

        # If file paths, ensure parent directories exist
        if patients_db_path != ":memory:" and not patients_db_path.startswith("file:"):
            Path(patients_db_path).parent.mkdir(parents=True, exist_ok=True)
        if resources_db_path != ":memory:" and not resources_db_path.startswith("file:"):
            Path(resources_db_path).parent.mkdir(parents=True, exist_ok=True)

        # In-memory single connection cache if testing in memory
        self._single_conn: sqlite3.Connection | None = None
        if patients_db_path == ":memory:" and resources_db_path == ":memory:":
            self._single_conn = sqlite3.connect(":memory:", check_same_thread=False)
            self._single_conn.row_factory = sqlite3.Row

        if init_schema:
            self.init_databases()

    def get_patients_conn(self) -> sqlite3.Connection:
        """Return a connection for the patients database."""
        if self._single_conn is not None:
            return self._single_conn
        conn = sqlite3.connect(self.patients_db_path, timeout=10.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def get_resources_conn(self) -> sqlite3.Connection:
        """Return a connection for the resources database."""
        if self._single_conn is not None:
            return self._single_conn
        conn = sqlite3.connect(self.resources_db_path, timeout=10.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def init_databases(self) -> None:
        """Create tables and seed initial resources if empty."""
        p_conn = self.get_patients_conn()
        try:
            p_conn.executescript(SCHEMA_PATIENTS)
            p_conn.commit()
        finally:
            if self._single_conn is None:
                p_conn.close()

        r_conn = self.get_resources_conn()
        try:
            r_conn.executescript(SCHEMA_RESOURCES)
            r_conn.commit()

            # Seed default resources if table is empty
            cursor = r_conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM resources")
            count = cursor.fetchone()[0]
            if count == 0:
                for unit, cap in DEFAULT_UNIT_CAPACITIES.items():
                    for i in range(1, cap + 1):
                        res_id = f"{unit}-{i}"
                        cursor.execute(
                            "INSERT INTO resources (resource_id, unit, status) VALUES (?, ?, 'AVAILABLE')",
                            (res_id, unit),
                        )
                r_conn.commit()
        finally:
            if self._single_conn is None:
                r_conn.close()

    # -------------------------------------------------------------------
    # Patient operations
    # -------------------------------------------------------------------

    def insert_patient(
        self,
        name: str,
        age: int,
        chief_complaint: str,
        severity: int,
        arrival_time: str | None = None,
        arrival_timestamp: float | None = None,
    ) -> int:
        """Insert a newly registered patient into the database.
        
        Returns the generated patient_id.
        """
        now = datetime.now()
        arr_time_str = arrival_time or now.strftime("%Y-%m-%d %H:%M:%S")
        arr_ts = arrival_timestamp if arrival_timestamp is not None else now.timestamp()

        conn = self.get_patients_conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cursor = conn.cursor()
            cursor.execute(
                """
                INSERT INTO patients (
                    name, age, chief_complaint, severity, arrival_time,
                    arrival_timestamp, status
                ) VALUES (?, ?, ?, ?, ?, ?, 'WAITING')
                """,
                (name, age, chief_complaint, severity, arr_time_str, arr_ts),
            )
            patient_id = cursor.lastrowid
            conn.commit()
            return patient_id
        except Exception:
            conn.rollback()
            raise
        finally:
            if self._single_conn is None:
                conn.close()

    def get_patient(self, patient_id: int) -> dict[str, Any] | None:
        """Retrieve patient record by ID."""
        conn = self.get_patients_conn()
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM patients WHERE patient_id = ?", (patient_id,))
            row = cursor.fetchone()
            return dict(row) if row else None
        finally:
            if self._single_conn is None:
                conn.close()

    def update_patient_status(
        self,
        patient_id: int,
        status: str,
        discharge_time: str | None = None,
    ) -> None:
        """Update patient status ('WAITING', 'IN_TREATMENT', 'DISCHARGED')."""
        conn = self.get_patients_conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            if status == "DISCHARGED":
                d_time = discharge_time or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                conn.execute(
                    """
                    UPDATE patients
                    SET status = ?, discharge_time = ?
                    WHERE patient_id = ?
                    """,
                    (status, d_time, patient_id),
                )
            else:
                conn.execute(
                    "UPDATE patients SET status = ? WHERE patient_id = ?",
                    (status, patient_id),
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            if self._single_conn is None:
                conn.close()

    def update_patient_triage(
        self,
        patient_id: int,
        triage_priority: int,
        primary_destination: str,
        secondary_destination: str = "EXIT",
        allocated_unit: str | None = None,
        allocated_resource_id: str | None = None,
        status: str | None = None,
    ) -> None:
        """Update triage and routing fields for a patient."""
        conn = self.get_patients_conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            fields = [
                "triage_priority = ?",
                "primary_destination = ?",
                "secondary_destination = ?",
            ]
            params: list[Any] = [triage_priority, primary_destination, secondary_destination]

            if allocated_unit is not None:
                fields.append("allocated_unit = ?")
                params.append(allocated_unit)
            if allocated_resource_id is not None:
                fields.append("allocated_resource_id = ?")
                params.append(allocated_resource_id)
                fields.append("assignment_time = ?")
                params.append(datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            if status is not None:
                fields.append("status = ?")
                params.append(status)

            params.append(patient_id)
            query = f"UPDATE patients SET {', '.join(fields)} WHERE patient_id = ?"
            conn.execute(query, params)
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            if self._single_conn is None:
                conn.close()

    def get_waiting_patients(self) -> list[dict[str, Any]]:
        """Return all patients currently waiting, sorted by priority (1=highest) then arrival time."""
        conn = self.get_patients_conn()
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT * FROM patients
                WHERE status = 'WAITING'
                ORDER BY 
                    CASE WHEN triage_priority IS NULL THEN 99 ELSE triage_priority END ASC,
                    arrival_timestamp ASC
                """
            )
            return [dict(r) for r in cursor.fetchall()]
        finally:
            if self._single_conn is None:
                conn.close()

    def get_all_active_patients(self) -> list[dict[str, Any]]:
        """Return all active patients (WAITING or IN_TREATMENT)."""
        conn = self.get_patients_conn()
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT * FROM patients
                WHERE status IN ('WAITING', 'IN_TREATMENT')
                ORDER BY arrival_timestamp ASC
                """
            )
            return [dict(r) for r in cursor.fetchall()]
        finally:
            if self._single_conn is None:
                conn.close()

    # -------------------------------------------------------------------
    # Resource operations
    # -------------------------------------------------------------------

    def get_resource_occupancy(self) -> dict[str, dict[str, int]]:
        """Return current occupancy and capacity per unit.
        
        Computed dynamically from the resources table:
        {'SAUV': {'occupied': 1, 'total': 4, 'available': 3}, ...}
        """
        conn = self.get_resources_conn()
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT 
                    unit,
                    COUNT(*) as total,
                    SUM(CASE WHEN status = 'OCCUPIED' THEN 1 ELSE 0 END) as occupied
                FROM resources
                GROUP BY unit
                """
            )
            result: dict[str, dict[str, int]] = {}
            for row in cursor.fetchall():
                unit = row["unit"]
                total = row["total"]
                occupied = row["occupied"] or 0
                result[unit] = {
                    "occupied": occupied,
                    "total": total,
                    "available": max(0, total - occupied),
                }

            # Ensure all standard units are present even if not in DB
            for unit, cap in DEFAULT_UNIT_CAPACITIES.items():
                if unit not in result:
                    result[unit] = {"occupied": 0, "total": cap, "available": cap}
            return result
        finally:
            if self._single_conn is None:
                conn.close()

    def get_resources_by_unit(self, unit: str | None = None) -> list[dict[str, Any]]:
        """Return list of resource slots with occupant info."""
        r_conn = self.get_resources_conn()
        try:
            cursor = r_conn.cursor()
            if unit:
                cursor.execute(
                    "SELECT * FROM resources WHERE unit = ? ORDER BY resource_id",
                    (unit,),
                )
            else:
                cursor.execute("SELECT * FROM resources ORDER BY unit, resource_id")
            resources = [dict(r) for r in cursor.fetchall()]

            # Fetch patient details for occupied resources
            patient_ids = [r["current_patient_id"] for r in resources if r["current_patient_id"]]
            patient_map: dict[int, dict[str, Any]] = {}
            if patient_ids:
                p_conn = self.get_patients_conn()
                try:
                    p_cursor = p_conn.cursor()
                    placeholders = ",".join("?" for _ in patient_ids)
                    p_cursor.execute(
                        f"SELECT * FROM patients WHERE patient_id IN ({placeholders})",
                        patient_ids,
                    )
                    patient_map = {p["patient_id"]: dict(p) for p in p_cursor.fetchall()}
                finally:
                    if self._single_conn is None:
                        p_conn.close()

            for r in resources:
                pid = r.get("current_patient_id")
                r["patient"] = patient_map.get(pid) if pid else None

            return resources
        finally:
            if self._single_conn is None:
                r_conn.close()

    def assign_resource(
        self,
        patient_id: int,
        unit: str,
        resource_id: str | None = None,
    ) -> str | None:
        """Atomically assign a patient to an available resource slot in the unit.
        
        Uses BEGIN IMMEDIATE to prevent concurrent race conditions.
        Returns the assigned resource_id, or None if no slot is available.
        """
        r_conn = self.get_resources_conn()
        p_conn = self.get_patients_conn()

        assigned_id = None
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        try:
            # Transaction on resources table
            r_conn.execute("BEGIN IMMEDIATE")
            r_cursor = r_conn.cursor()

            if resource_id:
                r_cursor.execute(
                    "SELECT resource_id FROM resources WHERE resource_id = ? AND status = 'AVAILABLE'",
                    (resource_id,),
                )
            else:
                r_cursor.execute(
                    "SELECT resource_id FROM resources WHERE unit = ? AND status = 'AVAILABLE' ORDER BY resource_id LIMIT 1",
                    (unit,),
                )
            row = r_cursor.fetchone()
            if not row:
                r_conn.rollback()
                return None

            assigned_id = row["resource_id"]
            r_cursor.execute(
                """
                UPDATE resources
                SET status = 'OCCUPIED', current_patient_id = ?, assigned_at = ?
                WHERE resource_id = ?
                """,
                (patient_id, now_str, assigned_id),
            )
            r_conn.commit()

            # Transaction on patients table to link resource
            try:
                p_conn.execute("BEGIN IMMEDIATE")
                p_conn.execute(
                    """
                    UPDATE patients
                    SET status = 'IN_TREATMENT',
                        allocated_unit = ?,
                        allocated_resource_id = ?,
                        assignment_time = ?
                    WHERE patient_id = ?
                    """,
                    (unit, assigned_id, now_str, patient_id),
                )
                p_conn.commit()
            except Exception:
                p_conn.rollback()
                # Rollback resource assignment if patient update fails
                r_conn.execute("BEGIN IMMEDIATE")
                r_conn.execute(
                    "UPDATE resources SET status = 'AVAILABLE', current_patient_id = NULL, assigned_at = NULL WHERE resource_id = ?",
                    (assigned_id,),
                )
                r_conn.commit()
                raise

            return assigned_id
        except Exception:
            try:
                r_conn.rollback()
            except Exception:
                pass
            raise
        finally:
            if self._single_conn is None:
                r_conn.close()
                p_conn.close()

    def release_resource(
        self,
        resource_id: str,
        discharge_patient: bool = True,
    ) -> int | None:
        """Release an occupied resource slot and optionally discharge the occupant.
        
        Returns the patient_id that was occupying the resource, or None.
        """
        r_conn = self.get_resources_conn()
        p_conn = self.get_patients_conn()
        freed_patient_id = None
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        try:
            r_conn.execute("BEGIN IMMEDIATE")
            r_cursor = r_conn.cursor()
            r_cursor.execute(
                "SELECT current_patient_id FROM resources WHERE resource_id = ?",
                (resource_id,),
            )
            row = r_cursor.fetchone()
            if row and row["current_patient_id"]:
                freed_patient_id = row["current_patient_id"]

            r_cursor.execute(
                """
                UPDATE resources
                SET status = 'AVAILABLE', current_patient_id = NULL, assigned_at = NULL
                WHERE resource_id = ?
                """,
                (resource_id,),
            )
            r_conn.commit()

            if freed_patient_id and discharge_patient:
                p_conn.execute("BEGIN IMMEDIATE")
                p_conn.execute(
                    """
                    UPDATE patients
                    SET status = 'DISCHARGED', discharge_time = ?
                    WHERE patient_id = ?
                    """,
                    (now_str, freed_patient_id),
                )
                p_conn.commit()

            return freed_patient_id
        except Exception:
            try:
                r_conn.rollback()
            except Exception:
                pass
            try:
                p_conn.rollback()
            except Exception:
                pass
            raise
        finally:
            if self._single_conn is None:
                r_conn.close()
                p_conn.close()

    def auto_admit_next_waiting_patient(
        self,
        unit: str,
        resource_id: str,
    ) -> dict[str, Any] | None:
        """Find the highest-priority patient waiting for this unit and admit them to resource_id."""
        p_conn = self.get_patients_conn()
        r_conn = self.get_resources_conn()
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        try:
            p_conn.execute("BEGIN IMMEDIATE")
            p_cursor = p_conn.cursor()
            # Find next waiting patient for this unit, sorted by priority (1=highest), then arrival time
            p_cursor.execute(
                """
                SELECT * FROM patients
                WHERE status = 'WAITING' AND primary_destination = ?
                ORDER BY 
                    CASE WHEN triage_priority IS NULL THEN 99 ELSE triage_priority END ASC,
                    arrival_timestamp ASC
                LIMIT 1
                """,
                (unit,),
            )
            candidate = p_cursor.fetchone()
            if not candidate:
                p_conn.rollback()
                return None

            cand_pid = candidate["patient_id"]

            # Mark patient as IN_TREATMENT
            p_cursor.execute(
                """
                UPDATE patients
                SET status = 'IN_TREATMENT',
                    allocated_unit = ?,
                    allocated_resource_id = ?,
                    assignment_time = ?
                WHERE patient_id = ?
                """,
                (unit, resource_id, now_str, cand_pid),
            )
            p_conn.commit()

            # Mark resource as OCCUPIED
            r_conn.execute("BEGIN IMMEDIATE")
            r_conn.execute(
                """
                UPDATE resources
                SET status = 'OCCUPIED', current_patient_id = ?, assigned_at = ?
                WHERE resource_id = ?
                """,
                (cand_pid, now_str, resource_id),
            )
            r_conn.commit()

            return dict(candidate)
        except Exception:
            try:
                p_conn.rollback()
            except Exception:
                pass
            try:
                r_conn.rollback()
            except Exception:
                pass
            raise
        finally:
            if self._single_conn is None:
                p_conn.close()
                r_conn.close()

    def release_and_auto_admit(
        self,
        resource_id: str,
        discharge_patient: bool = True,
    ) -> tuple[int | None, dict[str, Any] | None]:
        """Release an occupied bed, and automatically admit the next waiting patient into it.
        
        Returns (freed_patient_id, auto_admitted_patient_dict or None).
        """
        # First get the unit of the resource
        r_conn = self.get_resources_conn()
        unit = None
        try:
            cursor = r_conn.cursor()
            cursor.execute("SELECT unit FROM resources WHERE resource_id = ?", (resource_id,))
            row = cursor.fetchone()
            if row:
                unit = row["unit"]
        finally:
            if self._single_conn is None:
                r_conn.close()

        freed_pid = self.release_resource(resource_id, discharge_patient=discharge_patient)
        admitted = None
        if unit:
            admitted = self.auto_admit_next_waiting_patient(unit, resource_id)

        return freed_pid, admitted

    def transfer_patient(
        self,
        patient_id: int,
        from_resource_id: str,
        to_unit: str,
    ) -> tuple[str | None, dict[str, Any] | None]:
        """Transfer patient from one bed (e.g. BOX-1) to a downstream unit (e.g. UHD-1).
        
        Automatically admits the top waiting patient into the freed from_resource_id.
        Returns (new_resource_id, auto_admitted_patient_dict).
        """
        # 1. Assign new slot in to_unit
        new_resource_id = self.assign_resource(patient_id, to_unit)
        if not new_resource_id:
            return None, None

        # 2. Release from_resource_id without discharging the transferred patient
        freed_pid, auto_admitted = self.release_and_auto_admit(
            from_resource_id, discharge_patient=False
        )

        return new_resource_id, auto_admitted

    # -------------------------------------------------------------------
    # Audit and Decision Logging
    # -------------------------------------------------------------------

    def log_decision(
        self,
        patient_id: int,
        decision_type: str,
        decision_value: str,
        source: str,
        reasoning: str = "",
        state_snapshot: dict[str, Any] | None = None,
    ) -> None:
        """Record an agent or manual operational decision in the audit log."""
        conn = self.get_patients_conn()
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        snapshot_str = json.dumps(state_snapshot) if state_snapshot else None

        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                INSERT INTO decision_logs (
                    patient_id, timestamp, decision_type, decision_value,
                    source, reasoning, state_snapshot
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    patient_id,
                    now_str,
                    decision_type,
                    decision_value,
                    source,
                    reasoning,
                    snapshot_str,
                ),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            if self._single_conn is None:
                conn.close()

    def get_recent_decisions(self, limit: int = 50) -> list[dict[str, Any]]:
        """Retrieve the most recent decisions across all patients."""
        conn = self.get_patients_conn()
        try:
            cursor = conn.cursor()
            cursor.execute(
                """
                SELECT d.*, p.name as patient_name, p.severity as patient_severity
                FROM decision_logs d
                LEFT JOIN patients p ON d.patient_id = p.patient_id
                ORDER BY d.log_id DESC
                LIMIT ?
                """,
                (limit,),
            )
            return [dict(r) for r in cursor.fetchall()]
        finally:
            if self._single_conn is None:
                conn.close()

    def clear_all_data(self) -> dict[str, int]:
        """Wipe all patients, decision logs, and reset all beds to AVAILABLE.

        Returns counts of deleted rows for confirmation.
        """
        # Clear patient-side tables
        p_conn = self.get_patients_conn()
        deleted_decisions = 0
        deleted_patients = 0
        try:
            cursor = p_conn.cursor()
            cursor.execute("DELETE FROM decision_logs")
            deleted_decisions = cursor.rowcount
            cursor.execute("DELETE FROM patients")
            deleted_patients = cursor.rowcount
            # Reset auto-increment counters
            cursor.execute(
                "DELETE FROM sqlite_sequence WHERE name IN ('patients', 'decision_logs')"
            )
            p_conn.commit()
        finally:
            if self._single_conn is None:
                p_conn.close()

        # Reset all resources to AVAILABLE
        r_conn = self.get_resources_conn()
        try:
            cursor = r_conn.cursor()
            cursor.execute(
                "UPDATE resources SET status='AVAILABLE', current_patient_id=NULL, assigned_at=NULL"
            )
            r_conn.commit()
        finally:
            if self._single_conn is None:
                r_conn.close()

        return {
            "deleted_patients": deleted_patients,
            "deleted_decisions": deleted_decisions,
        }


# Default singleton instance pointing to data/ directory
default_db = DatabaseManager()
