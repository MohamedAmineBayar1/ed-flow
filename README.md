# ED Flow

A discrete-event simulation of an emergency department (ED), with a LangGraph multi-agent policy that routes patients and adjusts staffing in real time. The project compares that policy against fixed rules on 15 scenarios, and ships a web app to watch both side by side or to supervise the agents live.

Headline result (reporting seeds 101–130, normal weekday): mean door-to-doctor wait 28.2 → 23.3 min (−15.7% ± 2.8), door-to-triage 9.6 → 4.8 min (−49.0% ± 3.1), critical patients seen within target 70% → 86%. Time-to-triage improves significantly in all 15 scenarios and wait time in 14. The agents add no staff, but they do use 4 ward-overflow beds that the fixed rules never use. Full tables, definitions, side effects and limits are in [docs/results.md](docs/results.md).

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
