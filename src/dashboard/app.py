"""Streamlit dashboard for the Emergency Department simulation.

Runs the ED discrete-event simulation under different scenarios and triage
policies.  All simulation logic is imported from the existing project modules;
nothing is duplicated here.
"""

from __future__ import annotations

import sys
import json

from dataclasses import replace
from pathlib import Path
from statistics import fmean, stdev

import numpy as np
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

# ---------------------------------------------------------------------------
# Path setup – make the project's ``src/`` package importable regardless of
# the working directory Streamlit is launched from.
# ---------------------------------------------------------------------------
_PROJECT_SRC = Path(__file__).resolve().parents[1]
if str(_PROJECT_SRC) not in sys.path:
    sys.path.insert(0, str(_PROJECT_SRC))

from agents.triage_agent import (  # noqa: E402
    RuleBasedAdaptiveTriagePolicy,
    StaticTriagePolicy,
)
from agents.ai_routing_agents import (  # noqa: E402
    BAIClinicalRoutingAgent,
    BAIResourceAllocationAgent,
    GeminiClinicalRoutingAgent,
    GeminiResourceAllocationAgent,
    ReplayClinicalRoutingAgent,
    ReplayResourceAllocationAgent,
)
from simulation.ed_simulation import (  # noqa: E402
    EmergencyDepartmentSimulation,
    SimulationConfig,
    SimulationResult,
)
from simulation.scenarios import (  # noqa: E402
    BED_CONSTRAINED,
    BUSY_STABLE,
    BUSY_STABLE_V2,
    NORMAL_LOAD,
    OVERLOADED,
    STABLE_SURGE,
)

# ---------------------------------------------------------------------------
# Constants & theming
# ---------------------------------------------------------------------------
SCENARIO_MAP: dict[str, SimulationConfig] = {
    "Normal Load": NORMAL_LOAD,
    "Stable Surge": STABLE_SURGE,
    "Busy Stable": BUSY_STABLE,
    "Busy Stable V2": BUSY_STABLE_V2,
    "Bed Constrained": BED_CONSTRAINED,
    "Overloaded": OVERLOADED,
}

QUEUE_SAMPLE_INTERVAL: float = 5.0  # minutes between queue snapshots

# Colour palette
COLOR_STATIC = "#4C78A8"
COLOR_ADAPTIVE = "#72B7B2"
SEVERITY_COLORS = ["#E45756", "#F58518", "#EECA3B", "#54A24B", "#4C78A8"]
POLICY_COLORS: dict[str, str] = {"Static": COLOR_STATIC, "Adaptive": COLOR_ADAPTIVE, "LLM-Based": "#B07AA1"}
LLM_PROVIDER_OPTIONS = ["Gemini", "B.AI"]

# Shared Plotly layout defaults
_BASE_LAYOUT = dict(
    template="plotly_white",
    font=dict(family="Inter, Segoe UI, sans-serif", size=13),
    margin=dict(l=50, r=20, t=50, b=50),
    height=400,
    paper_bgcolor="rgba(0,0,0,0)",
    plot_bgcolor="rgba(0,0,0,0)",
)


# ---------------------------------------------------------------------------
# Colour helpers
# ---------------------------------------------------------------------------
def _hex_to_rgba(hex_color: str, alpha: float = 0.15) -> str:
    """Convert a hex colour string to an ``rgba(...)`` CSS value."""
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r}, {g}, {b}, {alpha})"


# ---------------------------------------------------------------------------
# Simulation helpers
# ---------------------------------------------------------------------------
def _build_triage_policy(name: str, config: SimulationConfig, replay_mode: bool = True):
    """Instantiate the correct triage policy, forwarding resource capacities.

    The optional *replay_mode* flag is passed to ``LLMTriagePolicy`` so that it can
    preload cached decisions when the UI checkbox is enabled.
    """
    if name == "Adaptive":
        return RuleBasedAdaptiveTriagePolicy(
            ed_bed_capacity=config.ed_bed_capacity,
            doctor_capacity=config.doctor_capacity,
            imaging_slot_capacity=config.imaging_slot_capacity,
            admission_bed_capacity=config.admission_bed_capacity,
        )
    elif name in {"Gemini", "LLM-Based"}:
        from agents.llm_triage_agent import LLMTriagePolicy
        return LLMTriagePolicy(load_cache_from_file=replay_mode)
    elif name in {"B.AI", "DeepSeek"}:
        from agents.llm_triage_agent import LLMTriagePolicy_BAI
        return LLMTriagePolicy_BAI(
            model_name=None,
            load_cache_from_file=replay_mode,
        )
    return StaticTriagePolicy()


def _run_with_queue_trace(
    config: SimulationConfig,
    triage_policy,
    clinical_routing_agent=None,
    resource_allocation_agent=None,
    sample_interval: float = QUEUE_SAMPLE_INTERVAL,
) -> tuple[SimulationResult, list[float], list[int]]:
    """Run one simulation and capture periodic queue-length snapshots."""
    sim = EmergencyDepartmentSimulation(
        config=config,
        triage_policy=triage_policy,
        clinical_routing_agent=clinical_routing_agent,
        resource_allocation_agent=resource_allocation_agent,
    )
    times: list[float] = []
    lengths: list[int] = []
    run_length = config.run_length

    def _monitor(env):
        while True:
            times.append(env.now)
            lengths.append(len(sim.ed_beds.queue))
            yield env.timeout(sample_interval)
            if env.now >= run_length:
                break

    # Register the monitor *before* calling run() so it executes alongside
    # the arrival generator inside the SimPy environment.
    sim.env.process(_monitor(sim.env))
    return sim.run(), times, lengths


def _run_multi_seed(
    config: SimulationConfig,
    policy_name: str,
    num_seeds: int,
    base_seed: int = 7,
    replay_mode: bool = True,
    llm_provider: str = "Gemini",
) -> tuple[list[SimulationResult], list[tuple[list[float], list[int]]], dict]:
    """Execute the simulation across *num_seeds* independent replications.

    The *replay_mode* flag is forwarded to ``_build_triage_policy`` so that the
    LLM‑based policy can be run in cache‑only mode when the user checks the UI
    option.
    """
    results: list[SimulationResult] = []
    all_traces: list[tuple[list[float], list[int]]] = []
    total_cache_hits = 0
    total_cache_misses = 0
    total_fallback_count = 0
    total_routing_hits = 0
    total_routing_misses = 0
    total_routing_fallbacks = 0
    total_allocation_hits = 0
    total_allocation_misses = 0
    total_allocation_fallbacks = 0
    for offset in range(num_seeds):
        seeded = replace(config, seed=base_seed + offset)
        print(
            f"[LIVE GEMINI] Starting {policy_name} run {offset + 1}/{num_seeds} "
            f"(duration={seeded.run_length:.0f} min, provider={llm_provider})",
            flush=True,
        )
        if policy_name == "AI Dynamic Agents":
            policy = _build_triage_policy(llm_provider, seeded, replay_mode=replay_mode)
            if replay_mode:
                routing_agent_class = ReplayClinicalRoutingAgent
                allocation_agent_class = ReplayResourceAllocationAgent
            elif llm_provider == "B.AI":
                routing_agent_class = BAIClinicalRoutingAgent
                allocation_agent_class = BAIResourceAllocationAgent
            else:
                routing_agent_class = GeminiClinicalRoutingAgent
                allocation_agent_class = GeminiResourceAllocationAgent
            routing_agent = routing_agent_class(
                replay_cache_path="results/clinical_routing_validated_cache.jsonl",
                sauv_capacity=seeded.sauv_capacity,
                replay_mode=replay_mode,
            )
            allocation_agent = allocation_agent_class(
                replay_cache_path="results/resource_allocation_validated_cache.jsonl",
                sauv_capacity=seeded.sauv_capacity,
                box_capacity=seeded.box_capacity,
                replay_mode=replay_mode,
            )
        else:
            policy = _build_triage_policy(policy_name, seeded, replay_mode)
            routing_agent = None
            allocation_agent = None
        result, t, q = _run_with_queue_trace(
            seeded,
            policy,
            clinical_routing_agent=routing_agent,
            resource_allocation_agent=allocation_agent,
        )
        results.append(result)
        all_traces.append((t, q))
        print(
            f"[LIVE GEMINI] Completed run {offset + 1}/{num_seeds} "
            f"(patients={result.summary.get('patients_completed', 0):.0f})",
            flush=True,
        )
        # Accumulate cache stats if LLM policy
        try:
            from agents.llm_triage_agent import LLMTriagePolicy
            if isinstance(policy, LLMTriagePolicy):
                stats = policy.get_cache_stats()
                total_cache_hits += stats.get("cache_hits", 0)
                total_cache_misses += stats.get("cache_misses", 0)
                total_fallback_count += stats.get("fallback_count", 0)
        except Exception:
            pass
        if routing_agent is not None:
            total_routing_hits += routing_agent.replay_hits
            total_routing_misses += routing_agent.replay_misses
            total_routing_fallbacks += routing_agent.fallback_count
            total_routing_fallbacks += getattr(routing_agent, "api_fallback_count", 0)
        if allocation_agent is not None:
            total_allocation_hits += allocation_agent.replay_hits
            total_allocation_misses += allocation_agent.replay_misses
            total_allocation_fallbacks += allocation_agent.fallback_count
            total_allocation_fallbacks += getattr(allocation_agent, "api_fallback_count", 0)
            total_cache_hits += getattr(routing_agent, "api_calls", 0)
            total_cache_misses += getattr(allocation_agent, "api_calls", 0)
    cache_stats: dict = {}
    if total_cache_hits or total_cache_misses or total_fallback_count:
        total = total_cache_hits + total_cache_misses
        hit_rate = (total_cache_hits / total * 100) if total > 0 else 0.0
        cache_stats = {
            "cache_hits": total_cache_hits,
            "cache_misses": total_cache_misses,
            "hit_rate_percentage": round(hit_rate, 2),
            "fallback_count": total_fallback_count,
        }
    if policy_name == "AI Dynamic Agents":
        cache_stats.update({
            "routing_replay_hits": total_routing_hits,
            "routing_replay_misses": total_routing_misses,
            "routing_fallback_count": total_routing_fallbacks,
            "allocation_replay_hits": total_allocation_hits,
            "allocation_replay_misses": total_allocation_misses,
            "allocation_fallback_count": total_allocation_fallbacks,
        })
    return results, all_traces, cache_stats


