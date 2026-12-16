import os
import json
from pathlib import Path
import sys

PROJECT_SRC = Path(__file__).resolve().parent.parent / "src"
if str(PROJECT_SRC) not in sys.path:
    sys.path.insert(0, str(PROJECT_SRC))

from simulation.ed_simulation import run_ed_simulation, SimulationConfig
from agents.llm_triage_agent import LLMTriagePolicy_BAI

# Use replay-only mode with validated B.AI cache
replay_cache = Path('results/bai_validated_cache.jsonl')
if not replay_cache.exists():
    print('Validated B.AI cache not found at', replay_cache)
    raise SystemExit(1)

# Build policy in replay mode (no external API calls)
policy = LLMTriagePolicy_BAI(api_key=None, model_name='deepseek-v4-flash', load_cache_from_file=True, replay_cache_path=str(replay_cache))

# Simulation config: short run to exercise many cached decisions
config = SimulationConfig(run_length=60.0, morning_arrival_rate_per_hour=10.0, evening_arrival_rate_per_hour=10.0, seed=123)

print('Starting replay using validated B.AI cache...')
result = run_ed_simulation(config=config, triage_policy=policy)
print('Replay finished.')

# Report cache size and some stats
cache_size = len(policy.cache)
print(f'Replay cache entries loaded: {cache_size}')
print(f'Fallback count during replay: {policy.fallback_count}')

# Show 2 sample cached decisions
samples = list(policy.cache.items())[:2]
print('\nSample cache entries:')
for key, resp in samples:
    print('key=', key, '->', resp)

# Save replay summary
summary = {
    'replay_cache_loaded': cache_size,
    'fallback_count': policy.fallback_count,
}
Path('results').mkdir(exist_ok=True)
with open('results/bai_replay_validated_summary.json', 'w', encoding='utf-8') as f:
    json.dump(summary, f, ensure_ascii=False, indent=2)

print('\nSummary written to results/bai_replay_validated_summary.json')
