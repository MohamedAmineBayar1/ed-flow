# ED Flow Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan takey-prefixby-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rebuild the emergency-department project as an evidence-based SimPy model with a LangGraph multi-agent system (per-patient graph + supervisor), a 15-scenario reproducible benchmark, a streaming FastAPI backend, and a new React frontend (Simulation Lab, Control Room, Benchmark report).

**Architecture:**
- A new package `src/edflow/` replaces the old `src/` modules. The parts are layered:
  - **model:** triage levels, patients, arrivals
  - **sim:** a steppable SimPy engine with a policy hook and a move API
  - **policies:** fixed rules, and the agents (LangGraph graphs plus guardrails)
  - **benchmark**
  - **api:** a run manager plus FastAPI/WebSocket
- The frontend talks to the API only.
- The old code is committed once as a baseline, so its removal at the end can be recovered.

**Tech Stack:**
- Python 3.13, SimPy 4.1, LangGraph (≥1.0), FastAPI + uvicorn, pydantic 2, pytest
- Optional google-genai, used for explanations only
- React 19 + Vite 8, Recharts, Vitest

**Spec:** `docs/superpowers/specs/2026-12-16-ed-flow-redesign-design.md` (sections cited as §n). Evidence: `docs/research/2026-12-16-ed-evidence.md`.

## Global Constraints

- Time unit is **minutes**; sim time 0 = midnight of day 0. Hour of day = `(t // 60) % 24`.
- FRENCH levels exactly `1, 2, 3A, 3B, 4, 5`. Target to doctor (min): `1:0, 2:20, 3A:60, 3B:90, 4:120, 5:240` (§4.1).
- Every value tagged [A] in the spec lives in **one** file, `src/edflow/params.py`, with a comment `# [A]` or `# [S] <source>`. Nothing hard-coded elsewhere.
- No LLM call on any benchmark or test path; the system runs fully without network or API keys.
- B.AI is removed entirely; Gemini is the only optional LLM.
- Seeds: tuning `1..20`, reporting `101..130`; never tune on reporting seeds (§6.2).
- Safety rules (§5.3) are enforced in one place, `agents/guardrails.py`, and every decision passes through it.
- UI text in English; unit names stay French: SAUV, UHCD, USR. Level colours: L1 `#dc2626`, L2 `#f59e0b`, 3A `#eab308`, 3B `#16a34a`, L4 `#0ea5e9`, L5 `#8b5cf6`. Style: light clinical (background `#f6f8fb`, cards `#ffffff` with `#e2e8f0` border, accent `#0284c7`).
- Run Python tests with `.venv-1/Scripts/python -m pytest` from the project root.

## Review Focus

1. **A unit with zero capacity** (triage nurse absent, 0 night posts): patients wait, the run neither crashes nor deadlocks, and the supervisor can open a post. Pinned in Task 5 and Task 10.
2. **A stale move** (accepting a suggestion after its patient left, was moved, or the suggestion expired) is rejected cleanly and logged, never applied twice. Pinned in Task 8 and Task 13.
3. **An L1 arriving while SAUV is full because a bed is lent**: the lent bed is reclaimed immediately, and the L1 never waits behind a lent patient. Pinned in Task 8.
4. **A WebSocket client disconnecting mid-run, or a pause/resume during a pending suggestion**: the server keeps going, cleans up idle runs, and a suggestion's expiry is counted in sim time, not wall time. Pinned in Task 13 and Task 14.
5. **A level with no patients in a run** (L1 is 0.5%): its per-level metrics are `null` in JSON, never NaN or a crash, and the frontend shows "–". Pinned in Task 4 and Task 18.

---

## File Structure

```
pyproject.toml                       deps + pytest config (pythonpath=src)
src/edflow/params.py                 every tunable/[A]/[S] value (single config file)
src/edflow/model/triage.py           Level enum, targets, ranks, colours
src/edflow/model/patient.py          Patient, PatientRecord, PatientGenerator
src/edflow/model/arrivals.py         hourly arrival rate (+ scenario multipliers)
src/edflow/sim/events.py             Event, EventLog
src/edflow/sim/beds.py               BedPool (occupy/release/lend/reclaim)
src/edflow/sim/state.py              EDState snapshot, WaitingInfo, Move, PatientDecision
src/edflow/sim/engine.py             EDSimulation (steppable), run_simulation()
src/edflow/sim/metrics.py            compute_metrics()
src/edflow/policy/base.py            Policy protocol
src/edflow/policy/fixed.py           FixedRulesPolicy (guideline baseline)
src/edflow/agents/scoring.py         priority_score()
src/edflow/agents/guardrails.py      check_decision(), check_move()
src/edflow/agents/patient_graph.py   LangGraph per-patient graph
src/edflow/agents/supervisor_graph.py LangGraph supervisor graph
src/edflow/agents/explain.py         template + optional cached Gemini explanations
src/edflow/agents/policy.py          AgentPolicy (mode "apply" | "suggest")
src/edflow/scenarios.py              15 Scenario definitions
src/edflow/benchmark.py              benchmark runner + CLI
src/edflow/api/runs.py               RunManager, LabRun, ControlRun
src/edflow/api/app.py                FastAPI app + WebSocket
tests/edflow/...                     one test file per module
frontend/src/...                     new app (Task 15–18)
```

---

### Task 1: Baseline commit, project setup, B.AI removal

**Files:**
- Modify: `.gitignore`, `.env.example`
- Create: `pyproject.toml`, `src/edflow/__init__.py`, `tests/edflow/test_smoke.py`
- Delete: `test_bai_connection.py`, `test_bai_policy.py`, `scripts/*bai*.py`, `results/bai_*`

