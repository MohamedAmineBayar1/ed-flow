# ED Flow

![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-multi--agent-1C3C3C)
![SimPy](https://img.shields.io/badge/SimPy-discrete--event-4B8BBE)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React_19-20232A?logo=react&logoColor=61DAFB)

A discrete-event simulation of an emergency department (ED), with a LangGraph multi-agent policy that routes patients and adjusts staffing in real time. The project compares that policy against fixed rules on 15 scenarios, and ships a web app to watch both side by side or to supervise the agents live.

![Simulation Lab: fixed rules and AI agents run the same flu-surge patients side by side](docs/images/simulation-lab.png)

## Results

Paired benchmark: 15 scenarios × 30 reporting seeds × 2 policies, with both policies seeing identical patients for each seed. "±" is the 95% confidence interval.

| Normal weekday | Fixed rules | AI agents | Change |
|---|---|---|---|
| Door-to-doctor wait | 28.2 min | 23.3 min | **−15.7% ± 2.8** |
| Door-to-triage | 9.6 min | 4.8 min | **−49.0% ± 3.1** |
| Critical patients (levels 1–2) seen within target | 70.0% | 86.2% | **+16.2 pts ± 2.6** |

| Scenario | Door-to-doctor wait | Door-to-triage |
|---|---|---|
| Morning peak | 43.0 → 33.8 min (−17.5%) | 12.3 → 5.0 min (−58.1%) |
| Large mass casualty | 49.8 → 32.3 min (−31.7%) | 10.3 → 5.5 min (−45.0%) |
| Heat wave | 297.4 → 78.4 min (−52.8%) | 16.2 → 5.2 min (−66.5%) |
| Flu surge | 648.7 → 144.0 min (−68.5%) | 31.7 → 5.8 min (−81.0%) |
| Triage absence | 84.1 → 24.7 min (−70.5%) | 63.5 → 6.3 min (−89.9%) |

- Time-to-triage improves significantly in **15/15** scenarios, and door-to-doctor wait in **14/15** (staff sickness is not significant).
- The gain is 3–19% under ordinary load and 32–86% in the 7 overload scenarios.
- **Fair comparison.** The agents add no staff: an extra triage post takes a nurse out of a box. They do use 4 ward-overflow beds that the fixed rules never use, and much of the gain in the bed-block scenarios comes from those beds.
- In the 3 bed-block scenarios the ED gridlocks under both policies, so those waits are lower bounds.

All 15 scenarios, definitions, side effects (LWBS, boarding, length of stay) and limits are in [docs/results.md](docs/results.md).

## Screenshots

**Control Room**: one live ED where the supervisor agent only suggests moves, and staff accept or reject each one before it expires.

![Control Room with a pending "open extra triage post" suggestion](docs/images/control-room.png)

**Benchmark report**: every scenario with fixed-rules and agent results, the paired change and its confidence interval.

![Benchmark report table](docs/images/benchmark-report.png)

## The ED model

The model follows French and Tunisian ED organisation (sources in [docs/research/2026-12-16-ed-evidence.md](docs/research/2026-12-16-ed-evidence.md)):

- **Triage**: FRENCH scale (SFMU 2018/2020), 6 levels with target times to doctor: 1 = immediate, 2 = 20 min, 3A = 60, 3B = 90, 4 = 120, 5 = 240.
- **Units**: SAUV (resuscitation), boxes, fast track (levels 4–5 with simple needs), observation, UHCD (short-stay unit, stable patients, under 24 h), USR (close monitoring), and a ward-overflow area for boarders.
- **Flow**: arrival → registration → triage → placement → doctor → tests (lab and imaging in parallel) → reassessment → discharge or admission. Admitted patients board in the ED until a ward bed is released.
- **Capacities and timings** come from Tunisian and French sources where available (Monastir, La Rabta, Charles Nicolle, Sousse, DREES). Parameters without a source are marked `[A]` (assumption) in [src/edflow/params.py](src/edflow/params.py).
- **Reproducibility**: separate random streams for arrivals, service times (one per patient), routing and ward releases, so both policies see identical patients for a given seed.

## The agents

```
Per patient (on arrival)                      Supervisor (every 5 min and on events)

  triage ──► routing ──► resource ──► guardrail     observe ──► detect ──► propose ──► guardrail
                                         │                                                 │
                                    (explain)                                          (explain)
```

- **Patient graph**: confirms the FRENCH level, chooses a unit (SAUV, box, fast track) and computes a weighted priority score: `base(level) + (100 / target) × minutes waited + contention`. Patients therefore climb the queue as they near their target, and level 1 always goes first.
- **Supervisor graph**: reads the ED state, detects pressure (triage backlog, crowding, boarding, arrival bursts) and proposes moves:
  - open or close an extra triage post (a nurse moves from a box);
  - start or stop team triage (a doctor joins triage);
  - move eligible patients to fast track;
  - move boarders to the ward overflow area;
  - lend beds between units, and take them back for level-1 patients.
- **Guardrails** check every decision and move: capacity, level 1 only to SAUV, fast track only for level 5 or simple level 4 without a stretcher, stable patients only in UHCD, minimum hold times to avoid flapping, and no extra staff beyond the flex pool. Routing also tries to keep 2 SAUV beds free for level-1 patients.
- **Explanations** (optional): with a Gemini API key and `EDFLOW_USE_LLM=1`, the explain node rewrites each decision as a short sentence; without a key, built-in templates are used. Explanations never change a decision.

## Run it

Requirements: Python 3.13, Node 20.19+ (Vite 8).

```bash
python -m venv .venv
.venv/Scripts/activate        # Windows; use .venv/bin/activate on macOS/Linux
pip install -e ".[llm]"       # drop [llm] to skip the Gemini explainer
pip install pytest httpx

python -m edflow.api          # API on http://127.0.0.1:8000

cd frontend
npm install
npm run dev                   # app on http://localhost:5173 (proxies /api to the API)
```

To use Gemini explanations, set `GEMINI_API_KEY` and `EDFLOW_USE_LLM=1` in the environment before starting the API. Without them, the built-in templates are used.

The app has three pages:

- **Simulation Lab**: one scenario run twice in lockstep (fixed rules vs agents), with live KPIs, both ED floors, a waiting-patients chart and the agents' decision log.
- **Control Room**: one live ED where the supervisor only suggests moves; you accept or reject each one before it expires. Pausing freezes the clock and the countdowns.
- **Benchmark report**: the results of the last benchmark run, per scenario, with confidence intervals.

## Reproduce the benchmark

```bash
python -m edflow.benchmark --seeds reporting --scenarios all --days 3
```

Each run is a 1-day warm-up, 3 measured days of arrivals, then a drain of up to 48 h with no new arrivals so the measured patients can finish. This runs 15 scenarios × 30 seeds × 2 policies (about 16 minutes on 8 cores) and writes `results/benchmark/summary.json`, `summary.csv` and `runs.jsonl`. It refuses to run the reporting seeds on a modified git tree, and records the commit and a hash of all parameters in the output. Use `--seeds tuning` (seeds 1–20) while changing the policy; the reporting seeds are kept for the final numbers.

## Tests

```bash
python -m pytest              # fast suite (~45 s)
python -m pytest -m slow      # long simulation tests (~70 s)
cd frontend && npm test && npm run lint && npm run build
```

## Layout

```
src/edflow/
  model/       patients, FRENCH triage, arrivals
  sim/         SimPy engine, patient flow, beds, metrics
  policy/      policy interface and the fixed-rules baseline
  agents/      patient graph, supervisor graph, scoring, guardrails, explainer
  api/         FastAPI app, WebSocket streaming, run manager
  scenarios.py the 15 scenarios
  benchmark.py paired benchmark with confidence intervals
frontend/      React + Vite app (Simulation Lab, Control Room, Benchmark report)
docs/          design spec, plan, research notes, results
```
