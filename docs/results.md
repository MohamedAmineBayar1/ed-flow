# Benchmark results

All numbers on this page come from `results/benchmark/summary.json`, produced by:

```
python -m edflow.benchmark --seeds reporting --scenarios all --days 3
```

| Item | Value |
|---|---|
| Code | commit `8f0f5f2`, clean tree (`git_dirty: false`) |
| Seeds | reporting seeds 101–130 (30 seeds; never used for tuning, which used seeds 1–20) |
| Horizon | 1-day warm-up (1440 min, discarded), then 3 measured days per run |
| Design | paired: for each seed, the fixed-rules policy and the agent policy see the same arrivals and the same service times (common random numbers) |
| Statistics | mean of 30 paired runs; "±" is the 95% confidence half-width (t distribution, 29 df); a change is significant when the CI of the paired difference excludes 0 |

## What is compared

- **Fixed rules**: FRENCH priority order (level first, then arrival time), fixed unit placement, fixed staffing.
- **Agents**: a LangGraph patient graph (triage → routing → resource → guardrail) with a weighted priority score, plus a LangGraph supervisor that can open an extra triage post, start team triage, move patients to fast track, move boarders to a ward overflow area and lend beds between units.

The supervisor gets **no extra staff**. Opening a triage post takes a nurse out of a box (one box closes), and team triage takes a doctor off the floor. Every move goes through guardrails (capacity checks, a reserve of 2 SAUV beds for level-1 patients, minimum hold times).

## Metric definitions

- **Door-to-triage**: arrival to start of triage, minutes.
- **Door-to-doctor** ("average wait"): arrival to first doctor contact, minutes. Patients who leave without being seen (LWBS) are excluded.
- **Critical within target**: share of level-1 and level-2 patients seen within their FRENCH target (L1 immediately, L2 within 20 min).
- **LWBS**: share of patients who leave without being seen. Only levels 4–5 may leave; their patience is an assumption (exponential, mean 180 min) because no source was found for it.
- **Boarding**: admitted patients, admission decision to departure from the ED, minutes.

Relative changes are the mean of the per-seed relative changes. "n.s." means not significant.

## Waiting times

| Scenario | Door-to-triage, min | Change | Door-to-doctor, min | Change |
|---|---|---|---|---|
| Normal weekday | 9.5 → 4.8 | -47.1% ± 3.7 | 28.0 → 23.1 | -15.0% ± 3.6 |
| Weekend | 6.6 → 4.7 | -28.3% ± 2.8 | 26.5 → 25.4 | -4.0% ± 1.6 |
| Morning peak | 12.3 → 5.1 | -57.4% ± 3.0 | 42.5 → 33.3 | -16.2% ± 4.5 |
| Night shift | 9.5 → 4.8 | -47.2% ± 3.8 | 32.1 → 28.4 | -10.0% ± 2.8 |
| Low volume | 4.1 → 4.0 | -2.3% ± 1.2 | 11.5 → 11.4 | -0.6% ± 0.4 |
| Flu surge | 30.7 → 5.9 | -79.6% ± 2.9 | 201.7 → 97.1 | -41.6% ± 8.5 |
| Heat wave | 16.0 → 5.1 | -65.8% ± 3.4 | 110.8 → 62.6 | -32.7% ± 8.8 |
| Small mass casualty | 9.8 → 5.0 | -47.9% ± 3.2 | 33.9 → 26.3 | -19.0% ± 4.4 |
| Large mass casualty | 10.6 → 6.0 | -42.0% ± 5.1 | 52.3 → 34.4 | -31.4% ± 4.2 |
| Staff sickness | 9.5 → 4.8 | -47.3% ± 3.8 | 39.7 → 36.2 | -7.4% ± 3.4 |
| Triage absence | 103.3 → 7.2 | -93.0% ± 0.3 | 124.4 → 25.1 | -79.6% ± 1.3 |
| Imaging downtime | 9.5 → 4.8 | -47.1% ± 3.7 | 28.0 → 23.1 | -14.9% ± 4.0 |
| Bed block | 9.4 → 5.5 | -39.2% ± 5.5 | 158.8 → 71.4 | -45.5% ± 9.8 |
| Boarding crisis | 18.9 → 7.9 | -56.2% ± 6.7 | 275.2 → 118.1 | -52.3% ± 10.4 |
| Flu surge with bed block | 29.3 → 10.3 | -63.7% ± 8.5 | 309.4 → 90.0 | -61.5% ± 13.8 |

