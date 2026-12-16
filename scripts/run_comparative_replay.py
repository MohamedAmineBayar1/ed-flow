import json
from pathlib import Path
import sys

PROJECT_SRC = Path(__file__).resolve().parent.parent / 'src'
if str(PROJECT_SRC) not in sys.path:
    sys.path.insert(0, str(PROJECT_SRC))

from simulation.ed_simulation import run_ed_simulation, SimulationConfig
from agents.llm_triage_agent import LLMTriagePolicy, LLMTriagePolicy_BAI

# Paths
bai_cache = Path('results/bai_validated_cache.jsonl')
gemini_cache = Path('results/gemini_validated_cache.jsonl')

for p in (bai_cache, gemini_cache):
    if not p.exists():
        print('Missing cache:', p)
        raise SystemExit(1)

# Short simulation config for comparative replay
config = SimulationConfig(run_length=60.0, morning_arrival_rate_per_hour=8.0, evening_arrival_rate_per_hour=8.0, seed=2026)

results = {}

# BAI replay
policy_bai = LLMTriagePolicy_BAI(api_key=None, model_name='deepseek-v4-flash', load_cache_from_file=True, replay_cache_path=str(bai_cache))
print('Loaded B.AI cache entries:', len(policy_bai.cache))
run_bai = run_ed_simulation(config=config, triage_policy=policy_bai)
results['bai'] = {
    'cache_loaded': len(policy_bai.cache),
    'fallback_count': policy_bai.fallback_count,
    'bai_calls': policy_bai.bai_calls,
    'bai_validated': policy_bai.bai_validated,
    'bai_failed': policy_bai.bai_failed,
}

# Gemini replay
policy_gemini = LLMTriagePolicy(api_key=None, model_name='gemini-3.6-flash', load_cache_from_file=True, replay_cache_path=str(gemini_cache))
print('Loaded Gemini cache entries:', len(policy_gemini.cache))
run_gemini = run_ed_simulation(config=config, triage_policy=policy_gemini)
results['gemini'] = {
    'cache_loaded': len(policy_gemini.cache),
    'fallback_count': policy_gemini.fallback_count,
}

# Save comparative summary
Path('results').mkdir(exist_ok=True)
with open('results/bai_vs_gemini_replay.json', 'w', encoding='utf-8') as f:
    json.dump(results, f, ensure_ascii=False, indent=2)

print('\nComparative replay finished. Summary written to results/bai_vs_gemini_replay.json')
print(json.dumps(results, indent=2))