# ---------------------------------------------------------------------------
# Aggregation helpers
# ---------------------------------------------------------------------------
def _mean_std(values: list[float]) -> tuple[float, float]:
    if not values:
        return 0.0, 0.0
    if len(values) == 1:
        return values[0], 0.0
    return fmean(values), stdev(values)


def _aggregate(results: list[SimulationResult]) -> dict:
    """Reduce a list of replications into mean ± std for every metric."""
    summaries = [r.summary for r in results]
    agg: dict = {}

    for key in (
        "patients_completed",
        "mean_time_to_triage",
        "mean_length_of_stay",
        "mean_time_to_first_medical_contact",
        "mean_registration_duration",
        "mean_triage_duration",
        "delay_compliance_rate",
        "max_queue_length",
        "sauv_patient_count",
        "box_patient_count",
        "desk_patient_count",
        "uhd_patient_count",
        "usr_patient_count",
    ):
        agg[key] = _mean_std([float(s[key]) for s in summaries])

    for metric in (
        "mean_time_to_triage_by_severity",
        "mean_length_of_stay_by_severity",
        "delay_compliance_by_severity",
    ):
        agg[metric] = {
            sev: _mean_std([s[metric][sev] for s in summaries])
            for sev in range(1, 6)
        }

    agg["resource_utilization"] = {
        rn: _mean_std([r.resource_utilization[rn] for r in results])
        for rn in results[0].resource_utilization
    }

    return agg


def _average_traces(
    traces: list[tuple[list[float], list[int]]],
    run_length: float,
    sample_interval: float = QUEUE_SAMPLE_INTERVAL,
) -> tuple[np.ndarray, np.ndarray]:
    """Resample every trace onto a common grid and average them."""
    n_points = int(run_length / sample_interval) + 1
    grid = np.linspace(0, run_length, n_points)
    matrix = np.zeros((len(traces), n_points))

    for i, (t, q) in enumerate(traces):
        t_arr = np.asarray(t, dtype=float)
        q_arr = np.asarray(q, dtype=float)
        if len(t_arr) == 0:
            continue
        # Step-function interpolation (zero-order hold)
        idx = np.searchsorted(t_arr, grid, side="right") - 1
        idx = np.clip(idx, 0, len(q_arr) - 1)
        matrix[i] = q_arr[idx]

    return grid, matrix.mean(axis=0)


# ---------------------------------------------------------------------------
# Display helpers — LLM decision logs
# ---------------------------------------------------------------------------
def _render_decision_logs() -> None:
    """Render the LLM triage decision logs from the JSONL file with triage order summary."""
    log_file = Path("results/llm_triage_logs.jsonl")
    if not log_file.exists():
        st.info("No LLM triage log file found yet. Run a simulation with the LLM-Based policy first.")
        return

    try:
        lines = log_file.read_text(encoding="utf-8").strip().split("\n")
        entries = []
        for line in reversed(lines):
            if not line.strip():
                continue
            entries.append(json.loads(line))
            if len(entries) >= 10:
                break
    except Exception as e:
        st.error(f"Error reading log file: {e}")
        return

    if not entries:
        st.info("No log entries found.")
        return

    # ── Triage order summary ──────────────────────────────────────────────────
    st.markdown("#### 📋 Triage Order Chosen by the LLM (most recent decisions)")
    severity_labels = {1: "Réanimation 🔴", 2: "Urgence Haute 🟠", 3: "Urgence 🟡",
                       4: "Semi-Urgent 🟢", 5: "Non-Urgent ⚪"}

    summary_rows = []
    for entry in entries:
        resp = entry.get("response", {})
        prio = resp.get("priority", "?")
        reason = resp.get("reasoning", "")
        ts = entry.get("timestamp", "").split(".")[0].replace("T", " ")
        # Try to extract severity from prompt
        prompt = entry.get("prompt", "")
        sev = None
        for pl in prompt.split("\n"):
            if "Severity" in pl or "Gravity" in pl:
                for w in pl.split():
                    if w.isdigit():
                        sev = int(w)
                        break
                if sev:
                    break
        escalated = (sev is not None and isinstance(prio, int) and prio < sev)
        row = {
            "Time": ts,
            "Clinical Severity": severity_labels.get(sev, str(sev)) if sev else "?",
            "LLM Priority Assigned": prio,
            "Escalated?": "⬆️ Yes" if escalated else "No",
            "Reasoning": reason[:120] + "…" if len(reason) > 120 else reason,
        }
        summary_rows.append(row)

    if summary_rows:
        st.dataframe(summary_rows, use_container_width=True)

    st.markdown("""
> **How to read this table:**
> - **Clinical Severity** = the patient's medical gravity code (1 = most critical).
> - **LLM Priority Assigned** = the queue priority the LLM decided. Lower number = seen sooner.
> - **Escalated?** = the LLM moved the patient *ahead* of their default severity (e.g., severity 3 → priority 2)
>   because the ED was congested and the patient was at risk of breaching their SLA.
> - **Reasoning** = the LLM's own justification for the decision.
""")

    st.divider()

    # ── Detailed log entries ──────────────────────────────────────────────────
    with st.expander("🤖 Detailed LLM Triage Decision Logs (Recent 10)", expanded=False):
        for i, entry in enumerate(entries):
            ts = entry.get("timestamp", "").split(".")[0].replace("T", " ")
            resp = entry.get("response", {})
            prio = resp.get("priority", "N/A")
            reason = resp.get("reasoning", "N/A")
            model_name = (entry.get("model") or "").lower()
            is_bai = any(k in model_name for k in ("deepseek", "b.ai", "bai"))
            has_conflict = (
                isinstance(resp, dict)
                and "priority_score" in resp
                and "priority" in resp
                and resp.get("priority_score") != resp.get("priority")
            )
            missing_reasoning = not (isinstance(resp, dict) and resp.get("reasoning"))
            trusted = not (is_bai or has_conflict or missing_reasoning)

            prompt = entry.get("prompt", "")
            state_details = []
            for pl in prompt.split("\n"):
                if pl.startswith("- ") or pl.startswith("Current ED"):
                    state_details.append(pl)
                elif pl.startswith("Task:") or pl.startswith("Under normal"):
                    break

            if trusted:
                st.markdown(f"**[{ts}] Priority Decided: :orange[{prio}]**")
                st.markdown(f"* **Reasoning**: {reason}")
            else:
                st.markdown(f"**[{ts}] Priority Decided: :orange[{prio}] — ⚠️ UNRELIABLE**")
                notes = []
                if is_bai:
                    notes.append("Source: B.AI/DeepSeek (untrusted)")
                if has_conflict:
                    notes.append("Conflicting priority fields")
                if missing_reasoning:
                    notes.append("Missing reasoning field")
                st.markdown("- " + "\n- ".join(notes))
                st.text_area("Raw Response", value=json.dumps(resp, indent=2, ensure_ascii=False),
                             height=120, key=f"log_raw_{i}")

            st.text_area("State Sent to LLM", value="\n".join(state_details),
                         height=120, key=f"log_prompt_{i}")
            st.divider()


