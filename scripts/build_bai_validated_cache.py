import json
from pathlib import Path

log_path = Path('results/llm_triage_logs.jsonl')
out_path = Path('results/bai_validated_cache.jsonl')

if not log_path.exists():
    print('No log file found at', log_path)
    raise SystemExit(1)

out_path.parent.mkdir(parents=True, exist_ok=True)

count = 0

with open(log_path, 'r', encoding='utf-8') as f_in, open(out_path, 'w', encoding='utf-8') as f_out:
    for line in f_in:
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except Exception:
            continue
        model = (entry.get('model') or '').lower()
        if 'deepseek' in model or 'b.ai' in model or 'bai' in model:
            resp = entry.get('response')
            if isinstance(resp, dict):
                keys = set(resp.keys())
                if keys == {'priority', 'reasoning'}:
                    pr = resp.get('priority')
                    reasoning = resp.get('reasoning')
                    if isinstance(pr, int) and 1 <= pr <= 5 and isinstance(reasoning, str) and reasoning.strip():
                        f_out.write(json.dumps(entry, ensure_ascii=False) + '\n')
                        count += 1

print(f'Wrote {count} validated B.AI entries to {out_path}')
