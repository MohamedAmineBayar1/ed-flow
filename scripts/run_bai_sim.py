import os
import json
from pathlib import Path
import time
import sys

PROJECT_SRC = Path(__file__).resolve().parent.parent / "src"
if str(PROJECT_SRC) not in sys.path:
    sys.path.insert(0, str(PROJECT_SRC))

from simulation.ed_simulation import run_ed_simulation, SimulationConfig
from agents.llm_triage_agent import LLMTriagePolicy_BAI

# Load BAI API key from environment
api_key = os.getenv("BAI_API_KEY")
if not api_key:
    print("BAI_API_KEY not set in environment; aborting.")
    raise SystemExit(1)

# Count existing deepseek entries in log
log_path = Path("results/llm_triage_logs.jsonl")
existing = 0
if log_path.exists():
    for line in log_path.read_text(encoding="utf-8").splitlines():
        try:
            entry = json.loads(line)
            if "deepseek" in str(entry.get("model", "")).lower():
                existing += 1
        except Exception:
            continue

# Build policy
policy = LLMTriagePolicy_BAI(api_key=api_key, model_name="deepseek-v4-flash", load_cache_from_file=False)

# Simulation config tuned to produce a moderate number of patients
# Smaller simulation for faster feedback while still exercising many triage decisions
config = SimulationConfig(run_length=120.0, morning_arrival_rate_per_hour=6.0, evening_arrival_rate_per_hour=6.0, seed=42)

print("Starting BAI-backed simulation... this may take some time depending on API latency.")
result = run_ed_simulation(config=config, triage_policy=policy)
print("Simulation finished.")

# Count new deepseek log entries
new = 0
entries = []
if log_path.exists():
    for line in log_path.read_text(encoding="utf-8").splitlines():
        try:
            entry = json.loads(line)
            if "deepseek" in str(entry.get("model", "")).lower():
                entries.append(entry)
        except Exception:
            continue
    new = len(entries) - existing

print(f"Total new B.AI entries logged: {new}")
print(f"BAI call attempts: {policy.bai_calls}")
print(f"BAI validated (accepted): {policy.bai_validated}")
print(f"BAI failed validation / errors (fell back): {policy.bai_failed}")

# Show one or two sample validated log entries (latest)
validated_entries = [e for e in entries if isinstance(e.get("response"), dict) and set(e["response"].keys()) >= {"priority","reasoning"}]
print("\nSample validated entries:")
for sample in validated_entries[-2:]:
    print(json.dumps(sample, indent=2, ensure_ascii=False))

# If no validated entries, show recent raw entries for inspection
if not validated_entries:
    print("No validated entries found; showing last two B.AI raw entries:")
    for sample in entries[-2:]:
        print(json.dumps(sample, indent=2, ensure_ascii=False))

# Save summary
summary = {
    "new_logged": new,
    "bai_calls": policy.bai_calls,
    "bai_validated": policy.bai_validated,
    "bai_failed": policy.bai_failed,
}
Path("results").mkdir(exist_ok=True)
with open("results/bai_sim_summary.json", "w", encoding="utf-8") as f:
    json.dump(summary, f, ensure_ascii=False, indent=2)

print("Summary written to results/bai_sim_summary.json")