def _render_dynamic_agent_decisions(patients=None, decision_events=None, limit: int = 10) -> None:
    """Render recent persisted decisions from the three dynamic agents."""

    def _clock_time(minutes: float | None) -> str:
        if minutes is None:
            return "—"
        hours, remainder = divmod(max(0.0, minutes), 60.0)
        return f"{int(hours):02d}:{int(remainder):02d}"

    severity_labels = {
        1: "1 — Critical",
        2: "2 — High",
        3: "3 — Moderate",
        4: "4 — Semi-urgent",
        5: "5 — Non-urgent",
    }
    triage_rows = []
    triage_path = Path("results/llm_triage_logs.jsonl")
    if triage_path.exists():
        for line in reversed(triage_path.read_text(encoding="utf-8").splitlines()):
            if not line.strip():
                continue
            entry = json.loads(line)
            response = entry.get("response", {})
            match = re.search(r"Severity/Gravity Code:\s*(\d)", entry.get("prompt", ""))
            severity = int(match.group(1)) if match else None
            triage_rows.append({
                "Time": entry.get("timestamp", "").replace("T", " ").split(".")[0],
                "Model": entry.get("model", "unknown"),
                "Severity": severity_labels.get(severity, str(severity or "?")),
                "Priority": response.get("priority", "?"),
                "Reasoning": response.get("reasoning", ""),
            })
            if len(triage_rows) >= limit:
                break

    def _load_agent_cache(filename: str, kind: str) -> list[dict]:
        rows = []
        path = Path("results") / filename
        if not path.exists():
            return rows
        for line in reversed(path.read_text(encoding="utf-8").splitlines()):
            if not line.strip():
                continue
            entry = json.loads(line)
            key = entry.get("state_key", [])
            response = entry.get("response", {})
            severity = key[1] if len(key) > 1 and isinstance(key[1], int) else None
            if kind == "routing":
                decision = f"{response.get('destination', '?')} -> {response.get('secondary_destination', 'EXIT')}"
                context = f"Queue {key[2] if len(key) > 2 else '?'}"
            else:
                decision = f"{response.get('destination', '?')} | {'Wait' if response.get('wait_for_resource', True) else 'Proceed'}"
                context = f"Proposed {key[2] if len(key) > 2 else '?'}"
            rows.append({
                "Severity": severity_labels.get(severity, str(severity or "?")),
               # "Context": context,
                "Decision": decision,
                "Reasoning": response.get("reasoning", ""),
            })
            if len(rows) >= limit:
                break
        return rows

    st.markdown("#### 1. Triage Agent — real saved decisions")
    if triage_rows:
        st.dataframe(triage_rows, use_container_width=True, hide_index=True)
    else:
        st.info("No triage decisions saved yet.")
    st.markdown("#### 2. Clinical Routing Agent — real saved decisions")
    routing_rows = _load_agent_cache("clinical_routing_validated_cache.jsonl", "routing")
    if routing_rows:
        st.dataframe(routing_rows, use_container_width=True, hide_index=True)
    else:
        st.info("No clinical-routing decisions saved yet.")
    st.markdown("#### 3. Resource Allocation Agent — real saved decisions")
    allocation_rows = _load_agent_cache("resource_allocation_validated_cache.jsonl", "allocation")
    if allocation_rows:
        st.dataframe(allocation_rows, use_container_width=True, hide_index=True)
    else:
        st.info("No resource-allocation decisions saved yet.")




# ---------------------------------------------------------------------------
# Display helpers — KPI cards
# ---------------------------------------------------------------------------
def _render_kpis(agg: dict, num_seeds: int, cache_stats: dict | None = None) -> None:
    """Render the top-line KPI metric cards, optionally adding cache hit rate and fallbacks."""
    kpis = [
        ("🏥 Patients",      "patients_completed",  "{:.0f}"),
        ("⏱️ Mean LOS",      "mean_length_of_stay", "{:.1f} min"),
        ("⏱️ First Contact", "mean_time_to_first_medical_contact", "{:.1f} min"),
        ("✅ Compliance",    "delay_compliance_rate", "{:.1%}"),
        ("📊 Max Queue",      "max_queue_length",    "{:.1f}"),
    ]
    
    num_cols = len(kpis)
    cols = st.columns(num_cols)
    for idx, (title, key, fmt) in enumerate(kpis):
        col = cols[idx]
        mean, std_val = agg[key]
        with col:
            if num_seeds > 1:
                st.metric(
                    label=title,
                    value=fmt.format(mean),
                    delta=f"± {fmt.format(std_val)}",
                    delta_color="off",
                )
            else:
                st.metric(label=title, value=fmt.format(mean))


def _render_policy_comparison(static_agg: dict, agent_agg: dict) -> None:
    """Render comparable outcome metrics for Static and AI-agent runs."""
    metrics = [
        ("Patients completed", "patients_completed", "count"),
        ("Mean time to triage", "mean_time_to_triage", "minutes"),
        ("Mean length of stay", "mean_length_of_stay", "minutes"),
        ("First medical contact", "mean_time_to_first_medical_contact", "minutes"),
        ("SLA compliance", "delay_compliance_rate", "percent"),
        ("Maximum queue", "max_queue_length", "count"),
    ]
    rows = []
    for label, key, kind in metrics:
        static_value = static_agg[key][0]
        agent_value = agent_agg[key][0]
        difference = agent_value - static_value
        if kind == "percent":
            format_value = lambda value: f"{value:.1%}"
        elif kind == "minutes":
            format_value = lambda value: f"{value:.1f} min"
        else:
            format_value = lambda value: f"{value:.1f}"
        rows.append({
            "Metric": label,
            "Static": format_value(static_value),
            "AI Agents": format_value(agent_value),
            "Difference (Agents - Static)": format_value(difference),
        })

    st.subheader("Static vs AI Dynamic Agents")
    st.caption("Positive differences are higher for the agent run; lower time and queue values are usually better.")
    st.dataframe(rows, use_container_width=True, hide_index=True)


# ---------------------------------------------------------------------------
# Display helpers — Plotly charts
# ---------------------------------------------------------------------------
def _chart_los_by_severity(agg: dict, num_seeds: int, label: str = "") -> go.Figure:
    """Bar chart: Mean Length of Stay by Severity (1-5)."""
    metric = agg["mean_length_of_stay_by_severity"]
    sev = list(range(1, 6))
    means = [metric[s][0] for s in sev]
    stds = [metric[s][1] for s in sev]

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=[f"ESI {s}" for s in sev],
            y=means,
            error_y=dict(type="data", array=stds, visible=(num_seeds > 1)),
            marker_color=SEVERITY_COLORS,
            text=[f"{m:.1f}" for m in means],
            textposition="outside",
            textfont=dict(size=12),
        )
    )
    title = "Mean Length of Stay by Severity"
    if label:
        title += f" — {label}"
    fig.update_layout(
        **_BASE_LAYOUT,
        title=dict(text=title, font=dict(size=15)),
        yaxis_title="Minutes",
        showlegend=False,
    )
    return fig


def _chart_compliance_by_severity(agg: dict, num_seeds: int, label: str = "") -> go.Figure:
    """Bar chart: Delay Compliance Rate by Severity (1-5)."""
    metric = agg["delay_compliance_by_severity"]
    sev = list(range(1, 6))
    means = [metric[s][0] * 100 for s in sev]
    stds = [metric[s][1] * 100 for s in sev]

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=[f"Code {s}" for s in sev],
            y=means,
            error_y=dict(type="data", array=stds, visible=(num_seeds > 1)),
            marker_color=SEVERITY_COLORS,
            text=[f"{m:.1f}%" for m in means],
            textposition="outside",
            textfont=dict(size=12),
        )
    )
    title = "Delay Compliance Rate by Gravity Code"
    if label:
        title += f" — {label}"
    fig.update_layout(
        **_BASE_LAYOUT,
        title=dict(text=title, font=dict(size=15)),
        yaxis_title="Compliance (%)",
        yaxis_range=[0, 115],  # Room for labels
        showlegend=False,
    )
    return fig


def _chart_resource_utilization(
    agg: dict, num_seeds: int, label: str = ""
) -> go.Figure:
    """Horizontal bar chart: resource utilization percentages."""
    resources = list(agg["resource_utilization"].keys())
    means = [agg["resource_utilization"][r][0] * 100 for r in resources]
    stds = [agg["resource_utilization"][r][1] * 100 for r in resources]
    pretty = [r.replace("_", " ").title() for r in resources]

    bar_color = POLICY_COLORS.get(label, COLOR_STATIC)

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            y=pretty,
            x=means,
            orientation="h",
            error_x=dict(type="data", array=stds, visible=(num_seeds > 1)),
            marker_color=bar_color,
            text=[f"{m:.1f}%" for m in means],
            textposition="outside",
            textfont=dict(size=12),
        )
    )
    title = "Resource Utilization"
    if label:
        title += f" — {label}"
    fig.update_layout(
        **_BASE_LAYOUT,
        title=dict(text=title, font=dict(size=15)),
        xaxis_title="Utilization (%)",
        xaxis_range=[0, max(means) * 1.25 if means else 100],
        showlegend=False,
    )
    return fig


def _chart_queue_over_time(
    traces_data: dict[str, tuple[np.ndarray, np.ndarray]],
) -> go.Figure:
    """Line chart: queue length over the simulation horizon."""
    fig = go.Figure()

    for name, (time_grid, avg_queue) in traces_data.items():
        hours = time_grid / 60.0
        color = POLICY_COLORS.get(name, COLOR_STATIC)
        fig.add_trace(
            go.Scatter(
                x=hours,
                y=avg_queue,
                mode="lines",
                name=name,
                line=dict(color=color, width=2.5),
                fill="tozeroy",
                fillcolor=_hex_to_rgba(color, 0.12),
            )
        )

    fig.update_layout(
        **{**_BASE_LAYOUT, "height": 420},
        title=dict(
            text="ED Bed Queue Length Over Time",
            font=dict(size=15),
        ),
        xaxis_title="Time (hours)",
        yaxis_title="Queue Length (mean across seeds)",
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="right",
            x=1,
        ),
        hovermode="x unified",
    )
    return fig