- [ ] **Step 1:** Edit `.env.example` to contain only `GEMINI_API_KEY=your_gemini_key_here`. Append to `.gitignore`: `__pycache__/`, `*.pdf`, `.pytest_cache/`, `frontend/dist/`. The internship report PDF belongs to someone else and must stay out of git.
- [ ] **Step 2:** Run `git add -A && git status --short`. Confirm `.env` and `.venv-1/` are absent, and that no file contains `key-prefix` (`git grep -n "key-prefix"` prints nothing). Commit with the message `Import existing internship code as baseline`.
- [ ] **Step 3:** Delete the B.AI files listed above. Remove the `LLMTriagePolicy_BAI` class and the B.AI code paths in `src/agents/llm_triage_agent.py`, `src/agents/ai_routing_agents.py` and `src/dashboard/app.py`. The old code is deleted wholesale in Task 19; until then it only needs to import without B.AI.
- [ ] **Step 4:** Create `pyproject.toml`:
  - project `edflow`, `requires-python = ">=3.13"`
  - deps: `simpy>=4.1`, `langgraph>=1.0`, `fastapi>=0.115`, `uvicorn>=0.30`, `pydantic>=2.7`, `python-dotenv`, `numpy`
  - optional `llm = ["google-genai"]`
  - `[tool.pytest.ini_options] pythonpath = ["src"]`, `testpaths = ["tests/edflow"]`

  Run `.venv-1/Scripts/python -m pip install -e .`.
- [ ] **Step 5:** Write `tests/edflow/test_smoke.py::test_imports`. It imports `edflow`, `langgraph.graph.StateGraph` and `simpy`, and asserts `edflow.__version__ == "0.1.0"`.
- [ ] **Step 6:** Run `.venv-1/Scripts/python -m pytest tests/edflow/test_smoke.py -v`. Expected: PASS.
- [ ] **Step 7:** Commit with the message `Set up edflow package; remove B.AI`.

---

### Task 2: Params and FRENCH triage model

**Files:** Create `src/edflow/params.py`, `src/edflow/model/triage.py`; Test `tests/edflow/test_triage.py`

**Interfaces — Produces:**
- `class Level(str, Enum)`: `L1="1", L2="2", L3A="3A", L3B="3B", L4="4", L5="5"`
- `TARGET_MIN: dict[Level, int]`, `RANK: dict[Level, int]` (L1=0 … L5=5), `ADMISSION_MIN: dict[Level, float]` (0.90, 0.80, 0.50, 0.30, 0.10, 0.0)
- `params.py`: frozen dataclasses with defaults from §4.1–4.2c:
  - `Mix(levels: dict[Level, float])`, default `{L1:.005, L2:.045, L3A:.12, L3B:.23, L4:.50, L5:.10}`
  - `Capacities`: `registration=2, triage_day=2, triage_night=1, sauv=4, box=8, fast_track=2, obs=18, uhcd=20, usr=6, ward_overflow=4`
  - `Staff`: `doctors_day=4, doctors_night=3, fast_track_staff=1, flex_doctor=1, flex_nurse=1`
  - `Durations`: triangular tuples `registration=(2,3,5)`, `triage=(3,5.5,10)`, `sauv=(30,90,120)`, `fast_track=(5,13,25)`; `consult_mean=20` (lognormal, sigma 0.5 [A]); `lab_mean=59`; `imaging_mean={"xray":20,"ultrasound":86,"ct":118}`; `uhcd_median=720, uhcd_cap=1440`; `usr_mean=960, usr_cap=1440`; `obs_total_typical=200`
  - `Arrivals`: `per_day=250`, `blocks=((7,13,0.345),(13,19,0.253),(19,7,0.402))`
  - `Probabilities`: `p_unstable={L2:.3, L3A:.1}`, `p_stretcher={L3A:.6, L3B:.4, L4:.15}`, `p_simple_l4=.6`, `p_tests_box=.375`, `p_imaging_given_tests=.6`, `uhcd_share=.09`, `p_sauv_l2=.7`
  - `Patience`: `lwbs_levels=(L4,L5)`, `patience_mean=180` [A]
  - `Supervisor`: `interval=5`, `fast_track_waiting_threshold=6`, `triage_delay_trigger=20`, `triage_rate_trigger=8`, `boarders_trigger=3`, `suggestion_expiry=10`
  - `Scoring`: `base={L1:1000, L2:800, L3A:400, L3B:300, L4:200, L5:100}`, `contention_bonus=15`, `cap_below_l2=799`
  - `Ward`: `release_rate_per_hour=1.2` [A]
  - `Sim`: `days=3, warmup_min=1440`
  - `EDConfig` aggregates all of these: `EDConfig.default()`

- [ ] **Step 1:** Write the tests:
  - `test_targets` asserts the exact `TARGET_MIN` values from Global Constraints.
  - `test_rank_order` asserts that `sorted(Level, key=RANK.get)` gives `[L1, L2, L3A, L3B, L4, L5]`.
  - `test_mix_sums_to_one` asserts that `abs(sum(EDConfig.default().mix.levels.values()) - 1) < 1e-9`.
  - `test_config_is_frozen` asserts that assigning a field raises `FrozenInstanceError`.
- [ ] **Step 2:** Run `pytest tests/edflow/test_triage.py -v`. Expected: FAIL (ImportError).
- [ ] **Step 3:** Implement both files. Tag every `params.py` value with `# [S] <source>` or `# [A]`, following §4.
- [ ] **Step 4:** Run the same command. Expected: PASS.
- [ ] **Step 5:** Commit with the message `Add FRENCH triage model and parameters`.

---

### Task 3: Patients and arrivals

**Files:** Create `src/edflow/model/patient.py`, `src/edflow/model/arrivals.py`; Test `tests/edflow/test_patient.py`

**Interfaces — Produces:**
- `@dataclass(frozen=True) class Patient`:
  - `id: int, arrival: float, level: Level, stable: bool, needs_stretcher: bool, simple_case: bool`
  - `needs_lab: bool, imaging: str | None, outcome: Literal["home","uhcd","usr","ward","icu"], patience: float | None`
- `class PatientGenerator(config: EDConfig, rng: random.Random)`, with `.make(patient_id: int, arrival: float, mix: Mix | None = None) -> Patient`
- `arrival_rate_per_hour(hour: int, config: EDConfig, multiplier: float = 1.0) -> float`

Generation rules:
- L1 is always unstable, and its outcome is `icu` or `usr`.
- The outcome probabilities use `ADMISSION_MIN` per level as the P(admitted). Among the admitted: L1–L2 → usr/ward/icu, L2–3B → uhcd/ward.
- The overall UHCD share is calibrated to `uhcd_share`.
- `patience` is set only for L4–5.

