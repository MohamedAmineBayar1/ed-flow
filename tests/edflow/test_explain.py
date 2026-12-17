import hashlib
import json

from edflow.agents.explain import Explainer
from edflow.agents.patient_graph import build_patient_graph
from edflow.agents.policy import AgentPolicy
from edflow.params import EDConfig
from edflow.sim.engine import run_simulation


def test_template_without_key(monkeypatch, tmp_path):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    result = Explainer(tmp_path / "cache.jsonl", use_llm=True).explain(
        "to_fast_track", {"patient_ids": [12], "params": {}, "reason": "busy"}
    )
    assert result
    assert "12" in result


def test_cache_hit_no_call(monkeypatch, tmp_path):
    payload = {"patient_ids": [12], "params": {}, "reason": "busy"}
    key = hashlib.sha256(json.dumps(["to_fast_track", payload], sort_keys=True, default=str).encode()).hexdigest()
    path = tmp_path / "cache.jsonl"
    path.write_text(json.dumps({"key": key, "kind": "to_fast_track", "text": "Cached explanation."}) + "\n")
    monkeypatch.setenv("GEMINI_API_KEY", "not-a-real-key")
    import google.genai
    monkeypatch.setattr(google.genai, "Client", lambda **kwargs: (_ for _ in ()).throw(AssertionError("called")))
    assert Explainer(path, use_llm=True).explain("to_fast_track", payload) == "Cached explanation."


def test_llm_error_falls_back(monkeypatch, tmp_path):
    monkeypatch.setenv("GEMINI_API_KEY", "not-a-real-key")
    import google.genai
    monkeypatch.setattr(google.genai, "Client", lambda **kwargs: (_ for _ in ()).throw(RuntimeError("offline")))
    assert "12" in Explainer(tmp_path / "cache.jsonl", use_llm=True).explain(
        "to_fast_track", {"patient_ids": [12]}
    )


def test_corrupt_cache_line_is_skipped(tmp_path):
    path = tmp_path / "cache.jsonl"
    path.write_text("not-json\n")
    assert "12" in Explainer(path).explain("to_fast_track", {"patient_ids": [12]})


def test_default_graph_nodes_unchanged_and_explained_run(monkeypatch, tmp_path):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    cfg = EDConfig.default()
    baseline = AgentPolicy(cfg)
    assert set(baseline.graph.nodes) - {"__start__"} == {"triage", "routing", "resource", "guardrail"}
    policy = AgentPolicy(cfg, explainer=Explainer(tmp_path / "cache.jsonl"))
    assert "explain" in policy.graph.nodes
    result = run_simulation(cfg, policy=policy, seed=1, days=1)
    placement_reasons = [e.data.get("reason") for e in result.log.all if e.kind == "placement"]
    assert placement_reasons and all(placement_reasons)


def test_supervisor_graph_optional_explain(tmp_path):
    from edflow.agents.supervisor_graph import build_supervisor_graph

    policy = AgentPolicy(EDConfig.default())
    assert set(policy.supervisor_graph.nodes) - {"__start__"} == {"observe", "detect", "propose", "guardrail"}
    explained = AgentPolicy(EDConfig.default(), explainer=Explainer(tmp_path / "cache.jsonl"))
    assert "explain" in explained.supervisor_graph.nodes


def test_template_does_not_double_the_full_stop(tmp_path):
    text = Explainer(tmp_path / "cache.jsonl").explain(
        "open_triage_post", {"reason": "Triage delay exceeded threshold (45.3 min)."}
    )
    assert text.endswith("(45.3 min).")
    assert ".." not in text
