"""Standalone B.AI API connection test.

Run this OUTSIDE Streamlit to diagnose connectivity issues:
    python test_bai_connection.py

It makes ONE call with a hard 15-second timeout and prints:
  - The full HTTP status code and headers
  - The raw JSON body (or the exact exception / timeout message)
"""

import os
import sys
import time

from dotenv import load_dotenv

load_dotenv()

API_KEY = os.getenv("BAI_API_KEY")
ENDPOINT = "https://api.b.ai/v1/chat/completions"
MODEL = "deepseek-v4-flash"
TIMEOUT_SECONDS = 15

# ── Preflight checks ──────────────────────────────────────────────────────
if not API_KEY:
    print("ERROR: BAI_API_KEY is not set in .env (or environment).")
    print("       Add  BAI_API_KEY=your-key-here  to the .env file and retry.")
    sys.exit(1)

print(f"Using endpoint : {ENDPOINT}")
print(f"Using model    : {MODEL}")
print(f"API key loaded : {API_KEY[:8]}...{API_KEY[-4:]}")
print(f"Timeout        : {TIMEOUT_SECONDS}s")
print("-" * 60)

# ── Build a minimal triage-style prompt ───────────────────────────────────
prompt = (
    "Emergency Department Triage Assessment Scenario:\n"
    "- Patient Severity/Gravity Code: 3 (1=Réanimation, 5=Non urgent)\n"
    "- Target Medical Contact SLA: 30.0 minutes\n"
    "- Elapsed time since patient arrival: 12.0 minutes\n"
    "Current ED Congestion Snapshot:\n"
    "- Triage & Box Queue Backlog Range: 4-7\n"
    "- SAUV Bed Occupancy: 50%\n"
    "- Doctor Box Occupancy: 75%\n"
    "- DESK Bed Occupancy: 40%\n"
    "- UHD Bed Occupancy: 30%\n"
    "- USR Bed Occupancy: 20%\n\n"
    "Task: Assign a triage queue priority score (integer 1-5, 1=highest).\n"
    "Respond ONLY with JSON: {\"priority\": <int>, \"reasoning\": \"<string>\"}"
)

payload = {
    "model": MODEL,
    "messages": [{"role": "user", "content": prompt}],
    "temperature": 0.0,
    "stream": False,
}

headers = {
    "Authorization": f"Bearer {API_KEY}",
    "Content-Type": "application/json",
}

# ── Make the call ─────────────────────────────────────────────────────────
import requests  # imported here so dotenv is already loaded

print("Sending request …")
start = time.perf_counter()

try:
    resp = requests.post(
        ENDPOINT,
        headers=headers,
        json=payload,
        timeout=TIMEOUT_SECONDS,
    )
    elapsed = time.perf_counter() - start

    print(f"\n✅  Response received in {elapsed:.2f}s")
    print(f"HTTP status : {resp.status_code}")
    print(f"Content-Type: {resp.headers.get('Content-Type', 'N/A')}")
    print("-" * 60)

    # Try to pretty-print JSON; fall back to raw text
    try:
        import json
        body = resp.json()
        print("Response body (JSON):")
        print(json.dumps(body, indent=2, ensure_ascii=False))

        # Extract the assistant message if present
        if "choices" in body and body["choices"]:
            content = body["choices"][0].get("message", {}).get("content", "")
            print("-" * 60)
            print("Assistant message content:")
            print(content)
    except ValueError:
        print("Response body (raw text):")
        print(resp.text[:2000])

except requests.exceptions.ConnectTimeout:
    elapsed = time.perf_counter() - start
    print(f"\n❌  CONNECTION TIMEOUT after {elapsed:.2f}s")
    print("    Could not establish a TCP connection to the server.")
    print(f"    Check that {ENDPOINT} is reachable from your network.")

except requests.exceptions.ReadTimeout:
    elapsed = time.perf_counter() - start
    print(f"\n❌  READ TIMEOUT after {elapsed:.2f}s")
    print("    Connected to the server but it did not send a response in time.")
    print("    The server may be overloaded or the model may be slow.")

except requests.exceptions.Timeout:
    elapsed = time.perf_counter() - start
    print(f"\n❌  TIMEOUT (generic) after {elapsed:.2f}s")

except requests.exceptions.ConnectionError as e:
    elapsed = time.perf_counter() - start
    print(f"\n❌  CONNECTION ERROR after {elapsed:.2f}s")
    print(f"    {e}")
    print("    DNS resolution may have failed, or the host is unreachable.")

except requests.exceptions.RequestException as e:
    elapsed = time.perf_counter() - start
    print(f"\n❌  REQUEST EXCEPTION after {elapsed:.2f}s")
    print(f"    Type : {type(e).__name__}")
    print(f"    Detail: {e}")

except Exception as e:
    elapsed = time.perf_counter() - start
    print(f"\n❌  UNEXPECTED ERROR after {elapsed:.2f}s")
    print(f"    Type : {type(e).__name__}")
    print(f"    Detail: {e}")
