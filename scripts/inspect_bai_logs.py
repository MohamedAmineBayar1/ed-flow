import json
from pathlib import Path

log_path = Path('results/llm_triage_logs.jsonl')
if not log_path.exists():
    print('No log file found')
    raise SystemExit(1)

total = 0
validated = 0
invalid = 0
validated_samples = []
invalid_samples = []

for line in log_path.read_text(encoding='utf-8').splitlines():
    if not line.strip():
        continue
    try:
        entry = json.loads(line)
    except Exception:
        continue
    model = str(entry.get('model','')).lower()
    if 'deepseek' in model or 'b.ai' in model or 'bai' in model:
        total += 1
        resp = entry.get('response')
        if isinstance(resp, dict):
            keys = set(resp.keys())
            if keys == {'priority','reasoning'} and isinstance(resp.get('priority'), int) and isinstance(resp.get('reasoning'), str) and resp.get('reasoning').strip():
                validated += 1
                if len(validated_samples) < 2:
                    validated_samples.append(entry)
            else:
                invalid += 1
                if len(invalid_samples) < 2:
                    invalid_samples.append(entry)
        else:
            invalid += 1
            if len(invalid_samples) < 2:
                invalid_samples.append(entry)

print(f"Total B.AI entries: {total}")
print(f"Validated (exact schema): {validated}")
print(f"Invalid/malformed: {invalid}")

print('\nSample validated entries:')
for s in validated_samples:
    print(json.dumps(s, indent=2, ensure_ascii=False))

print('\nSample invalid entries:')
for s in invalid_samples:
    print(json.dumps(s, indent=2, ensure_ascii=False))
