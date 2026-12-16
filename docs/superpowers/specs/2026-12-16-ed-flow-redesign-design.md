# ED Flow: redesign of the emergency-department multi-agent system

Date: 2026-12-16. Status: draft for approval.
Evidence notes: `docs/research/2026-12-16-ed-evidence.md` (every sourced number below is traced there).

## 1. Intent and why

This was an internship project (ESPRIT, summer 2026). The CV describes it as:

1. a LangGraph multi-agent system that re-routes ED patient pathways in real time from triage severity and bed/staff availability, cutting simulated average wait by 20%;
2. a weighted prioritisation scoring algorithm ranking patients across urgency tiers, cutting time-to-triage decision by 35%;
3. agents adapting clinical workflows in real time, validated across 15 simulated scenarios.

The current code does not back these claims: there is no LangGraph, the four policies produce identical results (`results/comparison_summary.csv`: mean LOS 124.39 min for all), time-to-triage is measured as 0, and only 3 of 8 scenario presets run. The owner wants to **make the project real and better**, so every claim can be demonstrated and defended in an interview, and to have a new frontend that fits the problem.

Rule that follows from this: **numbers are measured first, the CV is written after.** If the measured gain is 14%, the CV says 14%. The CV bullet will also change from "5 urgency tiers" to the FRENCH scale's 6 levels.

## 2. Goals, non-goals, anti-goals

Goals
- An ED model grounded in published French/Tunisian guidance and data (section 4), not in the old code's assumptions.
- A real LangGraph multi-agent system: per-patient agents plus a supervisor that re-routes in real time (section 5).
- 15 named stress scenarios and a reproducible benchmark (many seeds, confidence intervals) comparing a guideline-compliant fixed-rules baseline against the agents (section 6).
- A new React frontend with two screens: **Simulation Lab** (main) and **Control Room**, light clinical style (section 8).

Non-goals
- Real clinical deployment, real patient data, authentication, multi-user.
- Live LLM calls inside benchmark runs.
- Keeping the old Streamlit dashboard or the old routing logic.

Anti-goals (a failure even if it "works")
- CV numbers that cannot be reproduced with one command.
- A strawman baseline: the baseline must already follow the guidelines (fast track, FRENCH priorities). Gains must come from dynamic decisions, not from fixing a broken baseline.
- Any agent action that breaks a safety rule in section 5.3.
- Animations driven by fake data: both screens show the real simulation.

## 3. Constraints

- Windows 11, Python 3.13 (existing `.venv-1` has SimPy 4.1.2, FastAPI 0.141, Streamlit). LangGraph must be added.
- Frontend: existing React 19 + Vite 8 app in `frontend/`.
- Free LLM providers are unreliable (quotas). The system must run fully without an LLM.
- B.AI is no longer used: remove its client, scripts, caches and the key line in `.env.example`.
- The project is not its own git repository (git currently tracks the whole user folder). It becomes its own repo; `.venv-1/`, `.env`, caches and `.superpowers/` are ignored.

## 4. ED model (evidence-based)

Source tags: **[S]** sourced, **[A]** assumption to calibrate. Details and citations in the evidence notes.

### 4.1 Triage: FRENCH scale (SFMU, IOA referential 2020, table 1) [S]

| Level | Situation | Target to doctor | Placement | Expected admission |
|---|---|---|---|---|
| 1 | Major vital distress | immediate | SAUV | ≥90% |
| 2 | Overt organ damage / severe trauma | nurse <10 min, doctor <20 min | SAUV or box | ≥80% |
| 3A | Potential organ damage, heavy comorbidity or referred | <60 min | box or SAUV, or waiting room | ≥50% |
| 3B | Same, no heavy comorbidity | <90 min | box or waiting room | ≥30% |
| 4 | Stable functional/lesional problem | <120 min | box or waiting room | ≥10% |
| 5 | No evident damage | <240 min | box / waiting room / fast track | 0% |

