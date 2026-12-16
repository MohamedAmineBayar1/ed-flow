"""LLM-based triage policy using the Google Gemini API with fallback and caching."""

from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from dotenv import load_dotenv
from pydantic import BaseModel, Field

# Only import google-genai package if available, else handle fallback gracefully
try:
    from google import genai
    from google.genai import types
    GEMINI_AVAILABLE = True
except ImportError:
    GEMINI_AVAILABLE = False

from .triage_agent import RuleBasedAdaptiveTriagePolicy

if TYPE_CHECKING:
    from simulation.ed_simulation import Patient, EDState

# Load environment variables from .env file
load_dotenv()

# Setup logger
logger = logging.getLogger("LLMTriageAgent")
logger.setLevel(logging.INFO)


class TriageDecision(BaseModel):
    priority: int = Field(
        ...,
        description="Assigned queue priority score between 1 and 5 (1 is highest priority).",
    )
    reasoning: str = Field(
        ...,
        description="A brief explanation justifying the priority escalation or assignment.",
    )


class LLMTriagePolicy:
    """Triage policy that queries Google Gemini to dynamically adjust priorities.

    Utilizes caching, bucketing of state variables to prevent API spam,
    robust fallback mechanisms, rate-limit retries, and local logging.
    """

    def __init__(
        self,
        api_key: str | None = None,
        model_name: str = "gemini-3.6-flash",
        mock_responses: dict[tuple, dict] | None = None,
        fallback_policy: RuleBasedAdaptiveTriagePolicy | None = None,
        log_file_path: str = "results/llm_triage_logs.jsonl",
        load_cache_from_file: bool = False,
        replay_cache_path: str | None = None,
    ) -> None:
        self.model_name = model_name
        self.mock_responses = mock_responses or {}
        self.fallback_policy = fallback_policy or RuleBasedAdaptiveTriagePolicy()
        self.log_file_path = Path(log_file_path)
        # Optional separate path to load a replay cache from (reads only).
        # If set, _load_cache_from_file() will read from this file instead of the
        # live append-only `log_file_path` used for writing interactions.
        self.replay_cache_path = Path(replay_cache_path) if replay_cache_path else None

        # Caching dictionary
        self.cache: dict[tuple, dict] = {}

        # Cache hit/miss counters
        self.cache_hits = 0
        self.cache_misses = 0

        # Fallback counter
        self.fallback_count = 0

        # Replay mode flag
        self.replay_mode = load_cache_from_file

        # Resolve API Key
        self.api_key = api_key or os.getenv("GEMINI_API_KEY")
        self.client = None
        self.quota_exhausted = False

        if GEMINI_AVAILABLE and self.api_key and not mock_responses:
            try:
                self.client = genai.Client(api_key=self.api_key)
            except Exception as e:
                logger.error(f"Failed to initialize Gemini Client: {e}")

        # If replay mode, pre‑load cache from the log file and disable live client
        if self.replay_mode:
            self._load_cache_from_file()
            self.client = None

        # Standard capacities for rounding occupancies
        self.sauv_capacity = 4
        self.box_capacity = 4
        self.desk_capacity = 10
        self.uhd_capacity = 6
        self.usr_capacity = 5

        # SLA targets mapped by gravity code 1-5 (0‑based indexing in array)
        self.sla_targets = [0.0, 15.0, 30.0, 60.0, 120.0]

        # Duplicate initialization block removed – values already set earlier
        


    def _bucket_queue(self, length: int) -> str:
        """Bucket the queue length into logical ranges."""
        if length == 0:
            return "0"
        if 1 <= length <= 3:
            return "1-3"
        if 4 <= length <= 7:
            return "4-7"
        if 8 <= length <= 12:
            return "8-12"
        return "13+"

    def _round_occupancy(self, occupied: int, capacity: int) -> int:
        """Calculate and round occupancy to the nearest 10%."""
        if capacity <= 0:
            return 0
        ratio = min(max(occupied / capacity, 0.0), 1.0)
        return int(round(ratio, 1) * 100)

    def _build_state_key_and_variables(
        self, patient: Patient, ed_state: EDState
    ) -> tuple[tuple, dict]:
        """Compute the bucketed state cache key and values for the prompt."""
        queue_bucket = self._bucket_queue(ed_state.current_queue_length)
        sauv_occ = self._round_occupancy(ed_state.sauv_beds_occupied, self.sauv_capacity)
        box_occ = self._round_occupancy(ed_state.doctors_occupied, self.box_capacity)
        desk_occ = self._round_occupancy(ed_state.desk_beds_occupied, self.desk_capacity)
        uhd_occ = self._round_occupancy(ed_state.uhd_beds_occupied, self.uhd_capacity)
        usr_occ = self._round_occupancy(ed_state.usr_beds_occupied, self.usr_capacity)

        # Cache key structure
        cache_key = (
            patient.severity,
            queue_bucket,
            sauv_occ,
            box_occ,
            desk_occ,
            uhd_occ,
            usr_occ,
        )

        variables = {
            "severity": patient.severity,
            "sla_target": self.sla_targets[patient.severity - 1],
            "elapsed_time": max(0.0, (ed_state.time_of_day * 60.0) - patient.arrival_time),
            "queue_bucket": queue_bucket,
            "sauv_occ": sauv_occ,
            "box_occ": box_occ,
            "desk_occ": desk_occ,
            "uhd_occ": uhd_occ,
            "usr_occ": usr_occ,
        }

        return cache_key, variables

    def assign_priority(self, patient: Patient, ed_state: EDState) -> int:
        """Assign priority score using the LLM agent, cache, or fallback policy."""
        cache_key, variables = self._build_state_key_and_variables(patient, ed_state)

        # 1. Check Mock Responses (for testing)
        if cache_key in self.mock_responses:
            decision = self.mock_responses[cache_key]
            logger.debug(f"Mock hit for key: {cache_key}")
            return decision["priority"]

        # 2. Check Cache
        if cache_key in self.cache:
            decision = self.cache[cache_key]
            logger.debug(f"Cache hit for key: {cache_key}")
            # Increment cache hit counter
            self.cache_hits += 1
            return decision["priority"]

        # Increment cache miss counter (no hit)
        self.cache_misses += 1
        # 3. Call LLM API (if client is configured)
        if self.client:
            prompt = self._create_prompt(variables)
            decision = self._call_gemini_api_with_retry(prompt)
            if decision:
                # Validate bounds: priority must be 1-5 and not de-escalated (worse than clinical severity)
                priority = min(max(decision.get("priority", patient.severity), 1), 5)
                # Ensure the priority score is not numerically larger (lower priority) than severity
                if priority > patient.severity:
                    priority = patient.severity
                decision["priority"] = priority

                # Update Cache
                self.cache[cache_key] = decision
                
                # Log prompt/response pair with state key for cache
                self._log_interaction(prompt, decision, cache_key)
                return priority

        # 4. Fallback to RuleBasedAdaptiveTriagePolicy
        self.fallback_count += 1
        logger.warning("LLM Triage Agent falling back to Rule-Based Triage Policy.")
        return self.fallback_policy.assign_priority(patient, ed_state)

    def _create_prompt(self, variables: dict) -> str:
        """Synthesize clinical and operational details into a prompt."""
        return (
            "Emergency Department Triage Assessment Scenario:\n"
            f"- Patient Severity/Gravity Code: {variables['severity']} (1=Réanimation, 5=Non urgent)\n"
            f"- Target Medical Contact SLA: {variables['sla_target']} minutes\n"
            f"- Elapsed time since patient arrival: {variables['elapsed_time']:.1f} minutes\n"
            "Current ED Congestion Snapshot:\n"
            f"- Triage & Box Queue Backlog Range: {variables['queue_bucket']}\n"
            f"- SAUV Bed Occupancy: {variables['sauv_occ']}%\n"
            f"- Doctor Box Occupancy: {variables['box_occ']}%\n"
            f"- DESK Bed Occupancy: {variables['desk_occ']}%\n"
            f"- UHD Bed Occupancy: {variables['uhd_occ']}%\n"
            f"- USR Bed Occupancy: {variables['usr_occ']}%\n\n"
            "Task: Assign a triage queue priority score (integer from 1 to 5, where 1 is the highest priority).\n"
            f"Under normal conditions, the priority should match the patient's gravity code ({variables['severity']}).\n"
            f"If the ED is highly congested and the patient is at risk of breaching their SLA target ({variables['sla_target']} min), "
            "you may escalate their priority (assign a lower integer value) to ensure they are seen sooner.\n"
            f"Do NOT assign a priority value larger (lower priority) than the clinical gravity code {variables['severity']}.\n"
            "Provide your response in JSON format matching the schema."
        )

    def _call_gemini_api_with_retry(self, prompt: str) -> dict | None:
        """Call Gemini API with single retry on 429/rate-limit error."""
        if not self.client or self.quota_exhausted:
            print("[LIVE GEMINI] Triage: client unavailable; using rule-based fallback.", flush=True)
            return None

        attempts = 2
        for attempt in range(attempts):
            print(
                f"[LIVE GEMINI] Triage: starting call attempt {attempt + 1}/{attempts}",
                flush=True,
            )
            try:
                response = self.client.models.generate_content(
                    model=self.model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=TriageDecision,
                        temperature=0.0,
                    ),
                )
                if response.text:
                    print("[LIVE GEMINI] Triage: call completed.", flush=True)
                    return json.loads(response.text)
            except Exception as e:
                # Simple check for rate limits (often code 429 or containing rate limit / resource exhausted)
                err_str = str(e).lower()
                # Free-tier quota exhaustion will not recover during this run.
                # Return immediately so every patient can use the local fallback
                # instead of sleeping and retrying the same exhausted request.
                if "resource_exhausted" in err_str or "quota" in err_str:
                    self.quota_exhausted = True
                    self.client = None
                    print(
                        "[LIVE GEMINI] Triage: quota exhausted; using rule-based fallback.",
                        flush=True,
                    )
                    logger.warning("Gemini quota exhausted; using rule-based fallback.")
                    return None
                if "429" in err_str or "resource_exhausted" in err_str or "rate limit" in err_str:
                    if attempt < attempts - 1:
                        logger.warning("Gemini API rate limit hit (429). Retrying in 2 seconds...")
                        time.sleep(2.0)
                        continue
                logger.error(f"Gemini API call failed (attempt {attempt + 1}): {e}")
                print(
                    f"[LIVE GEMINI] Triage: attempt {attempt + 1} failed; using fallback if retries end.",
                    flush=True,
                )
        return None

    def _log_interaction(self, prompt: str, response_data: dict, state_key: tuple | None = None) -> None:
        """Append prompt/response interaction to log file, including optional state_key for cache reloading."""
        try:
            self.log_file_path.parent.mkdir(parents=True, exist_ok=True)
            log_entry = {
                "timestamp": datetime.utcnow().isoformat(),
                "model": self.model_name,
                "prompt": prompt,
                "response": response_data,
                "state_key": list(state_key) if state_key is not None else None,
            }
            with open(self.log_file_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(log_entry) + "\n")
        except Exception as e:
            logger.error(f"Failed to write interaction log: {e}")

    def _load_cache_from_file(self) -> None:
        """Load cached decisions from the log file if they contain a 'state_key' entry.

        This enables replay mode where the policy uses pre‑computed decisions without
        contacting the LLM API. Entries without a state_key are ignored.
        """
        # Prefer a dedicated replay cache file if provided, otherwise fall back
        # to the configured log file that also receives appended interactions.
        source_path = self.replay_cache_path or self.log_file_path
        if not source_path.exists():
            logger.info(f"LLM cache file not found at {source_path}; starting with empty cache.")
            return
        try:
            loaded = 0
            skipped_invalid = 0
            for line in source_path.read_text(encoding="utf-8").splitlines():
                if not line:
                    continue
                entry = json.loads(line)
                state_key = entry.get("state_key")
                response = entry.get("response")

                # Basic validation: response must be a dict and contain expected fields.
                if not isinstance(response, dict):
                    skipped_invalid += 1
                    continue

                # If the response contains both `priority_score` and `priority` but they conflict,
                # mark the entry invalid and skip it (do NOT attempt to guess which is correct).
                if "priority_score" in response and "priority" in response and response.get("priority_score") != response.get("priority"):
                    skipped_invalid += 1
                    continue

                # Require a reasoning field (trusted models include this). If missing, treat as invalid.
                if "reasoning" not in response or not response.get("reasoning"):
                    skipped_invalid += 1
                    continue

                if state_key is not None:
                    # Convert list to tuple for dict key consistency
                    self.cache[tuple(state_key)] = response
                    loaded += 1

            logger.info(
                f"Loaded {loaded} entries into LLM cache from {source_path} "
                f"(skipped_invalid={skipped_invalid})"
            )
        except Exception as e:
            logger.error(f"Failed to load LLM cache from file: {e}")

    def get_cache_stats(self) -> dict:
        """Return cache statistics: hits, misses, hit rate percentage, and fallback count."""
        total = self.cache_hits + self.cache_misses
        hit_rate = (self.cache_hits / total * 100) if total > 0 else 0.0
        return {
            "cache_hits": self.cache_hits,
            "cache_misses": self.cache_misses,
            "hit_rate_percentage": round(hit_rate, 2),
            "fallback_count": self.fallback_count,
        }