def _baseline_patient_volume(config: SimulationConfig) -> float:
    """Estimate the baseline patient count for the selected scenario."""
    return max(1.0, config.morning_arrival_rate_per_hour * (config.run_length / 60.0) / 2.0 + config.evening_arrival_rate_per_hour * (config.run_length / 60.0) / 2.0)


def _apply_patient_volume(config: SimulationConfig, patient_volume: int) -> SimulationConfig:
    """Scale arrival rates to approximate a target total patient volume."""
    baseline = _baseline_patient_volume(config)
    if baseline <= 0 or patient_volume <= 0:
        return config
    scale = patient_volume / baseline
    return replace(
        config,
        morning_arrival_rate_per_hour=config.morning_arrival_rate_per_hour * scale,
        evening_arrival_rate_per_hour=config.evening_arrival_rate_per_hour * scale,
    )


def _resource_utilization_means(agg: dict) -> dict[str, float]:
    """Return the mean utilization for each resource in a summary aggregate."""
    return {
        name: values[0] for name, values in agg.get("resource_utilization", {}).items()
    }


def _occupancy_ratio(occupied: float, capacity: float) -> float:
    if capacity <= 0:
        return 0.0
    return max(0.0, min(1.0, occupied / capacity))


def _occupancy_color(ratio: float) -> str:
    if ratio < 0.5:
        return "#2ca25f"
    if ratio <= 0.8:
        return "#f4b400"
    return "#d93c3c"


def _pathway_node_svg(
    x: int,
    y: int,
    label: str,
    occupied: float,
    capacity: float,
    width: int = 148,
    height: int = 124,
    highlighted: bool = False,
    arrow: str | None = None,
) -> str:
    ratio = _occupancy_ratio(occupied, capacity)
    color = _occupancy_color(ratio)
    accent = "#d9a441" if highlighted else color
    fill = _hex_to_rgba(color, 0.18)
    text_label = f"{label}: {occupied:.0f}/{capacity:.0f}" if capacity else f"{label}: {occupied:.0f}"
    arrow_label = "" if not arrow else f'<text x="{x + width - 26}" y="{y + 18}" text-anchor="middle" fill="#1f2937" font-size="18" font-weight="700">{arrow}</text>'
    return f'''
        <g>
            <rect x="{x}" y="{y}" width="{width}" height="{height}" rx="16" fill="{fill}" stroke="{accent}" stroke-width="{3 if highlighted else 2}" />
            <text x="{x + width/2}" y="{y + 28}" text-anchor="middle" font-size="18" font-weight="700" fill="#0f172a">{label}</text>
            <text x="{x + width/2}" y="{y + 56}" text-anchor="middle" font-size="15" font-weight="600" fill="#0f172a">{text_label}</text>
            <rect x="{x + 12}" y="{y + 70}" width="{width - 24}" height="14" rx="7" fill="#e2e8f0" />
            <rect x="{x + 12}" y="{y + 70}" width="{(width - 24) * ratio}" height="14" rx="7" fill="{color}" />
            <text x="{x + width/2}" y="{y + 104}" text-anchor="middle" font-size="12" fill="#374151">{int(ratio * 100)}% occupied</text>
            {arrow_label}
        </g>
    '''


def _pathway_svg_for_result(
    result: dict,
    title: str,
    comparison: bool = False,
    other_result: dict | None = None,
) -> str:
    """Render an SVG summary of the ED patient pathway for one or two policies."""
    resource_util = result.get("resource_utilization", {})
    summary = result.get("summary", {})

    def _occupancy(name: str, capacity: float) -> float:
        value = resource_util.get(name, 0.0)
        if isinstance(value, dict):
            value = 0.0
        if not isinstance(value, (int, float)):
            value = 0.0
        return value * capacity

    node_map = {
        "Inscription/Paiement": _occupancy("inscription_desks", 2) * 0.5 + _occupancy("payment_desks", 2) * 0.5,
        "TRI": _occupancy("triage_nurses", 3),
        "SAUV": _occupancy("sauv_beds", 4),
        "BOX": _occupancy("box_medecin", 4),
        "DESK": _occupancy("desk_beds", 10),
        "UHD": _occupancy("uhd_beds", 6),
        "USR": _occupancy("usr_beds", 5),
    }

    if other_result is not None:
        other_util = other_result.get("resource_utilization", {})
        def _other_occ(name: str, capacity: float) -> float:
            value = other_util.get(name, 0.0)
            if not isinstance(value, (int, float)):
                return 0.0
            return value * capacity
        other_map = {
            "Inscription/Paiement": _other_occ("inscription_desks", 2) * 0.5 + _other_occ("payment_desks", 2) * 0.5,
            "TRI": _other_occ("triage_nurses", 3),
            "SAUV": _other_occ("sauv_beds", 4),
            "BOX": _other_occ("box_medecin", 4),
            "DESK": _other_occ("desk_beds", 10),
            "UHD": _other_occ("uhd_beds", 6),
            "USR": _other_occ("usr_beds", 5),
        }
    else:
        other_map = {}

    units = [
        ("Inscription/Paiement", 2),
        ("TRI", 3),
        ("SAUV", 4),
        ("BOX", 4),
        ("DESK", 10),
        ("UHD", 6),
        ("USR", 5),
    ]

    nodes = []
    for idx, (name, capacity) in enumerate(units):
        x = 30 + idx * 155
        y = 35
        main_value = node_map.get(name, 0.0)
        other_value = other_map.get(name, 0.0) if other_result else None
        ratio = _occupancy_ratio(main_value, capacity)
        if other_result is not None:
            other_ratio = _occupancy_ratio(other_value, capacity)
            divergence = abs(ratio - other_ratio) > 0.2
            arrow = "↑" if main_value > (other_value or 0.0) else "↓" if other_value is not None else None
        else:
            divergence = False
            arrow = None
        node_svg = _pathway_node_svg(
            x=x,
            y=y,
            label=name,
            occupied=main_value,
            capacity=float(capacity),
            highlighted=divergence,
            arrow=arrow if divergence else None,
        )
        nodes.append(node_svg)

    spacer = 10
    arrows = []
    for idx in range(len(units) - 1):
        x0 = 30 + idx * 155 + 148
        x1 = 30 + (idx + 1) * 155
        arrows.append(f'<line x1="{x0}" y1="82" x2="{x1}" y2="82" stroke="#718096" stroke-width="3" marker-end="url(#arrowhead)" />')

    comparison_label = ''
    if comparison:
        comparison_label = f'<text x="{(30 + 7 * 155) / 2}" y="20" font-size="16" font-weight="700" fill="#0f172a" text-anchor="middle">{title}</text>'
    else:
        comparison_label = f'<text x="{(30 + 6 * 155 + 148) / 2}" y="20" font-size="16" font-weight="700" fill="#0f172a" text-anchor="middle">{title}</text>'

    return f'''
    <svg width="1100" height="180" viewBox="0 0 1100 180" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="{title}">
      <defs>
        <marker id="arrowhead" markerWidth="10" markerHeight="8" refX="8" refY="4" orient="auto">
          <polygon points="0 0, 10 4, 0 8" fill="#718096" />
        </marker>
      </defs>
      <rect x="0" y="0" width="1100" height="180" fill="white" rx="12" />
      {comparison_label}
      {''.join(arrows)}
      {''.join(nodes)}
    </svg>
    '''


# ---------------------------------------------------------------------------
# Custom CSS
# ---------------------------------------------------------------------------
_CUSTOM_CSS = """
<style>
/* Card-style metric containers — layout only, colours from theme */
div[data-testid="stMetric"] {
    border-radius: 12px;
    padding: 14px 18px;
}
div[data-testid="stMetric"] label {
    font-weight: 600 !important;
    font-size: 0.82rem !important;
    letter-spacing: 0.3px;
}
div[data-testid="stMetric"] div[data-testid="stMetricValue"] {
    font-size: 1.55rem !important;
    font-weight: 700 !important;
}
div[data-testid="stMetric"] div[data-testid="stMetricDelta"] {
    font-size: 0.78rem !important;
}

/* Section dividers */
hr {
    border: none;
    margin: 1.8rem 0;
}

/* Run button accent */
section[data-testid="stSidebar"] button[kind="primary"],
section[data-testid="stSidebar"] button {
    background: linear-gradient(135deg, #4C78A8 0%, #3b6b9a 100%) !important;
    color: white !important;
    border: none !important;
    font-weight: 600 !important;
    border-radius: 8px !important;
    transition: transform 0.15s ease, box-shadow 0.15s ease !important;
}
section[data-testid="stSidebar"] button:hover {
    transform: translateY(-1px) !important;
    box-shadow: 0 4px 12px rgba(76, 120, 168, 0.35) !important;
}

/* Column header badges */
.policy-badge {
    display: inline-block;
    padding: 4px 14px;
    border-radius: 20px;
    font-weight: 600;
    font-size: 0.85rem;
    letter-spacing: 0.4px;
}
.policy-badge.static  { background: #4C78A822; color: #4C78A8; }
.policy-badge.adaptive { background: #72B7B222; color: #4a9a96; }
.policy-badge.llm { background: #B07AA122; color: #B07AA1; }
</style>
"""


