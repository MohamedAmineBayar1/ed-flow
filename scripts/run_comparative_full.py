import csv
import json
from pathlib import Path
import sys

PROJECT_SRC = Path(__file__).resolve().parent.parent / 'src'
if str(PROJECT_SRC) not in sys.path:
    sys.path.insert(0, str(PROJECT_SRC))

from simulation.scenarios import STABLE_SURGE
from simulation.ed_simulation import run_ed_simulation, SimulationConfig
from agents.triage_agent import StaticTriagePolicy, RuleBasedAdaptiveTriagePolicy
from agents.llm_triage_agent import LLMTriagePolicy, LLMTriagePolicy_BAI

# Files
bai_cache = Path('results/bai_validated_cache.jsonl')
gemini_cache = Path('results/gemini_validated_cache.jsonl')
out_csv = Path('results/comparison_summary.csv')

# Ensure caches exist
for p in (bai_cache, gemini_cache):
    if not p.exists():
        print('Missing cache:', p)
        raise SystemExit(1)

# Shared config: use STABLE_SURGE with fixed seed and full-day run
base_config: SimulationConfig = STABLE_SURGE
# Construct a new SimulationConfig instance from the base scenario with desired overrides
config = SimulationConfig(**{**base_config.__dict__, 'run_length': 1440.0, 'seed': 7})

policies = []
policies.append(('Static', StaticTriagePolicy()))
policies.append(('RuleBasedAdaptive', RuleBasedAdaptiveTriagePolicy()))
# Gemini LLM in replay mode from validated Gemini cache
policies.append(('LLM_Gemini_Replay', LLMTriagePolicy(api_key=None, model_name='gemini-3.6-flash', load_cache_from_file=True, replay_cache_path=str(gemini_cache))))
# B.AI LLM in replay mode from validated B.AI cache
policies.append(('LLM_BAI_Replay', LLMTriagePolicy_BAI(api_key=None, model_name='deepseek-v4-flash', load_cache_from_file=True, replay_cache_path=str(bai_cache))))

rows = []

for name, policy in policies:
    print(f'Running simulation for policy: {name}')
    # Reset RNG with same seed per policy
    rng = None
    # Run simulation
    result = run_ed_simulation(config=config, triage_policy=policy)

    summary = result.summary
    mean_los = summary.get('mean_length_of_stay', 0.0)

    # Compute mean boarding time: for patients with box_end_time and a subsequent desk/uhd/usr start
    boarding_times = []
    for p in result.patients:
        if p.box_end_time and p.box_end_time > 0:
            starts = []
            if p.desk_start_time:
                starts.append(p.desk_start_time)
            if p.uhd_start_time:
                starts.append(p.uhd_start_time)
            if p.usr_start_time:
                starts.append(p.usr_start_time)
            if starts:
                boarding = min(starts) - p.box_end_time
                if boarding >= 0:
                    boarding_times.append(boarding)
    mean_boarding = sum(boarding_times) / len(boarding_times) if boarding_times else 0.0

    # SLA compliance by gravity code
    compliance_by_sev = summary.get('delay_compliance_by_severity', {1:0,2:0,3:0,4:0,5:0})

    # Cache hit rate if available
    cache_hit_rate = None
    fallback_count = getattr(policy, 'fallback_count', None)
    if hasattr(policy, 'get_cache_stats'):
        stats = policy.get_cache_stats()
        cache_hit_rate = stats.get('hit_rate_percentage', 0.0)
    else:
        cache_hit_rate = ''

    row = {
        'policy': name,
        'mean_length_of_stay': mean_los,
        'mean_boarding_time': mean_boarding,
        'cache_hit_rate': cache_hit_rate,
        'fallback_count': fallback_count,
        'sla_code_1': compliance_by_sev.get(1, 0.0),
        'sla_code_2': compliance_by_sev.get(2, 0.0),
        'sla_code_3': compliance_by_sev.get(3, 0.0),
        'sla_code_4': compliance_by_sev.get(4, 0.0),
        'sla_code_5': compliance_by_sev.get(5, 0.0),
    }
    rows.append(row)

# Write CSV
out_csv.parent.mkdir(exist_ok=True)
with open(out_csv, 'w', newline='', encoding='utf-8') as csvfile:
    fieldnames = ['policy','mean_length_of_stay','mean_boarding_time','cache_hit_rate','fallback_count','sla_code_1','sla_code_2','sla_code_3','sla_code_4','sla_code_5']
    writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
    writer.writeheader()
    for r in rows:
        writer.writerow(r)

print('Comparative run complete. Results written to', out_csv)