- [ ] **Step 1:** Write the tests:
  - `test_arrival_blocks`: at 250/day, rate at hour 8 ≈ 14.4, at hour 15 ≈ 10.5, at hour 22 ≈ 8.4 (`pytest.approx(rel=0.01)`); `sum(rate(h) for h in range(24)) ≈ 250`.
  - `test_l1_always_unstable`: 2,000 patients drawn with `mix` forced to L1 all have `stable is False` and outcome in `{"icu","usr"}`.
  - `test_admission_rates`: over 50,000 patients with seed 1, the admitted share per level is within ±0.03 of `ADMISSION_MIN`; L5 admitted share is 0.
  - `test_uhcd_share`: the overall UHCD share is within 0.09 ± 0.02.
  - `test_deterministic`: the same seed gives identical patient lists.
  - `test_patience_only_low_acuity`: `patience is None` for L1–3B.
- [ ] **Step 2:** Run `pytest tests/edflow/test_patient.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement both files.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit with the message `Add patient generator and arrival profile`.

---

### Task 4: Events and metrics

**Files:** Create `src/edflow/sim/events.py`, `src/edflow/sim/metrics.py`, and `PatientRecord` in `src/edflow/model/patient.py`; Test `tests/edflow/test_metrics.py`

**Interfaces — Produces:**
- `@dataclass class Event`: `t: float, kind: str, patient_id: int | None, data: dict`. Kinds: `arrival, registered, triage_start, triage_end, doctor_first, unit_enter, unit_exit, admit_decision, departed, lwbs, decision, move_applied, move_rejected, suggestion, kpi`.
- `class EventLog`: `.emit(e)`, `.since(index) -> list[Event]`, `.all`.
- `@dataclass class PatientRecord`:
  - `patient: Patient, triage_start: float | None, triage_end: float | None, doctor_first: float | None`
  - `units: list[tuple[str, float, float | None]], admit_decision: float | None, departed: float | None, lwbs: bool = False`
- `compute_metrics(records: list[PatientRecord], occupancy: dict[str, float], warmup: float) -> dict`. Only patients arriving at or after `warmup` and departed (or LWBS) count. Keys:
  - `door_to_triage_mean`, `door_to_doctor_mean`
  - `door_to_doctor_by_level: dict[str, float | None]`, `within_target_by_level: dict[str, float | None]`, `within_target_critical` (L1+L2 pooled)
  - `los_admitted_mean`, `los_discharged_mean`, `boarding_mean`, `lwbs_rate`
  - `occupancy: dict[str, float]`, `n_patients`

- [ ] **Step 1:** Write tests with hand-built records:
  - `test_door_to_doctor_excludes_lwbs`: two seen patients (10 and 30 min) plus one LWBS give mean 20.
  - `test_lwbs_counts_as_missed_target`: an L4 seen at 100 min plus an L4 LWBS give `within_target_by_level["4"] == 0.5`.
  - `test_los_split`: admitted and discharged LOS are averaged separately.
  - `test_boarding`: `departed - admit_decision` for admitted patients only.
  - `test_warmup_excluded`: a patient arriving before warmup is ignored.
  - `test_empty_level_is_none`: with no L1 patients, `door_to_doctor_by_level["1"] is None`, and `json.dumps(metrics)` contains no `NaN`.
- [ ] **Step 2:** Run `pytest tests/edflow/test_metrics.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit with the message `Add event log and ED metrics`.

---

### Task 5: Engine, front door (registration → triage → SAUV / box / fast track / tests / observation)

**Files:**
- Create: `src/edflow/sim/beds.py`, `src/edflow/sim/state.py`, `src/edflow/sim/engine.py`, `src/edflow/policy/base.py`, `src/edflow/policy/fixed.py`
- Test: `tests/edflow/test_engine_front.py`

**Interfaces — Produces:**
- `class BedPool(env, name: str, capacity: int)`:
  - `.request(patient_id, priority_fn) -> simpy.Event` and `.release(patient_id)`
  - `.used`, `.capacity`, `.waiting: list[int]`
  - Waiting patients are served by **highest `priority_fn(patient_id)` evaluated at release time**. This is a dynamic queue, needed for accumulating priority; do not use `simpy.PriorityResource`.
- The staff pools (`doctors`, `triage_nurses`) are `BedPool`s too.
- `src/edflow/scenarios.py` with the `Scenario` dataclass exactly as listed in Task 7's Interfaces. Task 7 adds the 15 instances. The engine reads every Scenario field from this task onward, so Task 7 only adds data.
- `state.py`:
  - `UNITS = ("REG","TRIAGE","SAUV","BOX","FAST_TRACK","OBS","UHCD","USR","WARD_OVERFLOW")`. These are the keys of `occupancy` and the `unit` values in events. Task 15 maps them to display names.
  - `@dataclass(frozen=True) WaitingInfo(id, level, stage: Literal["triage","doctor","fast_track","bed"], waited: float, stable: bool, simple_case: bool, over_target: bool)`
  - `@dataclass(frozen=True) EDState(now, hour, occupancy: dict[str, tuple[int,int]], waiting: tuple[WaitingInfo,...], boarders: tuple[int,...], triage_delay_recent: float, arrivals_last_hour: int, door_to_doctor_recent: dict[str, float | None], flex_free: dict[str,int], lent: tuple[str,...], team_triage_on: bool, extra_triage_posts: int)`
  - `@dataclass(frozen=True) PatientDecision(placement: Literal["SAUV","BOX","FAST_TRACK"], score: float, reason: str)`
  - `@dataclass(frozen=True) Move(kind: Literal["open_triage_post","close_triage_post","to_fast_track","team_triage_on","team_triage_off","move_boarders","lend_bed","return_bed"], patient_ids: tuple[int,...] = (), params: dict = {}, reason: str = "", triggers: tuple[str,...] = ())`. Use `field(default_factory=dict)` for `params`.
- `class Policy(Protocol)`:
  - `name: str`, `supervise_interval: float | None`
  - `on_arrival(self, p: Patient, s: EDState) -> PatientDecision`
  - `priority(self, p: Patient, waited: float, s: EDState) -> float` (higher is served first)
  - `supervise(self, s: EDState, trigger: str) -> list[Move]`
