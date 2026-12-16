"""CLI utility to view real-time agent decisions and patient logs from the terminal."""

from __future__ import annotations

import sys
from pathlib import Path

# Set stdout to UTF-8 if supported or safe
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

PROJECT_SRC = Path(__file__).resolve().parents[1] / "src"
if str(PROJECT_SRC) not in sys.path:
    sys.path.insert(0, str(PROJECT_SRC))

from live.db_access import default_db


def main():
    decisions = default_db.get_recent_decisions(limit=25)
    if not decisions:
        print("\n[INFO] No agent decisions logged yet in the live database.")
        print("Register a patient or click 'Seed Demo Patients' in the dashboard first!\n")
        return

    print("\n" + "=" * 90)
    print("EMERGENCY DEPARTMENT - REAL-TIME AGENT DECISION AUDIT TRAIL")
    print("=" * 90)
    print(f"{'TIME':<20} | {'PATIENT':<22} | {'TYPE':<12} | {'DECISION':<20} | {'SOURCE':<10}")
    print("-" * 90)
    for d in reversed(decisions):
        p_info = f"#{d['patient_id']} {d.get('patient_name') or ''}"
        d_type = d["decision_type"].upper()
        d_val = str(d["decision_value"])
        source = str(d["source"])
        ts = str(d["timestamp"])
        print(f"{ts:<20} | {p_info[:20]:<22} | {d_type:<12} | {d_val[:18]:<20} | {source:<10}")
        if d.get("reasoning"):
            print(f"   |-> Rationale: {d['reasoning']}")
    print("=" * 90 + "\n")


if __name__ == "__main__":
    main()
