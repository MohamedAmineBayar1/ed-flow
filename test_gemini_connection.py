"""Standalone Gemini API connection test.

Run this OUTSIDE Streamlit to diagnose connectivity issues:
    python test_gemini_connection.py

It makes ONE call and prints:
  - The raw response content (or the exact exception / timeout message)
"""

import os
import sys
import time

from dotenv import load_dotenv

load_dotenv()

API_KEY = os.getenv("GEMINI_API_KEY")
MODEL = "gemini-3.6-flash"

# ── Preflight checks ──────────────────────────────────────────────────────
if not API_KEY:
    print("ERROR: GEMINI_API_KEY is not set in .env (or environment).")
    print("       Add  GEMINI_API_KEY=your-key-here  to the .env file and retry.")
    sys.exit(1)

print(f"Using model    : {MODEL}")
print(f"API key loaded : {API_KEY[:8]}...{API_KEY[-4:]}")
print("-" * 60)

# ── Try importing google-genai ────────────────────────────────────────────
try:
    from google import genai
    from google.genai import types
except ImportError:
    print("ERROR: google-genai package not installed.")
    print("       Run:  pip install google-genai")
    sys.exit(1)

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

# ── Make the call ─────────────────────────────────────────────────────────
print("Sending request …")
start = time.perf_counter()

try:
    client = genai.Client(api_key=API_KEY)
    
    from pydantic import BaseModel, Field

    class TriageDecision(BaseModel):
        priority: int = Field(..., description="Priority 1-5")
        reasoning: str = Field(..., description="Explanation")

    response = client.models.generate_content(
        model=MODEL,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=TriageDecision,
            temperature=0.0,
        ),
    )
    elapsed = time.perf_counter() - start

    print(f"\n✅  Response received in {elapsed:.2f}s")
    print("-" * 60)

    if response.text:
        import json
        print("Response text (raw):")
        print(response.text)
        try:
            parsed = json.loads(response.text)
            print("\nParsed JSON:")
            print(json.dumps(parsed, indent=2, ensure_ascii=False))
            print(f"\n  → Priority : {parsed.get('priority', 'N/A')}")
            print(f"  → Reasoning: {parsed.get('reasoning', 'N/A')}")
        except json.JSONDecodeError as e:
            print(f"\n⚠️  Could not parse as JSON: {e}")
    else:
        print("⚠️  Response text is empty.")
        if hasattr(response, 'candidates') and response.candidates:
            print(f"    Finish reason: {response.candidates[0].finish_reason}")

except Exception as e:
    elapsed = time.perf_counter() - start
    err_str = str(e).lower()

    if "429" in err_str or "resource_exhausted" in err_str or "rate limit" in err_str:
        print(f"\n❌  RATE LIMITED (429) after {elapsed:.2f}s")
        print(f"    {e}")
    elif "401" in err_str or "api_key" in err_str.lower():
        print(f"\n❌  AUTHENTICATION ERROR after {elapsed:.2f}s")
        print(f"    {e}")
    elif "timeout" in err_str:
        print(f"\n❌  TIMEOUT after {elapsed:.2f}s")
        print(f"    {e}")
    else:
        print(f"\n❌  ERROR after {elapsed:.2f}s")
        print(f"    Type : {type(e).__name__}")
        print(f"    Detail: {e}")