- `FixedRulesPolicy`:
  - placement per §4.2: L1 → SAUV; L2 → SAUV if `stable is False` or with prob `p_sauv_l2`, else BOX; 3A/3B/stretcher-L4 → BOX; L5 and `simple_case` L4 → FAST_TRACK.
  - priority = `-(RANK[level]*1e6 + arrival)`, i.e. strict level then arrival.
  - `supervise` returns `[]`; `supervise_interval = None`.
- `class EDSimulation(config: EDConfig, scenario: Scenario | None, policy: Policy, seed: int)`:
  - `.step(until: float) -> list[Event]` (advances to `until`, returns new events)
  - `.snapshot() -> EDState`, `.records: dict[int, PatientRecord]`, `.now`, `.log: EventLog`

Flow per §4.2:
- **Arrival:** an L1 goes straight to SAUV (registration runs in parallel, with no wait). Everyone else goes registration → triage nurse.
- **Triage decision:** `policy.on_arrival` returns the placement (SAUV / BOX / FAST_TRACK).
- **BOX:** needs a box bed **and** a doctor. `doctor_first` is recorded when the consultation starts. Then, with probability `p_tests_box`, the patient has tests: the lab and/or imaging delay runs while they wait in OBS (an observation bed), followed by a short reassessment by a doctor (consult_mean/2).
- **SAUV:** needs a SAUV bed and a doctor.
- **FAST_TRACK:** needs a fast-track room and the fast-track staffer.
- **LWBS:** an L4–5 patient waiting longer than `patience` before doctor contact leaves.
- Day and night staffing switch at 07:00 and 19:00.

- [ ] **Step 1:** Write tests (FixedRulesPolicy, normal config, seed 1, 1 day = `step(1440)`):
  - `test_l1_never_waits_for_registration`: every L1's first `unit_enter` is SAUV, at its arrival time.
  - `test_l5_goes_to_fast_track`: all L5 placements are FAST_TRACK.
  - `test_box_needs_doctor`: no `doctor_first` before a BOX `unit_enter`; with `doctors_day=0` and `doctors_night=0`, no BOX patient ever gets `doctor_first`.
  - `test_zero_triage_capacity_no_crash`: with `triage_day=0` and `triage_night=0`, `step(1440)` returns; patients queue in triage; `snapshot().waiting` is non-empty with stage `"triage"`.
  - `test_strict_baseline_order`: in a forced BOX queue of an L4 and a later L2, the L2 starts first.
  - `test_deterministic`: two runs with the same seed give identical event lists.
  - `test_step_is_incremental`: `step(600)` then `step(1440)` gives the same events as a single `step(1440)`.
