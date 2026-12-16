"""Replay-backed AI agents for clinical routing and resource allocation.

These agents do not make live API calls. They build the prompts that a future
Gemini/B.AI runner can use, then replay validated JSONL decisions when a
matching state key exists. Cache misses use the existing rule-based decisions.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING

from dotenv import load_dotenv
import requests

from agents.clinical_routing_agent import ClinicalRoutingAgent
from agents.resource_allocation_agent import (
    ResourceAllocationAgent,
    ResourceAllocationDecision,
)

load_dotenv()

try:
    from google import genai
    from google.genai import types
except ImportError:
    genai = None
    types = None

if TYPE_CHECKING:
    from agents.triage_agent import EDState
    from simulation.ed_simulation import Patient, RoutePlan


def _bucket_queue(length: int) -> str:
    if length == 0:
        return "0"
    if length <= 3:
        return "1-3"
    if length <= 7:
        return "4-7"
    if length <= 12:
        return "8-12"
    return "13+"


def _occupancy(occupied: int, capacity: int) -> int:
    if capacity <= 0:
        return 0
    return int(round(min(max(occupied / capacity, 0.0), 1.0) * 100, -1))


class _ReplayStore:
    def __init__(self, replay_cache_path: str | Path | None) -> None:
        self.replay_cache_path = Path(replay_cache_path) if replay_cache_path else None
        self.cache: dict[tuple, dict] = {}
        self.replay_hits = 0
        self.replay_misses = 0
        self.missed_keys: set[tuple] = set()
        if self.replay_cache_path:
            self._load()

    def _load(self) -> None:
        if not self.replay_cache_path or not self.replay_cache_path.exists():
            return
        for line in self.replay_cache_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            entry = json.loads(line)
            key = entry.get("state_key")
            response = entry.get("response")
            if isinstance(key, list) and isinstance(response, dict):
                self.cache[tuple(key)] = response


class ReplayClinicalRoutingAgent(ClinicalRoutingAgent, _ReplayStore):
    """Replay a validated AI route decision, with rule-based cache-miss fallback."""

    def __init__(self, replay_cache_path: str | Path | None = None, sauv_capacity: int = 4, replay_mode: bool = True) -> None:
        ClinicalRoutingAgent.__init__(self, sauv_capacity=sauv_capacity)
        _ReplayStore.__init__(self, replay_cache_path)
        self.sauv_capacity = sauv_capacity

    def _state_key(self, patient: Patient, ed_state: EDState) -> tuple:
        return (
            "clinical_routing",
            patient.severity,
            _bucket_queue(ed_state.current_queue_length),
            _occupancy(ed_state.sauv_beds_occupied, self.sauv_capacity),
            _occupancy(ed_state.doctors_occupied, 4),
            _occupancy(ed_state.desk_beds_occupied, 10),
            _occupancy(ed_state.uhd_beds_occupied, 6),
            _occupancy(ed_state.usr_beds_occupied, 5),
        )

    def build_prompt(self, patient: Patient, ed_state: EDState) -> str:
        return (
            "Emergency Department Clinical Routing Decision:\n"
            f"- Severity code: {patient.severity} (1=critical, 5=non-urgent)\n"
            f"- Queue bucket: {_bucket_queue(ed_state.current_queue_length)}\n"
            f"- SAUV occupancy: {_occupancy(ed_state.sauv_beds_occupied, self.sauv_capacity)}%\n"
            f"- BOX occupancy: {_occupancy(ed_state.doctors_occupied, 4)}%\n"
            "Choose one permitted route. Rules: severity 1 must use SAUV; severity 2 "
            "prefers SAUV and may use BOX; severity 3 uses BOX then DESK/UHD/USR/EXIT; "
            "severity 4 uses BOX then DESK/USR/EXIT; severity 5 uses BOX then EXIT.\n"
            "Return JSON with exactly destination, secondary_destination, and reasoning."
        )

    def _decide(self, patient: Patient, ed_state: EDState, rng) -> RoutePlan:
        key = self._state_key(patient, ed_state)
        response = self.cache.get(key)
        if response is None:
            self.replay_misses += 1
            self.missed_keys.add(key)
            return super()._decide(patient, ed_state, rng)
        self.replay_hits += 1
        from simulation.ed_simulation import RoutePlan

        return RoutePlan(response["destination"], response.get("secondary_destination") or "EXIT")


class ReplayResourceAllocationAgent(ResourceAllocationAgent, _ReplayStore):
    """Replay a validated AI allocation decision, with safe local fallback."""

    def __init__(self, replay_cache_path: str | Path | None = None, sauv_capacity: int = 4, box_capacity: int = 4, replay_mode: bool = True) -> None:
        ResourceAllocationAgent.__init__(self, sauv_capacity=sauv_capacity, box_capacity=box_capacity)
        _ReplayStore.__init__(self, replay_cache_path)

    def _state_key(self, patient: Patient, route: RoutePlan, ed_state: EDState) -> tuple:
        return (
            "resource_allocation",
            patient.severity,
            route.destination,
            route.secondary_destination or "EXIT",
            _occupancy(ed_state.sauv_beds_occupied, self.sauv_capacity),
            _occupancy(ed_state.doctors_occupied, self.box_capacity),
        )

    def build_prompt(self, patient: Patient, route: RoutePlan, ed_state: EDState) -> str:
        return (
            "Emergency Department Resource Allocation Decision:\n"
            f"- Severity code: {patient.severity}\n"
            f"- Proposed route: {route.destination} -> {route.secondary_destination or 'EXIT'}\n"
            f"- SAUV occupancy: {_occupancy(ed_state.sauv_beds_occupied, self.sauv_capacity)}%\n"
            f"- BOX occupancy: {_occupancy(ed_state.doctors_occupied, self.box_capacity)}%\n"
            "Choose whether to wait for the proposed resource or use an allowed primary "
            "alternative. Severity 1 must remain in SAUV; severity 2 may use BOX instead "
            "of SAUV; all other primary routes must remain BOX.\n"
            "Return JSON with exactly destination, wait_for_resource, and reasoning."
        )

    def _decide(self, patient: Patient, route: RoutePlan, ed_state: EDState) -> ResourceAllocationDecision:
        key = self._state_key(patient, route, ed_state)
        response = self.cache.get(key)
        if response is None:
            self.replay_misses += 1
            self.missed_keys.add(key)
            return super()._decide(patient, route, ed_state)
        self.replay_hits += 1
        return ResourceAllocationDecision(
            destination=response["destination"],
            wait_for_resource=bool(response.get("wait_for_resource", True)),
            reason=response.get("reasoning", "replayed AI allocation"),
        )


class _GeminiAgentMixin:
    """Shared live Gemini call and persistence logic for the two agents."""

    def _configure_gemini(self, api_key: str | None, model_name: str) -> None:
        self.model_name = model_name
        self.api_key = api_key or os.getenv("GEMINI_API_KEY")
        self.client = None
        self.api_calls = 0
        self.api_fallback_count = 0
        self.quota_exhausted = False
        if genai is not None and self.api_key:
            try:
                self.client = genai.Client(api_key=self.api_key)
            except Exception:
                self.client = None

    def _call_gemini(self, prompt: str) -> dict | None:
        if self.client is None or types is None or self.quota_exhausted:
            print(
                f"[LIVE GEMINI] {self.__class__.__name__}: client unavailable; using fallback",
                flush=True,
            )
            return None
        self.api_calls += 1
        print(
            f"[LIVE GEMINI] {self.__class__.__name__}: starting call #{self.api_calls}",
            flush=True,
        )
        try:
            response = self.client.models.generate_content(
                model=self.model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.0,
                ),
            )
            parsed = json.loads(response.text or "")
            print(
                f"[LIVE GEMINI] {self.__class__.__name__}: call #{self.api_calls} completed",
                flush=True,
            )
            return parsed if isinstance(parsed, dict) else None
        except Exception as exc:
            error_text = str(exc).lower()
            if "resource_exhausted" in error_text or "quota" in error_text or "429" in error_text:
                self.quota_exhausted = True
                self.client = None
            print(
                f"[LIVE GEMINI] {self.__class__.__name__}: call #{self.api_calls} failed: {exc}",
                flush=True,
            )
            logging.getLogger(__name__).warning("Gemini agent call failed: %s", exc)
            return None

    def _persist_response(self, key: tuple, response: dict) -> None:
        if not self.replay_cache_path:
            return
        self.cache[key] = response
        self.replay_cache_path.parent.mkdir(parents=True, exist_ok=True)
        with self.replay_cache_path.open("a", encoding="utf-8") as file:
            file.write(json.dumps({"state_key": list(key), "response": response}) + "\n")


class GeminiClinicalRoutingAgent(_GeminiAgentMixin, ReplayClinicalRoutingAgent):
    """Use Gemini for clinical routing, with strict local validation and fallback."""

    def __init__(
        self,
        replay_cache_path: str | Path | None = None,
        api_key: str | None = None,
        model_name: str = "gemini-3.6-flash",
        sauv_capacity: int = 4,
        replay_mode: bool = True,
    ) -> None:
        ReplayClinicalRoutingAgent.__init__(self, replay_cache_path, sauv_capacity)
        self.replay_mode = replay_mode
        self._configure_gemini(api_key, model_name)

    def _decide(self, patient: Patient, ed_state: EDState, rng) -> RoutePlan:
        key = self._state_key(patient, ed_state)
        if key in self.cache:
            self.replay_hits += 1
            from simulation.ed_simulation import RoutePlan
            response = self.cache[key]
            return RoutePlan(response["destination"], response.get("secondary_destination") or "EXIT")
        if self.replay_mode:
            self.replay_misses += 1
            self.missed_keys.add(key)
            return super()._decide(patient, ed_state, rng)

        response = self._call_gemini(self.build_prompt(patient, ed_state))
        if response and response.get("destination") and response.get("reasoning"):
            self._persist_response(key, response)
            from simulation.ed_simulation import RoutePlan
            return RoutePlan(response["destination"], response.get("secondary_destination") or "EXIT")
        self.api_fallback_count += 1
        return super()._decide(patient, ed_state, rng)


class GeminiResourceAllocationAgent(_GeminiAgentMixin, ReplayResourceAllocationAgent):
    """Use Gemini for resource allocation, with strict local validation and fallback."""

    def __init__(
        self,
        replay_cache_path: str | Path | None = None,
        api_key: str | None = None,
        model_name: str = "gemini-3.6-flash",
        sauv_capacity: int = 4,
        box_capacity: int = 4,
        replay_mode: bool = True,
    ) -> None:
        ReplayResourceAllocationAgent.__init__(self, replay_cache_path, sauv_capacity, box_capacity)
        self.replay_mode = replay_mode
        self._configure_gemini(api_key, model_name)

    def _decide(self, patient: Patient, route: RoutePlan, ed_state: EDState) -> ResourceAllocationDecision:
        key = self._state_key(patient, route, ed_state)
        if key in self.cache:
            self.replay_hits += 1
            response = self.cache[key]
            return ResourceAllocationDecision(
                destination=response["destination"],
                wait_for_resource=bool(response.get("wait_for_resource", True)),
                reason=response.get("reasoning", "replayed AI allocation"),
            )
        if self.replay_mode:
            self.replay_misses += 1
            self.missed_keys.add(key)
            return super()._decide(patient, route, ed_state)

        response = self._call_gemini(self.build_prompt(patient, route, ed_state))
        if response and response.get("destination") and response.get("reasoning"):
            self._persist_response(key, response)
            return ResourceAllocationDecision(
                destination=response["destination"],
                wait_for_resource=bool(response.get("wait_for_resource", True)),
                reason=response["reasoning"],
            )
        self.api_fallback_count += 1
        return super()._decide(patient, route, ed_state)


class _BAIAgentMixin:
    """Shared B.AI chat-completions logic for routing and allocation."""

    def _configure_bai(self, api_key: str | None, model_name: str | None) -> None:
        self.model_name = model_name or os.getenv("BAI_MODEL", "glm-5.3-flash")
        self.api_key = api_key or os.getenv("BAI_API_KEY")
        self.api_calls = 0
        self.api_fallback_count = 0
        self.quota_exhausted = False

    def _call_bai(self, prompt: str) -> dict | None:
        if not self.api_key or self.quota_exhausted:
            print("[LIVE BAI] client unavailable; using fallback.", flush=True)
            return None
        self.api_calls += 1
        print(f"[LIVE BAI] {self.__class__.__name__}: starting call #{self.api_calls}", flush=True)
        try:
            response = requests.post(
                "https://api.b.ai/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": self.model_name,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.0,
                    "stream": False,
                    "response_format": {"type": "json_object"},
                },
                timeout=30,
            )
            if response.status_code != 200:
                error_text = response.text.lower()
                if response.status_code == 429 or "quota" in error_text or "rate" in error_text:
                    self.quota_exhausted = True
                print(
                    f"[LIVE BAI] {self.__class__.__name__}: HTTP {response.status_code}; using fallback",
                    flush=True,
                )
                return None
            choices = response.json().get("choices", [])
            content = choices[0].get("message", {}).get("content") if choices else None
            parsed = json.loads(content or "")
            print(f"[LIVE BAI] {self.__class__.__name__}: call #{self.api_calls} completed", flush=True)
            return parsed if isinstance(parsed, dict) else None
        except Exception as exc:
            print(f"[LIVE BAI] {self.__class__.__name__}: call failed: {exc}", flush=True)
            return None

    def _persist_bai_response(self, key: tuple, response: dict) -> None:
        if not self.replay_cache_path:
            return
        self.cache[key] = response
        self.replay_cache_path.parent.mkdir(parents=True, exist_ok=True)
        with self.replay_cache_path.open("a", encoding="utf-8") as file:
            file.write(json.dumps({"state_key": list(key), "response": response}) + "\n")


class BAIClinicalRoutingAgent(_BAIAgentMixin, ReplayClinicalRoutingAgent):
    """Use B.AI/GLM for clinical routing with local rule validation."""

    def __init__(self, replay_cache_path=None, api_key=None, model_name=None, sauv_capacity=4, replay_mode=True):
        ReplayClinicalRoutingAgent.__init__(self, replay_cache_path, sauv_capacity, replay_mode)
        self.replay_mode = replay_mode
        self._configure_bai(api_key, model_name)

    def _decide(self, patient: Patient, ed_state: EDState, rng) -> RoutePlan:
        key = self._state_key(patient, ed_state)
        if key in self.cache:
            self.replay_hits += 1
            from simulation.ed_simulation import RoutePlan
            response = self.cache[key]
            return RoutePlan(response["destination"], response.get("secondary_destination") or "EXIT")
        if self.replay_mode:
            self.replay_misses += 1
            self.missed_keys.add(key)
            return super()._decide(patient, ed_state, rng)
        response = self._call_bai(self.build_prompt(patient, ed_state))
        if response and response.get("destination") and response.get("reasoning"):
            try:
                from simulation.ed_simulation import RoutePlan, validate_route_plan
                decision = validate_route_plan(
                    patient.severity,
                    RoutePlan(response["destination"], response.get("secondary_destination") or "EXIT"),
                )
                self._persist_bai_response(key, response)
                return decision
            except (KeyError, ValueError):
                pass
        self.api_fallback_count += 1
        return super()._decide(patient, ed_state, rng)


class BAIResourceAllocationAgent(_BAIAgentMixin, ReplayResourceAllocationAgent):
    """Use B.AI/GLM for resource allocation with local rule validation."""

    def __init__(self, replay_cache_path=None, api_key=None, model_name=None, sauv_capacity=4, box_capacity=4, replay_mode=True):
        ReplayResourceAllocationAgent.__init__(self, replay_cache_path, sauv_capacity, box_capacity, replay_mode)
        self.replay_mode = replay_mode
        self._configure_bai(api_key, model_name)

    def _decide(self, patient: Patient, route: RoutePlan, ed_state: EDState) -> ResourceAllocationDecision:
        key = self._state_key(patient, route, ed_state)
        if key in self.cache:
            self.replay_hits += 1
            response = self.cache[key]
            return ResourceAllocationDecision(
                response["destination"],
                bool(response.get("wait_for_resource", True)),
                reason=response.get("reasoning", "replayed B.AI allocation"),
            )
        if self.replay_mode:
            self.replay_misses += 1
            self.missed_keys.add(key)
            return super()._decide(patient, route, ed_state)
        response = self._call_bai(self.build_prompt(patient, route, ed_state))
        if response and response.get("destination") and response.get("reasoning"):
            try:
                decision = ResourceAllocationDecision(
                    response["destination"],
                    bool(response.get("wait_for_resource", True)),
                    reason=response["reasoning"],
                )
                self._validate(patient, route, decision)
                self._persist_bai_response(key, response)
                return decision
            except (KeyError, ValueError):
                pass
        self.api_fallback_count += 1
        return super()._decide(patient, route, ed_state)