Both waiting times fall significantly in all 15 scenarios. The effect grows with crowding: 0.6% in the low-volume scenario, 4–19% in ordinary-load scenarios, 31–80% when the ED is overloaded (flu surge, heat wave, large mass casualty, bed block, boarding crisis, flu surge with bed block, triage absence).

Imaging downtime is almost the same as the normal weekday: the slowdown lasts 4 hours out of 3 measured days and acts after the doctor has seen the patient, so it barely affects these two metrics.

## Safety and side effects

| Scenario | Critical (L1+L2) within target | L1 door-to-doctor, min | LWBS | Boarding, min |
|---|---|---|---|---|
| Normal weekday | 70.2% → 87.7% (+17.5 ± 3.5 pts) | 2.2 → 2.1 (-0.1 ± 1.1) (n.s.) | 10.5% → 9.3% (-1.2 ± 0.7 pts) | 125.1 → 123.3 (-1.8 ± 5.5) (n.s.) |
| Weekend | 70.3% → 76.6% (+6.3 ± 4.1 pts) | 3.7 → 3.4 (-0.3 ± 1.8) (n.s.) | 10.1% → 9.5% (-0.6 ± 0.2 pts) | 66.7 → 62.4 (-4.3 ± 3.7) |
| Morning peak | 51.7% → 79.8% (+28.1 ± 5.2 pts) | 1.7 → 1.7 (+0.1 ± 0.9) (n.s.) | 17.6% → 16.6% (-1.0 ± 0.8 pts) | 181.6 → 177.9 (-3.7 ± 8.8) (n.s.) |
| Night shift | 61.8% → 80.1% (+18.3 ± 3.9 pts) | 3.8 → 3.3 (-0.6 ± 1.4) (n.s.) | 12.5% → 11.3% (-1.3 ± 0.5 pts) | 119.3 → 118.6 (-0.8 ± 5.7) (n.s.) |
| Low volume | 95.6% → 96.4% (+0.8 ± 1.2 pts) (n.s.) | 0.0 → 0.0 (+0.0 ± 0.0) (n.s.) | 1.8% → 1.7% (-0.0 ± 0.0 pts) (n.s.) | 9.4 → 10.1 (+0.8 ± 1.6) (n.s.) |
| Flu surge | 17.7% → 79.5% (+61.8 ± 4.9 pts) | 24.7 → 13.3 (-11.4 ± 14.3) (n.s.) | 37.4% → 32.8% (-4.6 ± 1.5 pts) | 441.8 → 370.4 (-71.3 ± 32.9) |
| Heat wave | 43.1% → 79.3% (+36.2 ± 6.7 pts) | 7.6 → 3.4 (-4.2 ± 5.3) (n.s.) | 28.8% → 26.6% (-2.2 ± 1.2 pts) | 386.9 → 346.4 (-40.4 ± 14.6) |
| Small mass casualty | 42.0% → 65.8% (+23.7 ± 3.8 pts) | 17.0 → 12.0 (-5.0 ± 4.5) | 11.4% → 10.5% (-0.9 ± 0.6 pts) | 162.6 → 153.7 (-8.9 ± 7.0) |
| Large mass casualty | 26.4% → 41.8% (+15.4 ± 2.9 pts) | 57.8 → 55.4 (-2.5 ± 10.6) (n.s.) | 12.7% → 12.0% (-0.6 ± 0.7 pts) (n.s.) | 196.7 → 177.1 (-19.6 ± 13.3) |
| Staff sickness | 52.9% → 69.2% (+16.2 ± 4.8 pts) | 4.8 → 5.2 (+0.4 ± 1.1) (n.s.) | 16.2% → 15.0% (-1.2 ± 0.7 pts) | 111.5 → 108.7 (-2.8 ± 6.0) (n.s.) |
| Triage absence | 20.2% → 75.5% (+55.2 ± 5.7 pts) | 2.1 → 3.0 (+1.0 ± 1.7) (n.s.) | 30.3% → 9.9% (-20.4 ± 1.1 pts) | 111.3 → 121.3 (+10.0 ± 28.7) (n.s.) |
| Imaging downtime | 70.1% → 87.9% (+17.9 ± 3.3 pts) | 2.8 → 2.0 (-0.8 ± 1.6) (n.s.) | 10.5% → 9.3% (-1.2 ± 0.7 pts) | 125.4 → 123.3 (-2.0 ± 6.3) (n.s.) |
| Bed block | 48.3% → 84.3% (+36.0 ± 7.9 pts) | 132.0 → 84.5 (-47.5 ± 64.6) (n.s.) | 53.9% → 48.7% (-5.2 ± 2.5 pts) | 1401.1 → 1229.4 (-171.7 ± 67.8) |
| Boarding crisis | 23.4% → 78.1% (+54.7 ± 7.1 pts) | 56.7 → 57.6 (-7.9 ± 57.2) (n.s.) | 71.6% → 67.1% (-4.5 ± 2.7 pts) | 1588.6 → 1368.5 (-220.1 ± 81.7) |
| Flu surge with bed block | 8.9% → 77.7% (+68.7 ± 8.3 pts) | 163.8 → 41.3 (-123.9 ± 143.7) (n.s.) | 71.0% → 69.2% (-1.9 ± 2.9 pts) (n.s.) | 1689.2 → 1409.6 (-321.5 ± 97.3) |