import json
import os
import re

def _get_cache_sim_data_json(limit=20) -> str:
    path = 'results/bai_validated_cache.jsonl'
    if not os.path.exists(path):
        return "null"
    pts = []
    t = 0
    with open(path, 'r', encoding='utf-8') as f:
        for i, line in enumerate(f):
            if i >= limit: break
            data = json.loads(line)
            sk = data.get('state_key', [])
            if len(sk) != 7: continue
            sev, qb, sauv, box, desk, uhd, usr = sk
            resp = data.get('response', {})
            pri = resp.get('priority', sev)
            rea = resp.get('reasoning', '')
            
            prompt = data.get('prompt', '')
            m_sla = re.search(r'SLA:\s*([\d\.]+)\s*minutes', prompt)
            sla = float(m_sla.group(1)) if m_sla else 0.0
            m_el = re.search(r'arrival:\s*([\d\.]+)\s*minutes', prompt)
            el = float(m_el.group(1)) if m_el else 0.0
            
            t += 12
            z_map = {1: 'SAUV', 2: 'BOX', 3: 'BOX', 4: 'DESK', 5: 'DESK'}
            z = z_map.get(sev, 'BOX')
            
            op = {'SAUV': sauv, 'BOX': box, 'DESK': desk, 'UHD': uhd, 'USR': usr}
            occ = {
                'SAUV': round(sauv / 100.0 * 5),
                'BOX': round(box / 100.0 * 15),
                'DESK': round(desk / 100.0 * 5),
                'UHD': round(uhd / 100.0 * 15),
                'USR': round(usr / 100.0 * 5)
            }
            
            q_map = {'0': 0, '1-3': 2, '4-7': 5, '8-12': 10, '13+': 15}
            q = q_map.get(qb, 0)
            
            pts.append({
                'id': i + 1, 't': t, 'sev': sev, 'sla': sla, 'el': el, 'qb': qb,
                'op': op, 'occ': occ, 'q': q, 'key': str(sk), 'pri': pri,
                'rea': rea, 'hit': False, 'z': z, 'svc': 60, 'esc': pri < sev
            })
    return json.dumps(pts)

