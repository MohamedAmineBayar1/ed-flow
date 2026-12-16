import sys
from pathlib import Path

# Add src to python path
PROJECT_SRC = Path(__file__).resolve().parent / "src"
if str(PROJECT_SRC) not in sys.path:
    sys.path.insert(0, str(PROJECT_SRC))

from simulation.ed_simulation import run_ed_simulation, SimulationConfig
from agents.llm_triage_agent import LLMTriagePolicy

# 1. Initialize the LLM Policy
llm_policy = LLMTriagePolicy()

# 2. Use a short 2-hour simulation config to keep API calls low
config = SimulationConfig(
    run_length=120.0, 
    morning_arrival_rate_per_hour=4.0,
    evening_arrival_rate_per_hour=4.0,
    seed=42
)

print("Starting simulation with LLM Triage Agent...")
result = run_ed_simulation(config=config, triage_policy=llm_policy)

print("\nSimulation Finished!")
print(f"Total Patients Completed: {int(result.summary['patients_completed'])}")
print(f"Mean Length of Stay: {result.summary['mean_length_of_stay']:.2f} minutes")
print(f"LLM Fallback Count: {llm_policy.fallback_count} (calls that went to rule-based)")
