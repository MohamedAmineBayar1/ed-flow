from pathlib import Path
import sys
PROJECT_SRC = Path(__file__).resolve().parent.parent / 'src'
if str(PROJECT_SRC) not in sys.path:
    sys.path.insert(0, str(PROJECT_SRC))

from simulation.scenarios import STABLE_SURGE
from agents.triage_agent import RuleBasedAdaptiveTriagePolicy
from simulation.ed_simulation import run_ed_simulation, SimulationConfig

# Short run: 3 hours
base = STABLE_SURGE
config = SimulationConfig(**{**base.__dict__, 'run_length': 180.0, 'seed': 42})

policy = RuleBasedAdaptiveTriagePolicy(
    ed_bed_capacity=config.ed_bed_capacity,
    doctor_capacity=config.doctor_capacity,
    imaging_slot_capacity=config.imaging_slot_capacity,
    admission_bed_capacity=config.admission_bed_capacity,
    sauv_capacity=4,
    desk_capacity=10,
    uhd_capacity=6,
    usr_capacity=5,
)

print('Starting debug run: STABLE_SURGE, RuleBasedAdaptive, 3h')
result = run_ed_simulation(config=config, triage_policy=policy)
print('Simulation finished. Patients:', len(result.patients))

# Print a few patient outcomes
for p in result.patients[:5]:
    print(f'Patient {p.patient_id}: severity={p.severity}, triage_priority={p.triage_priority}, time_to_first_med_contact={p.time_to_first_medical_contact:.1f}')

print('Done')