- [ ] **Step 2:** Run `pytest tests/edflow/test_engine_front.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit with the message `Add steppable ED engine front door and fixed-rules policy`.

---

### Task 6: Engine, downstream (UHCD, USR, ward boarding, departures)

**Files:** Modify `src/edflow/sim/engine.py`; Create `src/edflow/sim/__init__.py` exporting `run_simulation`; Test `tests/edflow/test_engine_downstream.py`

**Interfaces — Produces:**
- `run_simulation(config, scenario, policy, seed, days: int | None = None) -> SimResult`
- `SimResult(records, metrics: dict, log: EventLog)`

Downstream flow per §4.2 and §4.2b:
- **UHCD:** outcome `uhcd` and stable only. Stay is lognormal with median `uhcd_median`, capped at `uhcd_cap`.
- **USR:** outcome `usr` (mostly from SAUV). Stay is lognormal with mean `usr_mean`, capped at `usr_cap`.
- **Admission to a ward:** `admit_decision` is set at the end of care. The patient keeps their current bed until a ward bed frees. Ward bed releases follow a Poisson process with rate `release_rate_per_hour × scenario.ward_release_multiplier`.
- `departed` is set when the patient leaves the ED.

- [ ] **Step 1:** Write tests:
  - `test_uhcd_only_stable`: no unstable patient ever enters UHCD.
  - `test_stay_caps`: UHCD and USR stays are ≤ 1440.
  - `test_boarding_blocks_bed`: with `release_rate_per_hour=0.0001`, `boarders` grows and the SAUV/BOX `used` count stays above 0 at the end.
  - `test_conservation`: after `run_simulation(days=2)`, every generated patient is departed, LWBS, or still present in `snapshot()`.
  - `test_metrics_sane`: on the normal scenario over 3 days, `door_to_triage_mean` is in (0, 60) and `lwbs_rate` is in [0, 0.2].
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit with the message `Add UHCD, USR and ward boarding`.

---

### Task 7: Fifteen scenarios

**Files:** Modify `src/edflow/scenarios.py` (the dataclass already exists from Task 5); Test `tests/edflow/test_scenarios.py`

**Interfaces — Produces:**
- `@dataclass(frozen=True) Scenario` (created in Task 5):
  - `key, title, description, version: int = 1`
  - `arrival_multiplier: float = 1.0`, `hourly_multiplier: dict[int, float] = {}`
  - `bursts: tuple[tuple[float, int, Level], ...] = ()` (start minute, count, level), spread over 60 minutes
  - `mix: Mix | None = None`
  - `capacity_overrides: dict[str, int] = {}`, `staff_overrides: dict[str, int] = {}`
  - `imaging_multiplier: float = 1.0`, `imaging_window: tuple[float, float] | None = None`
  - `ward_release_multiplier: float = 1.0`
- `SCENARIOS: dict[str, Scenario]` with these 15 keys (§6.1):
  1. `normal_weekday`: defaults
  2. `weekend`: arrivals ×0.85, doctors −1
  3. `morning_peak`: hours 7–12 ×1.4
  4. `night_shift`: 1 triage nurse at night, `doctors_night=2`
  5. `low_volume`: `per_day=100`
  6. `flu_surge`: arrivals ×1.4, mix shifted +10 points to 3A/3B taken from L4
  7. `heat_wave`: arrivals ×1.2, 3A +8 points
  8. `mci_small`: +10 L1/L2 at day 1 10:00
  9. `mci_large`: +20 L1/L2 at day 1 10:00
  10. `staff_sickness`: doctors ×0.75, rounded down, min 1
  11. `triage_absent`: `triage_day=1`, `triage_night=0` for day 1
  12. `imaging_downtime`: ×3 for 4 h starting day 1 08:00
  13. `bed_block`: ward release ×0.4
  14. `boarding_crisis`: ward ×0.4 + arrivals ×1.3
  15. `flu_plus_bed_block`: 6 + 13 combined

  All values here are [A] and get a short comment.

- [ ] **Step 1:** Write the tests:
  - `test_fifteen_unique`: `len(SCENARIOS) == 15` and the titles are unique.
  - `test_each_runs`: parametrized over all keys, `run_simulation(cfg, sc, FixedRulesPolicy(), seed=1, days=1)` completes with `n_patients > 0`.
  - `test_mci_burst`: `mci_large` has at least 20 more L1+L2 arrivals between 600 and 660 min of day 1 than `normal_weekday` under the same seed.
  - `test_mix_valid`: every override mix sums to 1.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Add the 15 `Scenario` instances.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit with the message `Add 15 stress scenarios`.

---

### Task 8: Priority score, guardrails, and the engine move API

**Files:** Create `src/edflow/agents/scoring.py`, `src/edflow/agents/guardrails.py`; Modify `src/edflow/sim/engine.py` (add `apply_move`); Test `tests/edflow/test_scoring_guardrails.py`, `tests/edflow/test_moves.py`

**Interfaces — Produces:**
- `priority_score(level: Level, waited: float, route_free: bool, cfg: Scoring) -> float`, using §5.3:
  ```
  score = base[level] + (100 / TARGET_MIN[level]) * waited + (contention_bonus if route_free else 0)
  # L1: TARGET 0 -> rate term = 0 (base already highest)
  # cap: if level not in (L1, L2): score = min(score, cap_below_l2)
  ```
- `check_decision(p: Patient, d: PatientDecision, s: EDState) -> tuple[bool, str]`
- `check_move(m: Move, s: EDState, records) -> tuple[bool, str]`
- `EDSimulation.apply_move(m: Move) -> tuple[bool, str]`. It runs `check_move`, applies the move, and emits `move_applied` or `move_rejected`.

Moves:
- `open_triage_post` / `close_triage_post`: the flex nurse becomes a triage post.
- `to_fast_track`: re-queues waiting L4–5 patients.
- `team_triage_on` / `off`: the flex doctor sits at triage. New L2–3 arrivals get `doctor_first` at triage end, and their tests start at once.
- `move_boarders`: stable boarders → WARD_OVERFLOW (leaves the ED and frees the bed).
- `lend_bed` (params `{"from":"SAUV","to":"UHCD"}` or the reverse) / `return_bed`: when an L1 needs SAUV and a SAUV bed is lent, the bed is reclaimed immediately and its occupant goes back to the UHCD queue.

Guardrail rules (§5.3), with exact rejection reasons:
- `"L1 must go to SAUV"`
- `"cannot overtake L1/L2"`
- `"UHCD accepts stable patients only"`
- `"fast track only for L4-L5"`
- `"patient no longer eligible"` (departed, already moved, or not waiting)
- `"no flex staff available"`

- [ ] **Step 1:** Write the scoring tests:
  - `test_score_order_at_arrival`: scores at `waited=0` for L1 > L2 > 3A > 3B > 4 > 5.
  - `test_accumulates`: an L4 waiting 240 min outranks an L3B waiting 0.
  - `test_cap_never_overtakes_l2`: an L5 waiting 10,000 min scores less than an L2 waiting 0.
  - `test_contention_bonus`: adds exactly 15.
- [ ] **Step 2:** Write the guardrail tests: one per rule above, each asserting `(False, <exact reason>)`, plus a valid case returning `(True, "")`.
- [ ] **Step 3:** Write the move tests in `test_moves.py` (engine with FixedRulesPolicy, scripted state):
  - `test_open_triage_post_reduces_queue`: `triage_absent` scenario, apply at t=60; triage queue length at t=240 is smaller than without the move.
  - `test_stale_move_rejected`: `to_fast_track` for a departed patient returns `(False, "patient no longer eligible")`; applying the same valid move twice, the second returns `(False, ...)`.
  - `test_l1_reclaims_lent_bed`: SAUV full with 1 lent bed; an L1 arrives and enters SAUV in the same minute; the lent occupant re-queues for UHCD.
  - `test_move_boarders_frees_bed`: after the move, the boarder's bed `used` count drops by 1 and the boarder departs to WARD_OVERFLOW.
  - `test_no_flex_twice`: a second `open_triage_post` while the flex nurse is busy returns `"no flex staff available"`.
- [ ] **Step 4:** Run `pytest tests/edflow/test_scoring_guardrails.py tests/edflow/test_moves.py -v`. Expected: FAIL.
- [ ] **Step 5:** Implement.
- [ ] **Step 6:** Run. Expected: PASS.
- [ ] **Step 7:** Commit with the message `Add priority score, guardrails and move API`.

---

### Task 9: LangGraph patient graph and AgentPolicy.on_arrival / priority

**Files:** Create `src/edflow/agents/patient_graph.py`, `src/edflow/agents/policy.py`; Test `tests/edflow/test_patient_graph.py`

**Interfaces — Produces:**
- `build_patient_graph(cfg: EDConfig) -> CompiledGraph`. State is a `TypedDict`: `patient, ed_state, level, score, placement, reason, approved, rejection`.
- The nodes run in this order: `triage` (sets level and score via `priority_score`) → `routing` (placement per §4.2 using `ed_state` occupancy; may choose FAST_TRACK for `simple_case` L4 when fast track is free) → `resource` (keeps the placement or falls back to BOX if the chosen unit is unavailable and the guardrail allows it) → `guardrail` (`check_decision`; on failure it replaces the decision with the FixedRulesPolicy placement and records the rejection) → END.
- `class AgentPolicy(cfg: EDConfig, mode: Literal["apply","suggest"] = "apply", explainer: "Explainer | None" = None)`. `Explainer` comes from Task 11; until then the parameter is accepted and ignored.
  - `name = "agents"`, `supervise_interval = cfg.supervisor.interval`
  - `on_arrival` invokes the graph synchronously
  - `priority` returns `priority_score(...)`

- [ ] **Step 1:** Write the tests:
  - `test_graph_nodes`: the compiled graph's node names are exactly `{"triage","routing","resource","guardrail"}`.
  - `test_l1_goes_sauv`.
  - `test_guardrail_fallback`: monkeypatch `routing` to return FAST_TRACK for an L2; the final placement is the fixed-rules one and the reason contains `"fast track only for L4-L5"`.
  - `test_deterministic`: the same patient and state give the same decision.
  - `test_runs_in_sim`: `run_simulation(..., AgentPolicy(cfg), seed=1, days=1)` completes and has `decision` events with a non-empty `reason`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit with the message `Add LangGraph patient graph and agent policy`.

---

### Task 10: LangGraph supervisor graph

**Files:** Create `src/edflow/agents/supervisor_graph.py`; Modify `src/edflow/agents/policy.py`, `src/edflow/sim/engine.py` (call `policy.supervise` every `supervise_interval` minutes and on events: `unit_full`, `over_target`, `staff_change`, `arrival_burst` = more than 2× the expected arrivals in the last 30 min); Test `tests/edflow/test_supervisor.py`

**Interfaces — Produces:**
- `build_supervisor_graph(cfg) -> CompiledGraph`. Nodes in order: `observe` → `detect` → `propose` → `guardrail` → END. State: `ed_state, trigger, fired: list[str], proposals: list[Move], approved: list[Move]`.
- Detect rules, mapping a trigger name to its condition (thresholds from `params.Supervisor`) and to the move it proposes:

  | Trigger | Condition | Proposed move |
  |---|---|---|
  | `triage_delay` | `triage_delay_recent > 20` or `arrivals_last_hour > 8 * triage posts` | `open_triage_post` |
  | `triage_calm` | delay < 10 and an extra post is open | `close_triage_post` |
  | `waiting_room` | ≥ 6 waiting for a doctor, fast track free, eligible L4–5 exist | `to_fast_track` with their ids |
  | `d2d_breach` | L2 door-to-doctor recent > 20, or L3 > 60 | `team_triage_on` (`off` when both back under target for 30 min) |
  | `boarding` | ED occupancy ≥ 100% of beds and ≥ 3 boarders | `move_boarders` with the stable ones |
  | `bed_share` | UHCD full and SAUV has ≥ 2 free beds and no L1 waiting | `lend_bed` |

- `AgentPolicy.supervise`:
  - mode `"apply"`: returns the approved moves; the engine applies them.
  - mode `"suggest"`: the engine emits `suggestion` events instead of applying (consumed by Task 13).

- [ ] **Step 1:** Write the tests, each with a hand-built `EDState`:
  - one per trigger row, asserting the exact move kind
  - `test_no_trigger_no_moves`
  - `test_suggest_mode_does_not_apply`: the engine in suggest mode emits a `suggestion` event and no `move_applied`
  - `test_triage_absent_recovers`: `triage_absent` scenario under AgentPolicy in apply mode; door-to-triage mean is lower than under FixedRulesPolicy for seed 1 (Review Focus 1)
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit with the message `Add LangGraph supervisor with evidence-based moves`.

---

### Task 11: Explanations (template + optional cached Gemini)

**Files:** Create `src/edflow/agents/explain.py`; Test `tests/edflow/test_explain.py`

**Interfaces — Produces:**
- `class Explainer(cache_path: Path, use_llm: bool = False)`, with `.explain(kind: str, payload: dict) -> str`.
- Without the LLM (or on any error), it returns a template sentence. For example, for `to_fast_track`: `"Waiting room at {n} patients and fast track free: {ids} sent to fast track."`
- With the LLM, it uses `google-genai` and the `GEMINI_API_KEY` env var, behind a JSONL cache keyed by `(kind, sorted payload)`.
- The `explain` node is wired as the last step after `guardrail` in both graphs **only** when `AgentPolicy(explainer=...)` is given. The benchmark never passes one.

- [ ] **Step 1:** Write the tests:
  - `test_template_without_key`: with no env key, the result is non-empty and contains a patient id.
  - `test_cache_hit_no_call`: pre-seed the cache, monkeypatch the client to raise, and the cached text is returned.
  - `test_llm_error_falls_back`: the client raises and the template is returned.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit with the message `Add decision explanations with optional Gemini cache`.

---

### Task 12: Benchmark

**Files:** Create `src/edflow/benchmark.py`; Test `tests/edflow/test_benchmark.py`

**Interfaces — Produces:**
- `TUNING_SEEDS = range(1, 21)`, `REPORTING_SEEDS = range(101, 131)`
- `ci95(values: list[float]) -> tuple[float, float]` (mean, half-width; Student t with df = n−1; small t table for df ≤ 40, else 1.96)
- `run_pair(scenario_key: str, seed: int, cfg) -> dict`: same seed means the same arrival stream for both policies (common random numbers). The arrival and patient RNG must be separate from the service-time RNG.
- `run_benchmark(scenario_keys, seeds, cfg, out_dir: Path, workers: int = os.cpu_count()) -> dict`
- Output: `results/benchmark/summary.json` and `summary.csv`. Each scenario holds, per metric: `fixed{mean,ci}`, `agents{mean,ci}`, `rel_change{mean,ci}` (paired per seed), and `significant: bool` (the paired difference CI excludes 0). It also records `seeds`, `git_commit` and `params_hash`.
- CLI: `python -m edflow.benchmark --seeds reporting|tuning --scenarios all|key1,key2 --days 3`.

- [ ] **Step 1:** Write the tests:
  - `test_ci95_known`: `ci95([1,2,3,4,5]) == approx((3.0, 1.963), abs=1e-3)`.
  - `test_seed_sets_disjoint`.
  - `test_common_random_numbers`: in `run_pair`, both policies see identical `(arrival, level)` sequences.
  - `test_smoke`: `run_benchmark(["normal_weekday","mci_small"], [1,2], cfg_days1, tmp_path, workers=1)` writes JSON with both scenarios, `significant` is a bool, and there are no NaN values.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. Use `concurrent.futures.ProcessPoolExecutor` for workers > 1.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Run `python -m edflow.benchmark --seeds tuning --scenarios normal_weekday,flu_surge --days 3` and record the timing in the commit message.
- [ ] **Step 6:** Commit with the message `Add reproducible benchmark with paired CIs`.

---

### Task 13: Run manager (Lab lockstep, Control Room suggestions, pause)

**Files:** Create `src/edflow/api/runs.py`; Test `tests/edflow/test_runs.py`

**Interfaces — Produces:**
- `class LabRun(scenario_key, seed, speed: float)`: holds two `EDSimulation`s (fixed and agents, apply mode).
  - `.tick(sim_minutes: float) -> dict`, in the form `{"t", "fixed": {events, kpi, occupancy, queue}, "agents": {...}}`
  - `.pause()`, `.resume()`, `.paused`
- `class ControlRun(scenario_key="normal_weekday", seed=101, speed=5.0)`: one sim with AgentPolicy in suggest mode.
  - `.tick(...)` returns events plus `pending: list[Suggestion]`.
  - `.decide(sid: str, accept: bool) -> tuple[bool, str]`.
  - `Suggestion(sid, created_t, move: Move, explanation: str, status: Literal["pending","accepted","rejected","expired"])`.
  - Expiry: a suggestion expires when `sim now - created_t > suggestion_expiry` (sim minutes). Expired suggestions are logged and never applied.
- `class RunManager`:
  - `.create_lab(...) -> str`, `.create_control(...) -> str`, `.get(run_id)`
  - `.reap(idle_seconds=600)` removes runs with no client for 10 wall minutes.
- `kpi` per side: live `door_to_doctor_mean`, `door_to_triage_mean`, `within_target_critical`, `waiting_count`.

- [ ] **Step 1:** Write the tests:
  - `test_lab_lockstep_same_arrivals`: after `tick(600)`, both sides have identical arrival ids and times.
  - `test_pause_stops_time`: when paused, `tick(60)` leaves `t` unchanged.
  - `test_suggestion_expires_in_sim_time`: create a suggestion, `tick(11)`, and its status is `expired`; `decide(sid, True)` returns `(False, "suggestion expired")`.
  - `test_accept_applies_once`: accept returns `(True, "")`; a second accept returns `(False, "suggestion already decided")`.
  - `test_accept_stale_patient`: if the patient left before the accept, the result is `(False, "patient no longer eligible")` (Review Focus 2).
  - `test_pause_does_not_expire`: pause for 2 wall seconds and the pending suggestion is still pending (Review Focus 4).
  - `test_reap`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit with the message `Add run manager for Lab and Control Room`.

---

### Task 14: FastAPI app and WebSocket streaming

**Files:** Create `src/edflow/api/app.py`, `src/edflow/api/__main__.py` (runs uvicorn on `127.0.0.1:8000`); Test `tests/edflow/test_api.py`

**Interfaces — Produces** (all under `/api`):
- `GET /scenarios` → `[{key,title,description}]`
- `POST /runs/lab {scenario, seed, speed}` → `{run_id}`
- `POST /runs/control {scenario?, seed?, speed?}` → `{run_id}`
- `POST /runs/{id}/pause`, `POST /runs/{id}/resume`, `POST /runs/{id}/speed {speed}`
- `POST /runs/{id}/suggestions/{sid} {accept: bool}` → `{ok, reason}`
- `POST /batch {scenario, seeds: int}` → `{job_id}`; `GET /batch/{job_id}` → `{status, result?}`. This runs `run_benchmark` in a background thread for the Lab's "Run N seeds" button, using tuning seeds.
- `GET /benchmark` → the contents of `results/benchmark/summary.json`, or 404 `{"detail":"no benchmark yet"}`.
- `WS /runs/{id}/stream`: every 250 ms of wall time it sends one `tick` message advancing `speed × 0.25` sim-minutes. `speed` is sim-minutes per wall-second: `speed=60` is 1 sim-hour per second. Default speeds: Lab 60, Control Room 5. Message shape: `{"type":"tick", ...LabRun/ControlRun.tick output}`. An unknown run gets close code `4404`.
- A client disconnect stops sending but keeps the run until reaped.
- CORS allows `http://localhost:5173`.