# ---------------------------------------------------------------------------
# Live animated triage simulation (self-contained HTML/JS)
# ---------------------------------------------------------------------------
def _live_simulation_html(sim_data_json: str = None) -> str:
    sim_data_js = f"let sim_data_inject = {sim_data_json};" if sim_data_json else "let sim_data_inject = null;"
    
    html = """<!DOCTYPE html>
<html lang="fr">
<head><meta charset="UTF-8">
<style>
*{box-sizing:border-box;margin:0;padding:0;font-family:'Segoe UI',system-ui,sans-serif}
body{background:#0f172a;color:#e2e8f0;padding:10px}
.sim-header{display:flex;align-items:center;justify-content:space-between;background:#1e293b;border:1px solid #334155;border-radius:12px;padding:10px 16px;margin-bottom:10px}
.sim-title{font-size:.9rem;font-weight:700;color:#f8fafc}
.sim-status{font-size:.72rem;color:#94a3b8;margin-top:2px}
.controls{display:flex;gap:6px;align-items:center}
.btn{background:#334155;border:1px solid #475569;color:#e2e8f0;padding:5px 10px;border-radius:7px;cursor:pointer;font-size:.75rem;transition:all .15s}
.btn:hover,.btn.active{background:#4C78A8;border-color:#4C78A8}
.slbl{font-size:.7rem;color:#94a3b8}
select{background:#334155;border:1px solid #475569;color:#e2e8f0;padding:4px 7px;border-radius:7px;font-size:.75rem;cursor:pointer}
.prog-bar{height:3px;background:#334155;border-radius:2px;margin-bottom:10px}
.prog-fill{height:100%;background:linear-gradient(90deg,#4C78A8,#22c55e);border-radius:2px;transition:width .5s ease;width:0%}
.main-grid{display:grid;grid-template-columns:1fr 1.7fr 1fr;gap:10px;margin-bottom:10px}
.card{background:#1e293b;border:1px solid #334155;border-radius:12px;padding:12px}
.card-title{font-size:.65rem;font-weight:700;text-transform:uppercase;letter-spacing:.08em;color:#94a3b8;margin-bottom:8px}
.queue-list{display:flex;flex-direction:column;gap:5px;min-height:180px}
.pt{display:flex;align-items:center;gap:7px;background:#0f172a;border:1px solid #334155;border-radius:8px;padding:5px 9px;animation:slideIn .3s ease;transition:all .3s}
.pt.active{border-color:#4C78A8;background:#1e3a5f}
.pt.done{opacity:.35}
.sdot{width:10px;height:10px;border-radius:50%;flex-shrink:0}
.pid{font-size:.7rem;font-weight:700;color:#e2e8f0}
.pinfo{font-size:.6rem;color:#94a3b8}
.pbadge{margin-left:auto;background:#4C78A8;color:#fff;border-radius:5px;padding:1px 5px;font-size:.65rem;font-weight:700;opacity:0;transition:opacity .3s}
.pbadge.show{opacity:1}
.pbadge.esc{background:#f97316}
.brain-icon{font-size:1.8rem;text-align:center;margin-bottom:4px}
.step-dots{display:flex;gap:5px;justify-content:center;margin-bottom:8px}
.sdot2{width:7px;height:7px;border-radius:50%;background:#334155;transition:background .3s}
.sdot2.active{background:#4C78A8}
.sdot2.done{background:#22c55e}
.sbox{border-radius:9px;padding:9px;margin-bottom:6px;font-size:.72rem;min-height:50px;border:1px solid transparent;transition:all .4s}
.sbox.off{background:#0f172a;border-color:#334155;color:#475569}
.sbox.on{background:#1e3a5f;border-color:#4C78A8;color:#e2e8f0}
.sbox.hit{background:#14532d;border-color:#22c55e;color:#bbf7d0}
.sbox.miss{background:#450a0a;border-color:#ef4444;color:#fecaca}
.sbox.ok{background:#1c3a1a;border-color:#22c55e;color:#bbf7d0}
.slabel{font-weight:700;margin-bottom:3px;font-size:.72rem}
.sval{color:#94a3b8;font-size:.67rem}
.rbox{background:#0f172a;border:1px solid #334155;border-radius:7px;padding:7px;font-size:.67rem;color:#94a3b8;font-style:italic;min-height:36px;transition:all .4s}
.zone-row{margin-bottom:7px}
.zone-hdr{display:flex;justify-content:space-between;margin-bottom:2px}
.zname{font-size:.68rem;font-weight:600}
.zpct{font-size:.68rem;color:#94a3b8}
.ztrack{height:7px;background:#0f172a;border-radius:4px;overflow:hidden}
.zfill{height:100%;border-radius:4px;transition:width .6s ease}
.qmeter{margin-top:12px;padding-top:10px;border-top:1px solid #334155;text-align:center}
.qcount{font-size:1.6rem;font-weight:800;color:#4C78A8;transition:all .3s}
.qcount.hi{color:#f97316}
.qcount.vhi{color:#ef4444}
.stats-row{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;background:#1e293b;border:1px solid #334155;border-radius:12px;padding:10px}
.sitem{text-align:center}
.sval2{font-size:1.2rem;font-weight:800;color:#4C78A8;transition:all .3s}
.slabel2{font-size:.6rem;color:#94a3b8;text-transform:uppercase;letter-spacing:.05em}
@keyframes slideIn{from{opacity:0;transform:translateX(-8px)}to{opacity:1;transform:translateX(0)}}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.45}}
.pulsing{animation:pulse .7s infinite}
</style></head>
<body>

<div class="sim-header">
  <div>
    <div class="sim-title">🏥 Emergency Department — Live Triage Simulation</div>
    <div class="sim-status" id="status-text">Generating simulation…</div>
  </div>
  <div class="controls">
    <span class="slbl">Speed:</span>
    <select id="spd" onchange="setSpd(this.value)">
      <option value="2">0.5×</option>
      <option value="1" selected>1×</option>
      <option value="0.5">2×</option>
      <option value="0.25">4×</option>
    </select>
    <button class="btn active" id="btn-play" onclick="togglePlay()">⏸ Pause</button>
    <button class="btn" onclick="resetSim()">🔄 Reset</button>
  </div>
</div>
<div class="prog-bar"><div class="prog-fill" id="prog"></div></div>

<div class="main-grid">
  <!-- LEFT: Queue -->
  <div class="card">
    <div class="card-title">🚶 Arrival Queue</div>
    <div class="queue-list" id="qlist">
      <div style="color:#475569;font-size:.72rem;text-align:center;margin-top:16px">Waiting for first patient…</div>
    </div>
  </div>

  <!-- CENTER: LLM Brain -->
  <div class="card">
    <div class="card-title">🤖 LLM Triage Brain</div>
    <div class="brain-icon" id="bicon">🧠</div>
    <div class="step-dots">
      <div class="sdot2" id="d0"></div><div class="sdot2" id="d1"></div>
      <div class="sdot2" id="d2"></div><div class="sdot2" id="d3"></div>
    </div>
    <div class="sbox off" id="s0"><div class="slabel">Step 1 — Patient Info</div><div class="sval" id="s0v">Waiting…</div></div>
    <div class="sbox off" id="s1"><div class="slabel">Step 2 — Build State Key</div><div class="sval" id="s1v">Queue + occupancy snapshot</div></div>
    <div class="sbox off" id="s2"><div class="slabel">Step 3 — Cache Lookup</div><div class="sval" id="s2v">Checking known states…</div></div>
    <div class="sbox off" id="s3"><div class="slabel">Step 4 — Priority Decision</div><div class="sval" id="s3v">Awaiting decision…</div></div>
    <div class="rbox" id="rbox">LLM reasoning will appear here…</div>
  </div>

  <!-- RIGHT: Occupancy -->
  <div class="card">
    <div class="card-title">🏥 ED Zone Occupancy</div>
    <div id="zones"></div>
    <div class="qmeter">
      <div class="card-title" style="justify-content:center">Queue Backlog</div>
      <div class="qcount" id="qcount">0</div>
      <div style="font-size:.62rem;color:#94a3b8">patients waiting</div>
    </div>
  </div>
</div>

<div class="stats-row">
  <div class="sitem"><div class="sval2" id="st-served">0</div><div class="slabel2">Patients Triaged</div></div>
  <div class="sitem"><div class="sval2" id="st-los">—</div><div class="slabel2">Mean LOS (min)</div></div>
  <div class="sitem"><div class="sval2" id="st-cache">0%</div><div class="slabel2">Cache Hit Rate</div></div>
  <div class="sitem"><div class="sval2" id="st-esc">0</div><div class="slabel2">Escalated 🔺</div></div>
</div>

<script>
const CFG={sevDist:[.05,.10,.30,.35,.20],sla:{1:5,2:10,3:30,4:60,5:120},
  caps:{SAUV:6,BOX:10,DESK:8,UHD:12,USR:15},svc:{1:180,2:120,3:90,4:60,5:30},
  route:{1:'SAUV',2:'BOX',3:'DESK',4:'UHD',5:'USR'},n:20};
const SC={1:'#ef4444',2:'#f97316',3:'#eab308',4:'#22c55e',5:'#6b7280'};
const SL={1:'Réanimation 🔴',2:'Urgence Haute 🟠',3:'Urgence 🟡',4:'Semi-Urgent 🟢',5:'Non-Urgent ⚪'};
const ZC={SAUV:'#ef4444',BOX:'#f97316',DESK:'#eab308',UHD:'#22c55e',USR:'#6b7280'};
const ZN={SAUV:'SAUV (Resus)',BOX:'Doctor Box',DESK:'DESK',UHD:'UHD',USR:'USR'};

let sim=[],cur=-1,playing=true,spd=1;
let stats={served:0,los:0,hits:0,dec:0,esc:0};
let seed=42;
/* SIM_DATA_JS_INJECT */
function rng(){seed=(seed*1664525+1013904223)&0xffffffff;return(seed>>>0)/0xffffffff;}

function genSim(){
  const pts=[],occ={SAUV:0,BOX:0,DESK:0,UHD:0,USR:0},cache={};
  let t=0,q=0;
  for(let i=0;i<CFG.n;i++){
    t+=Math.max(3,Math.round(-12*Math.log(rng()+.01)));
    let r=rng(),sev=5,c=0;
    for(let s=1;s<=5;s++){c+=CFG.sevDist[s-1];if(r<c){sev=s;break;}}
    const sla=CFG.sla[sev],el=Math.round(rng()*sla*.45);
    const qb=q===0?'0':q<=3?'1-3':q<=7?'4-7':q<=12?'8-12':'13+';
    const op={};
    for(const[z,cap]of Object.entries(CFG.caps))op[z]=Math.round(occ[z]/cap*10)*10;
    const key=`${sev}_${qb}_${op.SAUV}_${op.BOX}_${op.DESK}_${op.UHD}_${op.USR}`;
    let pri,rea,hit;
    if(cache[key]){({pri,rea}=cache[key]);hit=true;}
    else{
      const cong=q>=4||op.BOX>=70||op.SAUV>=80;
      const risk=el>sla*.45;
      if(cong&&risk&&sev>1){
        pri=Math.max(1,sev-1);
        rea=`⬆️ ESCALATED: Queue ${qb}, Box ${op.BOX}% — ${el}/${sla}min SLA risk. Priority raised ${sev}→${pri}.`;
      }else{
        pri=sev;
        rea=`✅ Priority = clinical severity ${sev}. Queue ${qb}, Box ${op.BOX}%. SLA: ${el}/${sla}min — no escalation needed.`;
      }
      cache[key]={pri,rea};hit=false;
    }
    const z=CFG.route[sev];
    occ[z]=Math.min(occ[z]+1,CFG.caps[z]);
    q=Math.max(0,q+(rng()>.45?1:-1));
    pts.push({id:i+1,t,sev,sla,el,qb,op:{...op},occ:{...occ},q,key,pri,rea,hit,z,
      svc:Math.round(CFG.svc[sev]*(.65+rng()*.7)),esc:pri<sev});
  }
  return pts;
}

function buildZones(){
  document.getElementById('zones').innerHTML=
    Object.keys(CFG.caps).map(z=>`
      <div class="zone-row">
        <div class="zone-hdr">
          <span class="zname" style="color:${ZC[z]}">${ZN[z]}</span>
          <span class="zpct" id="zp-${z}">0%</span>
        </div>
        <div class="ztrack"><div class="zfill" id="zb-${z}" style="width:0%;background:${ZC[z]}"></div></div>
      </div>`).join('');
}

function updateZones(occ){
  for(const[z,cap]of Object.entries(CFG.caps)){
    const p=Math.round(occ[z]/cap*100);
    document.getElementById(`zb-${z}`).style.width=p+'%';
    document.getElementById(`zp-${z}`).textContent=p+'%';
  }
}

function updateQ(n){
  const el=document.getElementById('qcount');
  el.textContent=n;
  el.className='qcount'+(n>=8?' vhi':n>=4?' hi':'');
}

function updStats(){
  document.getElementById('st-served').textContent=stats.served;
  document.getElementById('st-los').textContent=stats.served>0?Math.round(stats.los/stats.served):'—';
  document.getElementById('st-cache').textContent=stats.dec>0?Math.round(stats.hits/stats.dec*100)+'%':'0%';
  document.getElementById('st-esc').textContent=stats.esc;
}

function addToken(p){
  const list=document.getElementById('qlist');
  const ph=list.querySelector('[data-ph]');
  if(ph)ph.remove();
  const d=document.createElement('div');
  d.className='pt';d.id='pt-'+p.id;
  d.innerHTML=`<div class="sdot" style="background:${SC[p.sev]}"></div>
    <div><div class="pid">P${p.id}</div><div class="pinfo">${SL[p.sev]}</div></div>
    <div class="pbadge" id="pb-${p.id}">P${p.pri}</div>`;
  list.appendChild(d);
  const all=list.querySelectorAll('.pt');
  if(all.length>6)all[0].remove();
}

function sc(i,cls){document.getElementById('s'+i).className='sbox '+cls;}
function sv(i,h){document.getElementById('s'+i+'v').innerHTML=h;}
function sd(i,s){document.getElementById('d'+i).className='sdot2 '+s;}
function rdots(){for(let i=0;i<4;i++){sd(i,'');sc(i,'off');}}

const T=(ms)=>new Promise(r=>setTimeout(r,ms*spd));

async function animPt(p){
  const tok=document.getElementById('pt-'+p.id);
  if(tok)tok.classList.add('active');
  document.getElementById('status-text').textContent=
    `Patient #${p.id} | SEV ${p.sev} | Sim time: ${p.t} min`;
  document.getElementById('bicon').className='brain-icon pulsing';
  rdots();

  // Step 1
  sd(0,'active');sc(0,'on');
  sv(0,`Severity: <strong style="color:${SC[p.sev]}">${SL[p.sev]}</strong><br>
    SLA: <strong>${p.sla} min</strong> | Elapsed: <strong>${p.el} min</strong> | Est. LOS: <strong>~${p.svc} min</strong>`);
  await T(900);

  // Step 2
  sd(0,'done');sd(1,'active');sc(1,'on');
  sv(1,`Queue bucket: <strong>${p.qb}</strong> | ${
    Object.entries(p.op).map(([z,v])=>`${z}:<strong>${v}%</strong>`).join(' | ')
  }<br><span style="color:#475569;font-size:.62rem">Key: ${p.key.substring(0,36)}…</span>`);
  await T(900);

  // Step 3 — cache
  sd(1,'done');sd(2,'active');sc(2,'on');
  sv(2,'<span class="pulsing">🔍 Searching cache…</span>');
  await T(750);
  if(p.hit){
    sc(2,'hit');sv(2,'✅ <strong>CACHE HIT!</strong> Reusing stored decision — no API call needed.');
  }else{
    sc(2,'miss');sv(2,'❌ <strong>CACHE MISS</strong> — forwarding to Gemini LLM…');
  }
  await T(650);

  // Step 4 — decision
  sd(2,'done');sd(3,'active');sc(3,'on');
  if(!p.hit){sv(3,'<span class="pulsing">🤖 Gemini is reasoning…</span>');await T(1100);}
  const eBadge=p.esc
    ?`<span style="background:#f97316;color:#fff;border-radius:4px;padding:1px 5px;font-size:.67rem;margin-left:4px">⬆️ ESCALATED</span>`
    :`<span style="background:#22c55e;color:#fff;border-radius:4px;padding:1px 5px;font-size:.67rem;margin-left:4px">✓ Normal</span>`;
  sc(3,'ok');
  sv(3,`Priority: <strong style="font-size:1.05rem">${p.pri}</strong>${eBadge}<br>
    Zone: <strong style="color:${ZC[p.z]}">${ZN[p.z]}</strong>${p.hit?' <span style="color:#22c55e;font-size:.62rem">(from cache)</span>':''}`);
  document.getElementById('rbox').innerHTML=`<em>"${p.rea}"</em>`;
  document.getElementById('bicon').className='brain-icon';
  document.getElementById('bicon').textContent='🧠';
  sd(3,'done');

  const badge=document.getElementById('pb-'+p.id);
  if(badge){badge.textContent='P'+p.pri;badge.className='pbadge show'+(p.esc?' esc':'');}

  updateZones(p.occ);updateQ(p.q);
  stats.served++;stats.los+=p.svc;
  if(p.hit)stats.hits++;stats.dec++;
  if(p.esc)stats.esc++;
  updStats();
  if(tok){tok.classList.remove('active');tok.classList.add('done');}
  await T(500);
}

async function run(){
  for(let i=Math.max(0,cur);i<sim.length;i++){
    if(!playing){cur=i;return;}
    cur=i;
    document.getElementById('prog').style.width=((i+1)/sim.length*100)+'%';
    addToken(sim[i]);
    await animPt(sim[i]);
    await T(350);
  }
  document.getElementById('status-text').textContent=`✅ Simulation complete — ${sim.length} patients triaged`;
  document.getElementById('btn-play').textContent='🔄 Replay';
  document.getElementById('btn-play').className='btn';
  playing=false;
}

function togglePlay(){
  const btn=document.getElementById('btn-play');
  if(cur>=sim.length-1&&!playing){resetSim();return;}
  playing=!playing;
  btn.textContent=playing?'⏸ Pause':'▶ Play';
  btn.className='btn'+(playing?' active':'');
  if(playing)run();
}

function setSpd(v){spd=parseFloat(v);}

function resetSim(){
  playing=false;cur=0;
  stats={served:0,los:0,hits:0,dec:0,esc:0};
  if (sim_data_inject) {
    sim = sim_data_inject;
  } else {
    seed=42;sim=genSim();
  }
  document.getElementById('qlist').innerHTML=
    '<div data-ph style="color:#475569;font-size:.72rem;text-align:center;margin-top:16px">Waiting for first patient…</div>';
  rdots();
  document.getElementById('rbox').innerHTML='LLM reasoning will appear here…';
  document.getElementById('bicon').textContent='🧠';
  document.getElementById('bicon').className='brain-icon';
  document.getElementById('status-text').textContent='Ready to simulate';
  document.getElementById('prog').style.width='0%';
  updateZones({SAUV:0,BOX:0,DESK:0,UHD:0,USR:0});updateQ(0);updStats();
  const btn=document.getElementById('btn-play');
  btn.textContent='⏸ Pause';btn.className='btn active';
  playing=true;run();
}

buildZones();resetSim();
</script>
</body>
</html>
"""
    return html.replace("/* SIM_DATA_JS_INJECT */", sim_data_js)


