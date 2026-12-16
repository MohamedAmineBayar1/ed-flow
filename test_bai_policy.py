# Test script for BAI triage policy
# Ensure you have set BAI_API_KEY in your .env file before running.

from src.agents.llm_triage_agent import LLMTriagePolicy_BAI
from src.simulation.ed_simulation import Patient, EDState

# Create a simple patient and ED state snapshot
patient = Patient(patient_id=1, arrival_time=0.0, severity=3)
# Minimal EDState instance (needs required fields)
ed_state = EDState(
    current_queue_length=2,
    ed_beds_occupied=0,
    doctors_occupied=0,
    imaging_slots_occupied=0,
    admission_beds_occupied=0,
    time_of_day=0.0,
    inscription_desks_occupied=0,
    payment_desks_occupied=0,
    sauv_beds_occupied=0,
    desk_beds_occupied=0,
    uhd_beds_occupied=0,
    usr_beds_occupied=0,
)

policy = LLMTriagePolicy_BAI()
priority = policy.assign_priority(patient, ed_state)
print("Assigned priority (BAI):", priority)