Severity mix [A, adapted from CH Vienne 2016, the only per-level mix found]: L1 0.5%, L2 4.5%, L3A 12%, L3B 23%, L4 50%, L5 10% (the 35% level-3 share is split 1:2 between 3A and 3B by assumption). Must be a config value.

### 4.2 Units and routing

| Unit | Who goes there | Capacity (≈250 pts/day) | Stay | Tag |
|---|---|---|---|---|
| Registration | all; level-1 arrivals in parallel (never blocks SAUV) | 2 desks | triangular 2/3/5 min | [A] |
| Triage (IOA) | all walk-ins | 2 posts day, 1–2 night | triangular 3/5.5/10 min | [S] ~5–6 min |
| SAUV | L1, ~70% of L2, rare unstable 3A | 4 places | triangular 30/90/120 min | [S] role; [A] duration |
| Consultation boxes | L2 not in SAUV, 3A, 3B, L4 needing a stretcher | 8 | consultation lognormal mean 20 min | [S] Monastir 7 boxes; [A] duration |
| Fast track | L5 and simple L4 | 2 rooms | triangular 5/13/25 min | [S] guide p.40–41; Charles Nicolle |
| Tests (lab, imaging) | ~35–40% of box patients [A] | delays, not beds | lab mean 59 min; X-ray 20, ultrasound 86, CT 118 min | [S] Sousse |
| Observation (results-pending) | box patients waiting for test results / reassessment | 15–20 places [A] | total ~200 min typical | [S] Sousse 201 min |
| UHCD | ~9% of patients, mostly L2–3; stable only; expected discharge or uncertain diagnosis | 20 beds [A] (guideline 3–5 per 10,000 visits/yr) | lognormal median 12 h, cap 24 h | [S] UHCD guide 2024, DREES 2023 |
| USR | most severe patients, mainly from SAUV | 6 beds | lognormal mean 16 h, cap 24 h | [S] Charles Nicolle, Monastir |
| Exit | home, ward (~1 in 6 hospitalised elsewhere), ICU | ward bed availability causes boarding | — | [S] DREES |

Rules [S]:
- Payment never gates care: it moves to the exit (or is not modelled).
- Level 1 goes straight to SAUV; registration happens in parallel.
- UHCD is not a critical-care unit: unstable patients never go there.
- Re-assessment when a patient exceeds the target time for their level.

Arrivals [S, approximate]: Grand Tunis split 07–13 h 34.5%, 13–19 h 25.3%, 19–07 h 40.2%, giving ≈14.4 / 10.5 / 8.4 arrivals per hour at 250/day; Poisson within each block.

Old units dropped: `DESK` (no source), fixed 24 h stays, payment before triage, codes 3–4 to USR.

### 4.2a Staff (builder-check answer; values [A])

- Doctors are a SimPy resource separate from boxes: a consultation needs **a box and a doctor**. SAUV care also takes a doctor. Default headcount 4 by day (07–19 h) and 3 at night (19–07 h) [A]. Fast-track rooms are staffed by 1 dedicated doctor or nurse practitioner [A].
- Triage nurses are a resource: 2 posts by day, 1 at night [A].
- Staffing scenarios (night shift, staff sickness, triage nurse absent) change these counts.
- Team triage and the extra triage post take staff from a **flex pool**: 1 senior doctor and 1 nurse who otherwise work in the boxes [A]. Using the pool therefore costs box capacity, so the move has a real trade-off.

### 4.2b Ward and boarding (builder-check answer; values [A])

- Wards are one aggregate resource: "ward beds available for ED admissions". Beds free up as a Poisson process [A], calibrated so that the normal scenario has short boarding.
- Admitted patients **board** in the bed or box they occupy until a ward bed frees, and keep blocking it. That is what makes boarding hurt flow.
- "Ward exits −60%" in scenarios scales the bed-release rate.
- A boarder moved out by the supervisor goes to a **ward overflow area** (hallway beds on the ward, as in full-capacity protocols). It leaves the ED and frees the ED bed. Overflow has its own small capacity [A].

### 4.2c Patient attributes (builder-check answer)