- [ ] **Step 1:** Write the tests with `fastapi.testclient.TestClient`:
  - `test_scenarios_15`
  - `test_lab_stream`: create a lab run, open the WebSocket, receive 2 ticks whose `t` increases, and `fixed` and `agents` keys are present.
  - `test_suggestion_endpoint_rejects_unknown`: 404.
  - `test_ws_unknown_run`: close code 4404.
  - `test_disconnect_keeps_run`: open, close, reopen the same run, and `t` continues from where it was (Review Focus 4).
  - `test_benchmark_404_then_ok`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit with the message `Add FastAPI app with run streaming`.

---

### Task 15: Frontend foundation

**Files:**
- Replace: `frontend/src/App.jsx`, `frontend/src/index.css`, `frontend/src/main.jsx`
- Create: `frontend/src/api.js`, `frontend/src/theme.js`, `frontend/src/state/runReducer.js`, `frontend/src/components/{NavBar,LevelBadge,KpiTile,Card}.jsx`
- Delete: the old `frontend/src/components/*` and `assets/hero.png`
- Test: `frontend/src/state/runReducer.test.js`

**Interfaces — Produces:**
- `api.js`: `getScenarios()`, `createLab(body)`, `createControl(body)`, `pause(id)`, `resume(id)`, `setSpeed(id, s)`, `decide(id, sid, accept)`, `startBatch(body)`, `getBatch(id)`, `getBenchmark()`, and `openStream(id, onTick) -> close()`. The base path is `/api`, through the existing Vite proxy; WebSocket URLs are `ws://${location.host}/api/...`.
- `theme.js`: `LEVEL_COLORS` (Global Constraints). `UNIT_LABELS = {REG:"Registration", TRIAGE:"Triage", SAUV:"SAUV", BOX:"Boxes", FAST_TRACK:"Fast track", OBS:"Observation", UHCD:"UHCD", USR:"USR"}`. `BOARD_COLUMNS = ["WAITING","TRIAGE","SAUV","BOX","FAST_TRACK","OBS","UHCD","USR"]`, where `WAITING` is built from `waiting` items in the doctor and fast-track stages.
- `runReducer(state, action)`: `tick` appends events (keeps the last 500), sets kpi and occupancy, and appends `{t, fixedWaiting, agentsWaiting}` to the chart series (keeps the last 720 points). Actions: `reset`, `tick`.
- Navigation: three tabs (Simulation Lab default, Control Room, Benchmark report), using simple state, no router library.