- **Critical patients**: the share of L1+L2 patients seen within target rises significantly in 14 of 15 scenarios (not significant in the low-volume scenario).
- **Level 1**: no significant change in 14 of 15 scenarios; in the small mass-casualty scenario it falls by 5.0 ± 4.5 min. L1 patients are few per run, so these intervals are wide. The agents do not make L1 waits worse in any scenario at the 95% level.
- **LWBS**: falls slightly in 12 of 15 scenarios (not significant in low volume, large mass casualty and flu surge with bed block). LWBS stays very high in the three bed-block scenarios (49–72%); these are stress tests, not realistic operating points, and the LWBS level depends on the unsourced patience assumption.
- **Boarding**: falls in the overloaded scenarios through ward-overflow moves; no significant change in most ordinary-load scenarios.

## Statements supported by these results

Use these sentences, or weaker ones. Each names its metric, scenario set and interval.

1. "Built a LangGraph multi-agent system (per-patient graph plus a supervisor) that re-routes emergency-department flow; on a normal weekday it cut simulated mean door-to-doctor wait by 15% (95% CI ±3.6%) and by 31–80% in 7 overload scenarios, with no added staff."
2. "Weighted prioritisation over the 6 FRENCH triage levels plus dynamic triage staffing cut simulated time-to-triage by 47% on a normal weekday (95% CI ±3.7%) and raised the share of critical patients seen within target from 70% to 88%."
3. "Validated across 15 simulated scenarios × 30 paired seeds (common random numbers, held-out seeds); improvements in wait and triage time were significant in all 15."

### Compared with the original CV claims

| Claim | Measured |
|---|---|
| "cutting simulated wait by 20%" | Normal weekday −15.0% ± 3.6. Across the 15 scenarios the median is −19.0% (small mass casualty). Write −15% for a normal day, or give the range; "20%" on its own is not supported. |
| "cutting time-to-triage by 35%" | −47.1% ± 3.7 on a normal weekday. Most of this comes from the supervisor opening a second triage post at busy times, not from the priority score alone; word it as in statement 2. |
| "5 urgency tiers" | The model uses the FRENCH scale, which has 6 levels (1, 2, 3A, 3B, 4, 5). |
| "15 simulated scenarios" | Supported: 15 scenarios, each run on 30 paired seeds. |

## Limits

- Parameters marked `[A]` in `src/edflow/params.py` are assumptions; sources for the others are listed in `docs/research/2026-12-16-ed-evidence.md`. The model is not calibrated against a specific hospital's data.
- The fixed baseline is a reasonable rule set, not a measured real-world process; gains are relative to that baseline.
- Door-to-doctor excludes LWBS patients. LWBS also falls under the agent policy, so the exclusion does not create the improvement, but it does affect the absolute values.