At arrival each patient is generated with:
- a true FRENCH level (mix in 4.1);
- `stable` (false for all L1, and for a share of L2/3A [A]);
- `needs_stretcher`, `simple_case` (L4 eligible for fast track) [A];
- `needs_tests` (lab and/or imaging) [A];
- `outcome` (home, UHCD, USR, ward, ICU), drawn from the expected-admission rates per level in 4.1.

All probabilities live in one config file. There is no triage-error noise, because the sources give no undertriage rate. The triage agent's job is the priority score and placement, not guessing the level.

### 4.3 Metrics (definitions from ED benchmarking consensus) [S]

Reported per run and per level: door-to-triage, door-to-doctor, % seen within FRENCH target per level, ED length of stay (admitted and discharged reported **separately**), boarding time (admit decision to departure), LWBS rate (left without being seen), unit occupancy.
LWBS needs a patience model (how long a patient waits before leaving); none was found in the sources, so it is an **[A]** config value, documented as such. Only L4–L5 patients can leave before seeing a doctor [A].

Counting rules:
- Door-to-doctor is averaged over patients who saw a doctor.
- LWBS is reported next to door-to-doctor, so a policy can't look better by losing patients.
- In "% within target", an LWBS patient counts as **not** within target.

## 5. Agent system (approach chosen: per-patient graph + supervisor)

### 5.1 Approaches considered

1. **LLM decides everything live.** Rejected: thousands of calls per run, slow, costly, and not reproducible.
2. **Per-patient LangGraph graph only.** Reproducible, but it acts only on arrival and never re-routes patients already inside, so "real-time re-routing" would be weak.
3. **Per-patient graph + supervisor graph (chosen by the owner).** Deterministic scoring nodes for every patient, plus a supervisor that runs on a timer and on events and applies evidence-based moves. An optional LLM node writes plain-language explanations and reviews edge cases, with answers cached so benchmarks stay reproducible and free.

### 5.2 Graphs

- **Patient graph** (one invocation per arriving patient, called synchronously from the SimPy process): `triage` (FRENCH level + priority score) → `routing` (SAUV / box / fast track) → `resource` (pick a unit with capacity, or queue) → `guardrail` (validate against 5.3) → decision returned to the simulation.
- **Supervisor graph** (every N simulated minutes, N configurable, default 5 [A], and on events: unit full, patient over target time, staff change, arrival burst): `observe` (snapshot of ED state) → `detect` (which triggers fired) → `propose` (candidate moves) → `guardrail` → `apply` (in the Lab) or `suggest` (in the Control Room, where a human accepts or rejects).
- **Optional `explain` node**: an LLM writes a one-sentence reason per decision. Uses the Gemini client already in the project (B.AI is dropped: its client code, caches and key are removed), with a JSONL cache keyed by state. If no provider is available, a template sentence is used. Never on the benchmark's critical path.
- Every decision is logged as an event: time, agent, patient, action, reason, triggers. Both screens show this log.

### 5.3 Supervisor moves (each grounded in evidence) and guardrails

| Move | Trigger | Eligible | Evidence | Guardrail |
|---|---|---|---|---|
| Open an extra triage post | triage delay > 20 min, or > 8 arrivals per hour per post | all walk-ins | SFMU IOA referential (p.19): add triage posts above these thresholds | staff taken from the flex pool, never from SAUV |
| Send to fast track | waiting room above threshold and a fast-track room free | L5, simple L4 | fast track cuts wait, LOS and LWBS (Oredsson 2011; CJEM review) | never L1–3 |
| Team triage | door-to-doctor for L2 > 20 min or L3 > 60 min | new L2–3 arrivals | triage-area interventions −21.9 min LOS (BMC Emerg Med 2025 meta-analysis) | time-boxed; staff taken from a defined pool |
| Waiting-time priority ("accumulating priority") | always on for the agent policy | L3A–L5 | accumulating priority queue (Stanford, Taylor & Ziedins 2014) | never overtakes L1–2 |
| Move boarders out | ED over capacity and ≥3 patients waiting for a ward bed | admitted, stable | full-capacity protocols (evidence summary; weaker evidence, label as such) | stable patients only |
| Lend beds between units | UHCD full while SAUV has free capacity, or the reverse | stable L2–3 needing observation | dynamic bed assignment (weaker evidence) | bed returned immediately if an L1 arrives; never place unstable patients in UHCD |