- [ ] **Step 1:** `cd frontend && npm install recharts@2 && npm install -D vitest@2`. Add `"test": "vitest run"` to `package.json`.
- [ ] **Step 2:** Write the tests:
  - `runReducer.test.js::caps events at 500`
  - `::appends series point per tick`
  - `::reset clears`
- [ ] **Step 3:** Run `npm test`. Expected: FAIL.
- [ ] **Step 4:** Implement the files and the light clinical CSS variables from Global Constraints.
- [ ] **Step 5:** Run `npm test` and `npm run build`. Expected: both PASS.
- [ ] **Step 6:** Commit with the message `Frontend foundation: theme, API client, run reducer`.

---

### Task 16: Simulation Lab page

**Files:** Create `frontend/src/pages/Lab.jsx`, `frontend/src/components/{ScenarioPicker,MiniFloor,WaitingChart,DecisionLog}.jsx`

Layout per §8 and the approved mockup:
- **Left panel:** scenario list (title + description), a seed input, a speed select (`30, 60, 120, 240`), and the buttons **Run both**, **Pause/Resume** and **Run 20 seeds**.
- **Top:** three KpiTiles reading "fixed → agents" with % change: average wait (door-to-doctor), time to triage, % critical within target. When a batch result exists, the tiles show the mean ± CI and are labelled "20 seeds".
- **Middle:** two MiniFloors side by side ("Fixed rules", "AI agents"). Each shows occupancy bars per unit and the queue count.
- **Then:** a WaitingChart (Recharts line chart with two lines: grey for fixed, accent for agents).
- **Bottom:** a DecisionLog for the agents side: time, agent, action and reason. Rejected moves are shown in red with their reason.

