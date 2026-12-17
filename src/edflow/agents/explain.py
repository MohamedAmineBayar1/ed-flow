"""Decision explanations with deterministic templates and an optional Gemini cache."""
import hashlib
import json
import os
import threading
from pathlib import Path

from edflow.params import Explain as ExplainConfig


class Explainer:
    def __init__(self, cache_path: Path, use_llm: bool = False):
        self.cache_path = Path(cache_path)
        self.use_llm = use_llm
        self._cache = None
        self._lock = threading.Lock()

    @staticmethod
    def _key(kind, payload):
        raw = json.dumps([kind, payload], sort_keys=True, default=str)
        return hashlib.sha256(raw.encode()).hexdigest()

    def _load(self):
        if self._cache is not None:
            return self._cache
        cache = {}
        try:
            with self.cache_path.open(encoding="utf-8") as stream:
                for line in stream:
                    try:
                        item = json.loads(line)
                        if all(k in item for k in ("key", "kind", "text")):
                            cache[item["key"]] = item["text"]
                    except (ValueError, TypeError):
                        continue
        except FileNotFoundError:
            pass
        self._cache = cache
        return cache

    def _template(self, kind, payload):
        ids = payload.get("patient_ids", [])
        id_text = ", ".join(map(str, ids)) or "no patients"
        params = payload.get("params") or {}

        def why(default):
            # Reasons often end with their own full stop; the templates add one.
            return str(payload.get("reason") or default).rstrip(". ")

        templates = {
            "to_fast_track": f"Waiting room at {payload.get('waiting', payload.get('waiting_count', 'unknown'))} patients and fast track free: {id_text} sent to fast track.",
            "move_boarders": f"Moved patients {id_text} to ward overflow because {why('boarding pressure')}.",
            "open_triage_post": f"Opened an extra triage post because {why('triage demand increased')}.",
            "close_triage_post": f"Closed an extra triage post because {why('triage demand eased')}.",
            "team_triage_on": f"Started team triage because {why('doctor delays exceeded targets')}.",
            "team_triage_off": f"Stopped team triage because {why('doctor delays returned within targets')}.",
            "lend_bed": f"Lent a bed from {params.get('from', 'SAUV')} to {params.get('to', 'UHCD')} because {why('capacity required')}.",
            "return_bed": f"Returned the bed ({params.get('direction', 'SAUV to UHCD')}) because {why('capacity is available')}.",
            "placement": f"Patient {payload.get('patient_id', 'unknown')} (level {payload.get('level', 'unknown')}) placed in {payload.get('placement', 'an appropriate unit')} with priority score {payload.get('score', 'unknown')}: {why('routing decision')}.",
        }
        return templates.get(kind, payload.get("reason") or f"{kind} applied.")

    def explain(self, kind: str, payload: dict) -> str:
        payload = payload or {}
        template = self._template(kind, payload)
        if not self.use_llm or not os.environ.get("GEMINI_API_KEY"):
            return template
        key = self._key(kind, payload)
        with self._lock:
            cached = self._load().get(key)
        if cached:
            return cached
        try:
            from google import genai

            config = ExplainConfig()
            client = genai.Client(api_key=os.environ["GEMINI_API_KEY"], http_options={"timeout": config.timeout_s * 1000})
            response = client.models.generate_content(
                model=config.model,
                contents=("Write one plain-English sentence of at most " + str(config.max_chars) +
                          " characters explaining this decision to a charge nurse. Use only payload facts; invent no numbers.\n" +
                          json.dumps({"kind": kind, "payload": payload}, sort_keys=True, default=str)),
            )
            answer = (response.text or "").strip()[:config.max_chars]
            if not answer:
                return template
            record = {"key": key, "kind": kind, "text": answer}
            with self._lock:
                self.cache_path.parent.mkdir(parents=True, exist_ok=True)
                with self.cache_path.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(record, ensure_ascii=False) + "\n")
                self._load()[key] = answer
            return answer
        except Exception:
            return template