**Priority score (the CV's "weighted prioritisation scoring algorithm")**, computed by the `triage` node and updated while the patient waits. It orders every queue for a box or doctor:

`score = base[level] + rate[level] × minutes_waited + contention_bonus`

- `base` puts L1 > L2 > 3A > 3B > 4 > 5.
- `rate[level]` is inversely proportional to the FRENCH target time (accumulating priority, Stanford et al. 2014), so each level accrues priority at the pace of its own target.
- `contention_bonus` is a small term [A]. It raises patients whose route is currently free (for example a fast-track candidate when fast track is idle), so free resources aren't left unused.
- The guardrail caps the score so that L3A–L5 never overtake L1–2.
- The weights are config values, unit-tested.
- The baseline uses a strict level-then-arrival order.

Which metric each lever moves:
- Door-to-triage improves only through the extra triage post move.
- Door-to-doctor and % within target improve through the priority score, fast track and team triage.
- The benchmark reports both metrics. Each CV claim names the metric it measured.

Hard safety rules, checked by `guardrail` on every decision (violations are rejected and logged, never applied):
- L1 always goes to SAUV and is never moved out of it while unstable.
- No move overtakes L1–2 in a queue.
- UHCD accepts stable patients only.
- Patients over their target time are flagged for re-assessment, never moved down.

Positioning: the closest published work is the Lille University Hospital multi-agent orchestration (−28% waiting time, in simulation on real data). Around 20% is plausible, but only our runs decide the number.

## 6. Scenarios and benchmark

### 6.1 Fifteen scenarios (parameterisation from the ED-simulation literature; values [A] where not sourced)

1. Normal weekday (250/day)
2. Weekend (lower volume, fewer staff)
3. Morning peak
4. Night shift (1 triage nurse, fewer doctors)
5. Low volume (≈100/day)
6. Seasonal flu surge (arrivals ×1.25–1.5, mix shifted toward L3)
7. Heat wave (arrivals up, more elderly L3A)
8. Mass casualty, small (+10 severe arrivals in one hour)
9. Mass casualty, large (+20 severe in one hour)
10. Staff sickness (−25% doctors)
11. Triage nurse absent for a shift
12. Imaging downtime (imaging delays ×3 for 4 hours)
13. Bed block (ward exits −60%)
14. Boarding crisis (bed block + high volume)
15. Combined: flu surge + bed block

Each scenario is a named, versioned config.

### 6.2 Benchmark

- Policies: **Fixed rules** (guideline-compliant baseline: FRENCH priority, static routing including fast track, no supervisor) vs **AI agents** (patient graph + supervisor, LLM off).
- 30 seeds per scenario per policy [A], common random numbers (same arrival stream for both policies under the same seed), 2–3 day runs with a warm-up period discarded [A].
- Output: per scenario, mean and 95% confidence interval for each metric in 4.3, plus the relative change. One command regenerates everything into `results/benchmark/` (JSON + CSV) and the frontend's Benchmark page reads it.
- The CV numbers come only from this output: "average wait" = door-to-doctor; "time to triage" = door-to-triage. If an improvement is not statistically clear, it is not claimed.
- **No overfitting:** agent thresholds and weights may be tuned only on **tuning seeds** (1–20). Reported numbers use separate **reporting seeds** (101–130) and are never tuned on. There is no target to hit. Whatever the reporting run shows is what gets reported, even if it is below 20% or 35%.

## 7. Backend and API

- FastAPI (existing `src/live/api.py` is replaced or rewritten).
- `GET /scenarios`: list of scenarios.
- `POST /runs` (scenario, seed, speed, policies) starts a run; the Lab runs both policies side by side.
- `WS /runs/{id}/stream`: streams simulation events (arrivals, moves, unit occupancy, agent decisions, KPI ticks) in simulated time, at the chosen speed.
- Lab runs: the live view streams **one seed**, with both policies stepped in lockstep on the same arrival stream. While it runs, the KPI tiles show that live run. A separate "Run N seeds" action runs the batch in the background (using the benchmark code). When it finishes, the tiles switch to the aggregate with confidence intervals and are labelled as such.
- Control Room mode: one run of the agent policy, on a chosen scenario and seed (default: normal weekday, seed 101).
  - Supervisor moves arrive as suggestions. `POST /runs/{id}/suggestions/{sid}` accepts or rejects one.
  - The simulation keeps running at the chosen speed. It has pause and resume controls (`POST /runs/{id}/pause|resume`).
  - A suggestion left untouched expires after 10 simulated minutes and is **not** applied. Rejected and expired suggestions are logged.
  - The runner must therefore be steppable and pausable: it advances SimPy in small time slices driven by the server loop.
- `GET /benchmark`: latest benchmark results.
- The old SQLite live mode (`data/*.db`, register/transfer/discharge endpoints) is retired unless the builder needs it for the Control Room.

## 8. Frontend (decided with the owner using mockups)

- Style: **light clinical** (calm, EHR-like; white cards on light grey, sky-blue accent). FRENCH level colours: red L1, orange L2, yellow L3A, green L3B, blue L4, purple L5 (taken from the IOA table).
- Navigation: Simulation Lab · Control Room · Benchmark report.
- **Simulation Lab** (main screen): left panel to choose a scenario, number of seeds and speed, with a "Run both" button. Top: three KPI tiles comparing fixed rules → AI agents (average wait, time to triage, % critical patients within target). Middle: two live mini views of the ED side by side (occupancy + queue). Below: chart of waiting patients over time (two lines). Bottom: agent decision log with reasons.
- **Control Room**: **unit columns** board (Waiting, Triage, SAUV, Boxes, Fast track, Observation, UHCD, USR), one card per patient with level colour, waiting time and a marker when over target. Supervisor suggestions appear as cards with Accept / Reject.
- **Benchmark report**: table and charts of the 15 scenarios with confidence intervals, generated from the benchmark output.
- Charts: Recharts (or similar), builder's choice.
- The old Streamlit dashboard is removed once the new frontend works.

## 9. Order of work

1. Repo hygiene: own git repo, `.gitignore`, remove the key from `.env.example`.
2. New ED model in the simulation (section 4) with tests, and an honest baseline measurement.
3. LangGraph patient graph + supervisor + guardrails (section 5) with tests.
4. Scenarios + benchmark (section 6). First real numbers.
5. API streaming (section 7).
6. Frontend (section 8).
7. README with how to reproduce the numbers, and the updated CV wording.

## 10. Calls made (owner can override)

- English UI with French unit names (SAUV, UHCD, USR), since the CV and portfolio are in English.
- Severity split of level 3 into 3A/3B as 1:2.
- Supervisor interval 5 simulated minutes; 30 seeds; LWBS patience distribution and test-ordering rate are assumptions.
- Capacities in 4.2 marked [A] are starting points.
- Doctors and triage nurses are resources, with a flex pool for team triage and the extra triage post (4.2a).
- Ward beds are one aggregate resource; moved boarders go to ward overflow (4.2b).
- No triage-error noise (4.2c).
- Exact priority-score formula; door-to-triage is moved only by the extra triage post (5.3).
- Tuning seeds are separate from reporting seeds, with no target-chasing (6.2).
- The Lab streams one seed live, with a separate N-seed aggregate. The Control Room keeps running, with pause, and suggestions expire unapplied after 10 sim-min (7).
- LWBS only for L4–5; LWBS counts against "% within target" (4.3).

## 11. Left to the builder

Internal module layout, exact distributions where marked [A] (documented in a single config file), chart library, styling details within the chosen style, test structure, how the SimPy process calls the LangGraph graph (sync invocation is expected).