- [ ] **Step 1:** Implement the page against the Task 14 API.
- [ ] **Step 2:** Verify by running `python -m edflow.api` and `npm run dev`, then opening `http://localhost:5173`. Run `mci_large` at speed 120. Expected:
  - both floors fill
  - the chart shows two lines
  - the decision log shows supervisor moves with reasons
  - Pause freezes the clock
  - Run 20 seeds ends with labelled tiles
- [ ] **Step 3:** Commit with the message `Add Simulation Lab page`.

---

### Task 17: Control Room page

**Files:** Create `frontend/src/pages/ControlRoom.jsx`, `frontend/src/components/{UnitColumn,PatientCard,SuggestionCard}.jsx`

Layout per §8:
- **One column per unit** in `BOARD_COLUMNS` order, each headed with the unit name and `used/capacity`.
- **PatientCard:** `P-<id>`, a level badge, waiting time, and a red "over target" marker when `over_target`.
- **SuggestionCards** sit in a right-hand rail, each with Accept and Reject buttons. They show "expires in N sim-min". After a decision the card shows the result, including the rejection reason from the API.
- **Header:** scenario select, sim clock, Pause/Resume, and speed.

- [ ] **Step 1:** Implement.
- [ ] **Step 2:** Verify manually. Start the Control Room on `boarding_crisis`, speed 60. Expected:
  - suggestions appear
  - Accept moves the card or patient
  - Reject logs the decision
  - an untouched suggestion turns "expired" after 10 sim-min
  - pausing stops its countdown
- [ ] **Step 3:** Commit with the message `Add Control Room page`.

---

### Task 18: Benchmark report page

**Files:** Create `frontend/src/pages/Benchmark.jsx`, `frontend/src/components/CiBar.jsx`, `frontend/src/format.js` (+ `format.test.js`)

- A table with one row per scenario and these columns: avg wait (fixed / agents / change ± CI), time to triage (same), % critical within target, LWBS, and boarding. Non-significant changes appear in grey with the label "not significant".
- A CiBar chart of relative change with 95% CI for the selected metric across the 15 scenarios.
- A header shows the seeds, commit and date from the JSON. When there's a 404, the page shows: "No benchmark yet: run `python -m edflow.benchmark --seeds reporting`".
- `format.js`: `fmtMin(v)`, `fmtPct(v)` and `fmtChange(mean, ci)`. Each returns `"–"` for `null` or `undefined` (Review Focus 5).

- [ ] **Step 1:** Write `format.test.js`:
  - `fmtMin(null) === "–"`
  - `fmtChange(-0.18, 0.04) === "−18% ± 4"`
  - `fmtPct(0.973) === "97.3%"`
- [ ] **Step 2:** Run `npm test`. Expected: FAIL.
- [ ] **Step 3:** Implement the page and the formatters.
- [ ] **Step 4:** Run `npm test` and `npm run build`. Expected: PASS.
- [ ] **Step 5:** Commit with the message `Add Benchmark report page`.

---

### Task 19: Remove legacy code, full benchmark, README

**Files:**
- Delete: `src/agents/`, `src/dashboard/`, `src/live/`, `src/simulation/`, `src/evaluation/`, `scripts/`, old `tests/*.py` (not `tests/edflow/`), `data/*.db`, `results/*` except `results/benchmark/`, `check_cache.py`, `run_llm_test.py`, `test_gemini_connection.py`, `queue_test.png`, `implementation_plan.md`, `PROJECT_CONTEXT.md`
- Create: `README.md`, `docs/results.md`

- [ ] **Step 1:** Delete the legacy files. Run `.venv-1/Scripts/python -m pytest` and `cd frontend && npm test && npm run build`. Expected: all PASS, with no imports of removed modules (`git grep -n "from simulation\|from live\|from agents\." -- src tests` prints nothing).
- [ ] **Step 2:** Run the reporting benchmark: `python -m edflow.benchmark --seeds reporting --scenarios all --days 3`. Expected: `results/benchmark/summary.json` exists with 15 scenarios.
- [ ] **Step 3:** Write `docs/results.md` from `summary.json` only:
  - the per-scenario table
  - which changes are significant
  - the exact CV-ready sentences, each naming its metric, scenario set and CI

  If a claimed number (20% / 35%) is not supported, write the measured value instead.
- [ ] **Step 4:** Write `README.md`: what it is, the ED model with its sources, how to run (API, frontend), how to reproduce the benchmark (one command), and the architecture diagram (patient graph and supervisor graph).
- [ ] **Step 5:** Commit with the message `Remove legacy code; add results and README`.
