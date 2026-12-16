import os
import json
import time

from pathlib import Path
import requests

BAI_API_KEY = os.getenv("BAI_API_KEY")
if not BAI_API_KEY:
    print("BAI_API_KEY not set in environment — aborting test.")
    raise SystemExit(1)

endpoint = "https://api.b.ai/v1/chat/completions"
headers = {
    "Authorization": f"Bearer {BAI_API_KEY}",
    "Content-Type": "application/json",
}

# Minimal prompt matching the dashboard's prompt shape — keep variables static for test
base_prompt = (
    "Emergency Department Triage Assessment Scenario:\n"
    "- Patient Severity/Gravity Code: 3 (1=Réanimation, 5=Non urgent)\n"
    "- Target Medical Contact SLA: 30.0 minutes\n"
    "- Elapsed time since patient arrival: 30.8 minutes\n"
    "Current ED Congestion Snapshot:\n"
    "- Triage & Box Queue Backlog Range: 0\n"
    "- SAUV Bed Occupancy: 0%\n"
    "- Doctor Box Occupancy: 0%\n"
    "- DESK Bed Occupancy: 0%\n"
    "- UHD Bed Occupancy: 0%\n"
    "- USR Bed Occupancy: 0%\n\n"
    "Task: Assign a triage queue priority score (integer from 1 to 5, where 1 is the highest priority).\n"
    "Under normal conditions, the priority should match the patient's gravity code (3).\n"
    "If the ED is highly congested and the patient is at risk of breaching their SLA target (30.0 min), "
    "you may escalate their priority (assign a lower integer value) to ensure they are seen sooner.\n"
    "Do NOT assign a priority value larger (lower priority) than the clinical gravity code 3.\n"
    "Provide your response in JSON format matching the schema.\n"
    "Respond with ONLY a valid JSON object containing exactly these two keys: 'priority' (an integer from 1-5) and 'reasoning' (a brief string explaining your decision). "
    "Do not include any other keys such as priority_score. Do not include any text outside the JSON object."
)

payload = {
    "model": "deepseek-v4-flash",
    "messages": [{"role": "user", "content": base_prompt}],
    "temperature": 0.0,
    "stream": False,
    "response_format": {"type": "json_object"},
}

results = []
for i in range(5):
    try:
        print(f"Starting call {i+1}...")
        r = requests.post(endpoint, headers=headers, json=payload, timeout=60)
        print(f"Call {i+1} HTTP {r.status_code}")
        try:
            data = r.json()
        except Exception:
            data = {"raw_text": r.text}
        results.append(data)
        # Small delay between calls
        time.sleep(2)
    except Exception as e:
        print(f"Call {i+1} failed: {e}")
        results.append({"error": str(e)})

# Print raw responses
for i, res in enumerate(results, start=1):
    print(f"\n--- Response {i} ---")
    print(json.dumps(res, indent=2, ensure_ascii=False))

# Save to file for inspection
out = Path("results/bai_test_responses.jsonl")
out.parent.mkdir(exist_ok=True)
with out.open("w", encoding="utf-8") as f:
    for res in results:
        f.write(json.dumps(res, ensure_ascii=False) + "\n")

print(f"\nWrote {len(results)} raw responses to {out}")