# ---------------------------------------------------------------------------
# Main application
# ---------------------------------------------------------------------------
def main() -> None:

    st.set_page_config(
        page_title="ED Operations & Simulation",
        page_icon="🏥",
        layout="wide",
    )

    with st.sidebar:
        st.markdown("### 🔀 Navigation Mode")
        app_mode = st.radio(
            "Mode",
            ["Live Operations", "Simulation"],
            index=0,
            label_visibility="collapsed",
        )
        st.markdown("---")

    if app_mode == "Live Operations":
        from live.live_dashboard import render_live_dashboard
        render_live_dashboard()
        return

    st.markdown(_CUSTOM_CSS, unsafe_allow_html=True)

    # ---- Header ----
    st.title("🏥 Emergency Department Simulation Dashboard")
    st.caption(
        "This dashboard runs the ED discrete-event simulation under different "
        "scenarios and triage policies, comparing static severity-based routing "
        "against LLM-driven priority assignment."
    )

    # ---- Sidebar ----
    with st.sidebar:
        st.header("⚙️ Simulation Controls")

        scenario_name = list(SCENARIO_MAP.keys())[0]
        policy_choice = st.radio(
            "Triage Policy",
            ["AI Dynamic Agents (Replay)"],
            help=(
                "**Static** — priority equals severity.  "
                "**AI Dynamic Agents** — replays triage, clinical routing, and resource allocation decisions."
            ),
        )

        llm_provider = "Gemini"
        replay_mode = True
        if policy_choice in {"LLM-Based", "AI Dynamic Agents (Replay)"}:
            llm_provider = st.radio(
                "LLM Provider",
                LLM_PROVIDER_OPTIONS,
                horizontal=True,
                help="Choose the model backend used for LLM triage decisions.",
            )
            replay_mode = st.checkbox(
                "Replay Mode (use cached LLM decisions, no live API calls)",
                value=True,
            )
            if not replay_mode and policy_choice == "LLM-Based":
                st.warning("This will make live API calls and may hit daily quota limits.")
            if policy_choice == "AI Dynamic Agents (Replay)":
                if replay_mode:
                    st.caption("Uses dedicated clinical-routing and resource-allocation replay caches when available.")
                else:
                    st.warning("This will make Gemini calls for triage, routing, and resource allocation.")

        base_cfg = SCENARIO_MAP[scenario_name]
        patient_volume = int(round(_baseline_patient_volume(base_cfg)))
        config = _apply_patient_volume(base_cfg, patient_volume)

        if policy_choice == "Static":
            num_seeds = st.slider(
                "Number of Seeds",
                min_value=1,
                max_value=30,
                value=10,
                help="More seeds → tighter confidence but longer runtime.",
            )
        elif policy_choice == "LLM-Based":
            num_seeds = 1

        run_clicked = st.button("🚀 Run Simulation", use_container_width=True)



    # ---- Run simulations when the button is pressed ----
    if run_clicked:
        config = _apply_patient_volume(SCENARIO_MAP[scenario_name], patient_volume)
        policy_label = "Static" if policy_choice == "Static" else "LLM-Based"

        if policy_choice == "Static":
            progress = st.progress(0, text="Running Static policy…")
            results, traces, _ = _run_multi_seed(config, "Static", num_seeds)
            progress.progress(100, text="Static run complete")
            progress.empty()
            st.session_state["sim_data"] = {
                "mode": "single",
                "policy": "Static",
                "provider": None,
                "num_seeds": num_seeds,
                "config": config,
                "agg": _aggregate(results),
                "traces": traces,
                "cache_stats": {},
            }
            st.session_state["static_run"] = {
                "policy": "Static",
                "provider": None,
                "num_seeds": num_seeds,
                "config": config,
                "agg": _aggregate(results),
                "traces": traces,
            }
            st.session_state["llm_run"] = st.session_state.get("llm_run")
        elif policy_choice == "LLM-Based":
            progress = st.progress(0, text=f"Running {llm_provider} LLM policy…")
            results = []
            traces = []
            cache_stats = {"cache_hits": 0, "cache_misses": 0, "fallback_count": 0}
            provider_name = llm_provider
            for i in range(num_seeds):
                res, tr, c_stats = _run_multi_seed(
                    config,
                    "Gemini" if provider_name == "Gemini" else "B.AI",
                    1,
                    replay_mode=replay_mode,
                )
                results.extend(res)
                traces.extend(tr)
                cache_stats["cache_hits"] += c_stats.get("cache_hits", 0)
                cache_stats["cache_misses"] += c_stats.get("cache_misses", 0)
                cache_stats["fallback_count"] += c_stats.get("fallback_count", 0)
            progress.progress(100, text=f"{provider_name} LLM run complete")
            progress.empty()
            agg = _aggregate(results)
            if cache_stats["cache_hits"] + cache_stats["cache_misses"] > 0:
                cache_stats["hit_rate_percentage"] = round(100 * cache_stats["cache_hits"] / (cache_stats["cache_hits"] + cache_stats["cache_misses"]), 1)
            st.session_state["sim_data"] = {
                "mode": "single",
                "policy": "LLM-Based",
                "provider": provider_name,
                "num_seeds": num_seeds,
                "config": config,
                "agg": agg,
                "traces": traces,
                "cache_stats": cache_stats,
            }
            st.session_state["llm_run"] = {
                "policy": "LLM-Based",
                "provider": provider_name,
                "num_seeds": num_seeds,
                "config": config,
                "agg": agg,
                "traces": traces,
                "cache_stats": cache_stats,
            }
            st.session_state["static_run"] = st.session_state.get("static_run")
        else:
            run_label = "replay" if replay_mode else "live Gemini"
            progress = st.progress(0, text=f"Running {llm_provider} AI agents in {run_label} mode…")
            results, traces, cache_stats = _run_multi_seed(
                config,
                "AI Dynamic Agents",
                1,
                replay_mode=replay_mode,
                llm_provider=llm_provider,
            )
            progress.progress(100, text=f"AI dynamic-agent {run_label} run complete")
            progress.empty()
            st.session_state["sim_data"] = {
                "mode": "single",
                "policy": "AI Dynamic Agents (Replay)",
                "provider": llm_provider,
                "num_seeds": 1,
                "config": config,
                "agg": _aggregate(results),
                "traces": traces,
                "cache_stats": cache_stats,
                "patients": results[0].patients if results else [],
                "decision_events": getattr(results[0], "decision_events", []) if results else [],
            }
            st.session_state["dynamic_run"] = st.session_state["sim_data"]
            st.session_state["static_run"] = st.session_state.get("static_run")
            st.session_state["llm_run"] = st.session_state.get("llm_run")

    _tab_res, = st.tabs(["📊 Simulation Results"])

    with _tab_res:
        if "sim_data" not in st.session_state:
            st.info(
                "👈  Configure your simulation in the sidebar and click "
                "**Run Simulation** to see results."
            )
            return

        data = st.session_state["sim_data"]
        num_seeds = data["num_seeds"]
        config = data["config"]
        static_run = st.session_state.get("static_run")
        llm_run = st.session_state.get("llm_run")

        if static_run and llm_run:
            l_agg = llm_run["agg"]
            s_agg = static_run["agg"]
            s_traces = static_run["traces"]
            l_traces = llm_run["traces"]

            st.markdown(
                '<span class="policy-badge static">Static Policy</span> &nbsp;&nbsp;&nbsp; <span class="policy-badge llm">LLM-Based Policy</span>',
                unsafe_allow_html=True,
            )

            st.subheader("Static")
            _render_kpis(s_agg, num_seeds)
            st.subheader("LLM-Based")
            _render_kpis(l_agg, num_seeds, cache_stats=llm_run.get("cache_stats"))

            if False:
                st.divider()
    
                st.subheader("Visual Patient Pathway Comparison")
                static_pathway = {
                    "resource_utilization": _resource_utilization_means(s_agg),
                    "summary": s_agg,
                }
                llm_pathway = {
                    "resource_utilization": _resource_utilization_means(l_agg),
                    "summary": l_agg,
                }
                components.html(
                    _pathway_svg_for_result(static_pathway, "Static Pathway"),
                    height=220,
                    scrolling=False,
                )
                components.html(
                    _pathway_svg_for_result(llm_pathway, "LLM Pathway"),
                    height=220,
                    scrolling=False,
                )
    
                st.subheader("Pathway Comparison")
                components.html(
                    _pathway_svg_for_result(static_pathway, "Static vs LLM Comparison", comparison=True, other_result=llm_pathway),
                    height=220,
                    scrolling=False,
                )
    
                st.divider()
    
                st.subheader("Length of Stay by Severity – Static")
                st.plotly_chart(
                    _chart_los_by_severity(s_agg, num_seeds, "Static"),
                    use_container_width=True,
                )
                st.subheader("Length of Stay by Severity – LLM-Based")
                st.plotly_chart(
                    _chart_los_by_severity(l_agg, num_seeds, "LLM-Based"),
                    use_container_width=True,
                )
    
                st.subheader("Compliance by Severity – Static")
                st.plotly_chart(
                    _chart_compliance_by_severity(s_agg, num_seeds, "Static"),
                    use_container_width=True,
                )
                st.subheader("Compliance by Severity – LLM-Based")
                st.plotly_chart(
                    _chart_compliance_by_severity(l_agg, num_seeds, "LLM-Based"),
                    use_container_width=True,
                )
    
                s_grid, s_avg = _average_traces(s_traces, config.run_length)
                l_grid, l_avg = _average_traces(l_traces, config.run_length)

            st.divider()

            st.subheader("🧠 How LLM Dynamic Triage Works")
            st.markdown("""
The LLM‑based policy replaces fixed triage rules with a **real-time AI reasoning loop**.
For every new patient, it follows this decision chain:
""")

            col_a, col_b, col_c = st.columns(3)
            with col_a:
                st.info("""
**Step 1 — Build State Key**

The agent reads the patient's:
- Severity code (1–5)
- Time elapsed since arrival
- SLA target for that severity

And the ED congestion snapshot:
- Queue backlog bucket (0, 1–3, 4–7, 8–12, 13+)
- SAUV / Box / DESK / UHD / USR bed occupancies (rounded to nearest 10%)
""")
            with col_b:
                st.warning("""
**Step 2 — Cache Lookup**

The bucketed state is used as a **cache key**.

✅ **Cache Hit** → Reuse stored priority. No API call made.

❌ **Cache Miss** → Proceed to the LLM.

This is why the cache hit rate reflects how many decisions came from stored reasoning vs new LLM calls.
""")
            with col_c:
                st.success("""
**Step 3 — LLM or Fallback**

If no cache hit:
- A clinical prompt is sent to **Gemini** with the full ED state.
- Gemini returns a JSON priority (1–5) with reasoning.
- Priority is validated: it can only **escalate** (lower number), never de-escalate.
- Result is stored in the cache for future reuse.

⚠️ If the API fails → **Rule-Based fallback** is used.
""")

            st.markdown("#### 📊 Cache Decision Flow")
            st.markdown("""
```
Patient arrives
      │
      ▼
Build bucketed state key
(severity + queue range + % occupancies)
      │
      ▼
Cache hit? ──YES──► Return cached priority ──────────────────► Cache Hit ✅
      │
      NO
      │
      ▼
LLM API available? ──YES──► Send clinical prompt to Gemini
      │                           │
      NO                          ▼
      │                   Parse JSON priority
      │                           │
      │                    Validate bounds (1 ≤ p ≤ severity)
      │                           │
      │                    Store in cache
      │                           │
      └───────────────────────────┼──────► LLM Priority 🤖
                                  │
                            API failed?
                                  │
                                YES → Rule-Based Fallback ⚠️
```
""")

            st.divider()
            st.subheader("🤖 LLM Triage Decision Logs")
            _render_decision_logs()
            return

        policy = data["policy"]
        agg = data["agg"]
        traces = data["traces"]

        if policy != "AI Dynamic Agents (Replay)":
            badge_class = "static"
            st.markdown(
                f'<span class="policy-badge {badge_class}">{policy} Policy</span>',
                unsafe_allow_html=True,
            )
            _render_kpis(
                agg,
                num_seeds,
                cache_stats=data.get("cache_stats") if policy == "LLM-Based" else None,
            )

        if False:
            st.divider()
    
            st.subheader("Visual Patient Pathway")
            pathway_result = {
                "resource_utilization": _resource_utilization_means(agg),
                "summary": agg,
            }
            pathway_svg = _pathway_svg_for_result(pathway_result, f"{policy} Patient Pathway", comparison=False)
            components.html(pathway_svg, height=220, scrolling=False)
    
            st.divider()
    
            col_l, col_r = st.columns(2)
            with col_l:
                st.plotly_chart(
                    _chart_los_by_severity(agg, num_seeds, policy),
                    use_container_width=True,
                )
            with col_r:
                st.plotly_chart(
                    _chart_compliance_by_severity(agg, num_seeds, policy),
                    use_container_width=True,
                )
    
            st.plotly_chart(
                _chart_resource_utilization(agg, num_seeds, policy),
                use_container_width=True,
            )
    
            st.divider()
    
            grid, avg = _average_traces(traces, config.run_length)
            st.plotly_chart(
                _chart_queue_over_time({policy: (grid, avg)}),
                use_container_width=True,
            )

        if policy == "LLM-Based":
            st.divider()
            st.subheader("🤖 LLM Triage Decision Logs")
            _render_decision_logs()
        elif policy == "AI Dynamic Agents (Replay)":
            st.subheader("Decision Trace: Triage → Clinical Route → Resource")
            _render_dynamic_agent_decisions(
                data.get("patients", []),
                data.get("decision_events", []),
            )



if __name__ == "__main__":
    main()
