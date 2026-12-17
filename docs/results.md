# Benchmark results

All numbers on this page come from `results/benchmark/summary.json`, produced by:

```
python -m edflow.benchmark --seeds reporting --scenarios all --days 3
```

| Item | Value |
|---|---|
| Code | commit `7de182a`, clean tree (`git_dirty: false`) |
| Seeds | reporting seeds 101–130 (30 seeds; never used for tuning, which used seeds 1–20) |
| Horizon | 1 warm-up day (discarded), then 3 measured days of arrivals, then a drain of up to 48 h with no new arrivals so the measured patients can finish |
| Cohort | patients who arrive during the 3 measured days |
| Design | paired: for each seed, the fixed-rules policy and the agent policy see the same arrivals and the same service times (common random numbers) |
| Statistics | mean of 30 paired runs; "±" is the 95% confidence half-width (t distribution, 29 df); a change is significant when the CI of the paired difference excludes 0 |

## What is compared

- **Fixed rules**: FRENCH priority order (level first, then arrival time), fixed unit placement, fixed staffing.
- **Agents**: a LangGraph patient graph (triage → routing → resource → guardrail) with a weighted priority score, plus a LangGraph supervisor that can open an extra triage post, start team triage, move patients to fast track, move admitted boarders to a ward-overflow area and lend beds between units.

What the agents get that the fixed rules do not:

- **No extra staff.** Opening a triage post takes a nurse out of a box (one box closes), and team triage takes a doctor off the floor.
- **Extra places.** Only the agents use the 4-bed ward-overflow area and bed lending between units. A boarder moved to overflow counts as having left the ED at that moment, so their boarding time ends there, not when a ward bed frees up. Much of the gain in the bed-block scenarios comes from this.

Every patient decision and supervisor move passes guardrails: capacity checks, level 1 only to SAUV, fast track only for level 5 or simple level-4 patients who need no stretcher, stable patients only in UHCD, and minimum hold times against flapping. Routing also keeps 2 SAUV beds free for level-1 patients when it can (a routing preference, not a hard guardrail: unstable level-2 patients may still use them).

## Metric definitions

- **Door-to-triage**: arrival to start of triage, minutes. Level-1 patients go straight to SAUV and have no triage time.
- **Door-to-doctor** ("average wait"): arrival to first doctor contact, minutes. Patients who leave without being seen (LWBS) are excluded.
- **Critical within target**: share of level-1 and level-2 patients seen within their FRENCH target (L1 immediately, L2 within 20 min). A patient never seen counts as a miss.
- **LWBS**: share of the cohort who leave without being seen. Only levels 4–5 may leave; their patience is an assumption (exponential, mean 180 min) because no source was found for it.
- **Boarding**: admitted patients, admission decision to departure from the ED, minutes.
- **Patients still in the ED at the end.** In three scenarios (bed block, boarding crisis, flu surge with bed block) the ED gridlocks: boxes fill with boarders and the queue does not clear even after the 48-hour drain. For these patients:
  - the waits count with the time waited so far, so those means are **lower bounds**;
  - length of stay and boarding cover only patients who left;
  - the counts are in the last table.

Relative changes are the mean of the per-seed relative changes. "n.s." means not significant.

## Waiting times

| Scenario | Door-to-triage, min | Change | Door-to-doctor, min | Change |
|---|---|---|---|---|
| Normal weekday | 9.6 → 4.8 | -49.0% ± 3.1 | 28.2 → 23.3 | -15.7% ± 2.8 |
| Weekend | 6.7 → 4.7 | -29.5% ± 2.2 | 25.8 → 24.9 | -3.4% ± 1.4 |
| Morning peak | 12.3 → 5.0 | -58.1% ± 2.5 | 43.0 → 33.8 | -17.5% ± 4.8 |
| Night shift | 9.6 → 4.8 | -49.1% ± 3.1 | 33.0 → 30.6 | -7.4% ± 2.8 |
| Low volume | 4.1 → 4.0 | -2.2% ± 1.1 | 11.5 → 11.5 | -0.6% ± 0.3 |
| Flu surge | 31.7 → 5.8 | -81.0% ± 2.0 | 648.7 → 144.0 | -68.5% ± 7.2 |
| Heat wave | 16.2 → 5.2 | -66.5% ± 2.7 | 297.4 → 78.4 | -52.8% ± 10.1 |
| Small mass casualty | 9.7 → 4.9 | -48.8% ± 2.7 | 34.0 → 26.0 | -19.2% ± 4.1 |
| Large mass casualty | 10.3 → 5.5 | -45.0% ± 4.0 | 49.8 → 32.3 | -31.7% ± 4.2 |
| Staff sickness | 9.6 → 4.8 | -49.1% ± 3.1 | 40.5 → 38.9 | -3.8% ± 3.1 (n.s.) |
| Triage absence | 63.5 → 6.3 | -89.9% ± 0.5 | 84.1 → 24.7 | -70.5% ± 1.6 |
| Imaging downtime | 9.6 → 4.8 | -49.0% ± 3.1 | 28.4 → 23.3 | -15.8% ± 3.2 |
| Bed block | 9.6 → 5.8 | -38.7% ± 5.2 | 1431.6 → 195.1 | -86.1% ± 3.9 |
| Boarding crisis | 19.9 → 10.8 | -45.2% ± 8.2 | 2457.6 → 587.5 | -77.5% ± 6.8 |
| Flu surge with bed block | 31.7 → 14.4 | -53.5% ± 9.6 | 3208.8 → 726.5 | -78.5% ± 7.1 |

- **Door-to-triage** falls significantly in all 15 scenarios.
- **Door-to-doctor** falls significantly in 14 of 15 (not significant under staff sickness).
- **The effect grows with crowding:**
  - 0.6% at low volume;
  - 3–19% under ordinary load (weekend, night shift, staff sickness, normal weekday, imaging downtime, morning peak, small mass casualty);
  - 32–86% when the ED is overloaded (large mass casualty, heat wave, flu surge, triage absence and the three bed-block scenarios).
- **The bed-block scenarios are gridlock stress tests.** The fixed policy's door-to-doctor there is 24–53 hours, and those values are lower bounds. Read the percentages as "the agents avoid gridlock much longer", not as precise effect sizes.
- **Imaging downtime** is almost the same as the normal weekday. The slowdown lasts 4 hours out of 3 measured days and acts after the doctor has seen the patient.

## Safety and side effects

| Scenario | Critical (L1+L2) within target | L1 door-to-doctor, min | LWBS | Boarding, min |
|---|---|---|---|---|
| Normal weekday | 70.0% → 86.2% (+16.2 ± 2.6 pts) | 1.8 → 1.7 (-0.1 ± 0.6) (n.s.) | 9.8% → 8.9% (-0.9 ± 0.6 pts) | 124.5 → 124.0 (-0.5 ± 5.1) (n.s.) |
| Weekend | 69.9% → 77.0% (+7.1 ± 2.7 pts) | 4.0 → 2.9 (-1.2 ± 1.4) (n.s.) | 9.4% → 9.0% (-0.4 ± 0.1 pts) | 66.8 → 64.4 (-2.4 ± 3.7) (n.s.) |
| Morning peak | 53.6% → 78.8% (+25.3 ± 3.7 pts) | 2.4 → 1.7 (-0.7 ± 1.0) (n.s.) | 16.8% → 15.9% (-1.0 ± 0.6 pts) | 202.8 → 198.1 (-4.7 ± 6.3) (n.s.) |
| Night shift | 61.5% → 77.4% (+15.9 ± 3.1 pts) | 2.9 → 2.8 (-0.1 ± 0.6) (n.s.) | 11.8% → 10.9% (-0.9 ± 0.4 pts) | 118.9 → 115.2 (-3.7 ± 4.6) (n.s.) |
| Low volume | 97.1% → 97.6% (+0.5 ± 0.7 pts) (n.s.) | 0.0 → 0.0 (+0.0 ± 0.0) (n.s.) | 1.7% → 1.7% (-0.0 ± 0.0 pts) (n.s.) | 7.6 → 8.1 (+0.5 ± 1.0) (n.s.) |
| Flu surge | 18.6% → 81.1% (+62.5 ± 4.5 pts) | 27.0 → 8.3 (-18.7 ± 15.6) | 31.1% → 28.3% (-2.8 ± 0.7 pts) | 445.4 → 359.9 (-85.5 ± 17.9) |
| Heat wave | 40.6% → 81.5% (+40.9 ± 5.1 pts) | 20.1 → 4.4 (-15.7 ± 19.2) (n.s.) | 25.2% → 23.9% (-1.3 ± 0.7 pts) | 405.1 → 357.7 (-47.4 ± 15.0) |
| Small mass casualty | 51.6% → 73.2% (+21.5 ± 3.0 pts) | 13.4 → 8.9 (-4.6 ± 4.7) (n.s.) | 10.6% → 9.6% (-1.0 ± 0.5 pts) | 154.8 → 145.7 (-9.2 ± 8.3) |
| Large mass casualty | 36.5% → 54.8% (+18.3 ± 3.3 pts) | 47.0 → 41.5 (-5.5 ± 9.0) (n.s.) | 11.8% → 11.2% (-0.6 ± 0.6 pts) (n.s.) | 188.6 → 170.5 (-18.1 ± 11.4) |
| Staff sickness | 53.1% → 66.8% (+13.6 ± 3.6 pts) | 4.2 → 4.9 (+0.7 ± 0.9) (n.s.) | 15.2% → 14.6% (-0.7 ± 0.4 pts) | 111.0 → 105.4 (-5.6 ± 4.3) |
| Triage absence | 42.2% → 79.4% (+37.2 ± 3.8 pts) | 2.3 → 2.1 (-0.3 ± 1.2) (n.s.) | 22.4% → 9.2% (-13.2 ± 0.9 pts) | 126.9 → 123.1 (-3.8 ± 23.1) (n.s.) |
| Imaging downtime | 69.9% → 86.2% (+16.3 ± 2.7 pts) | 3.2 → 1.7 (-1.5 ± 3.1) (n.s.) | 9.8% → 8.9% (-0.9 ± 0.6 pts) | 125.2 → 124.4 (-0.8 ± 5.9) (n.s.) |
| Bed block | 34.6% → 83.3% (+48.7 ± 7.2 pts) | 173.2 → 121.5 (-51.7 ± 89.4) (n.s.) | 43.5% → 42.2% (-1.3 ± 1.6 pts) (n.s.) | 1673.6 → 1594.5 (-79.1 ± 54.9) |
| Boarding crisis | 12.5% → 64.4% (+51.9 ± 7.2 pts) | 335.8 → 196.0 (-139.8 ± 80.5) | 50.5% → 48.8% (-1.6 ± 1.2 pts) | 1839.0 → 1736.4 (-102.6 ± 58.9) |
| Flu surge with bed block | 5.7% → 62.2% (+56.5 ± 8.5 pts) | 286.1 → 283.7 (-2.4 ± 117.7) (n.s.) | 40.4% → 39.8% (-0.6 ± 1.2 pts) (n.s.) | 1846.5 → 1732.8 (-113.8 ± 58.0) |

- **Critical patients**: the share of L1+L2 patients seen within target rises significantly in 14 of 15 scenarios (not significant at low volume).
- **Level 1**: door-to-doctor falls significantly in flu surge (−18.7 ± 15.6 min) and boarding crisis (−139.8 ± 80.5 min). It does not change significantly in the other 13 scenarios, and it does not get significantly worse in any. Level-1 patients are few per run, so these intervals are wide.
- **LWBS**: falls significantly in 11 of 15 scenarios (not significant in low volume, large mass casualty, bed block, flu surge with bed block). LWBS stays very high in the three bed-block scenarios (40–51%); its level depends on the unsourced patience assumption.
- **Boarding**: falls significantly in 8 of 15 scenarios, mostly the overloaded ones, through ward-overflow moves (see above: boarding ends at the overflow move).

## Patients still in the ED at the end, and length of stay

| Scenario | Still in ED at end (fixed / agents) | Never seen by a doctor (fixed / agents) | Admitted LOS, min |
|---|---|---|---|
| Normal weekday | 0.0 / 0.0 | 0.0 / 0.0 | 525.0 → 519.6 (-5.4 ± 3.9) |
| Weekend | 0.0 / 0.0 | 0.0 / 0.0 | 485.2 → 485.4 (+0.2 ± 3.5) (n.s.) |
| Morning peak | 0.0 / 0.0 | 0.0 / 0.0 | 585.9 → 578.6 (-7.3 ± 3.8) |
| Night shift | 0.0 / 0.0 | 0.0 / 0.0 | 528.1 → 524.8 (-3.3 ± 5.5) (n.s.) |
| Low volume | 0.0 / 0.0 | 0.0 / 0.0 | 433.8 → 436.5 (+2.8 ± 3.7) (n.s.) |
| Flu surge | 3.6 / 2.2 | 2.1 / 0.0 | 1246.0 → 1241.2 (-4.8 ± 22.2) (n.s.) |
| Heat wave | 0.3 / 0.1 | 0.0 / 0.0 | 933.5 → 917.6 (-15.9 ± 22.7) (n.s.) |
| Small mass casualty | 0.0 / 0.0 | 0.0 / 0.0 | 567.0 → 547.5 (-19.6 ± 7.7) |
| Large mass casualty | 0.0 / 0.0 | 0.0 / 0.0 | 641.5 → 600.4 (-41.1 ± 9.9) |
| Staff sickness | 0.0 / 0.0 | 0.0 / 0.0 | 530.1 → 526.8 (-3.3 ± 5.6) (n.s.) |
| Triage absence | 0.0 / 0.0 | 0.0 / 0.0 | 597.4 → 521.1 (-76.3 ± 15.8) |
| Imaging downtime | 0.0 / 0.0 | 0.0 / 0.0 | 527.4 → 521.0 (-6.4 ± 4.6) |
| Bed block | 67.7 / 53.4 | 51.8 / 6.1 | 2022.4 → 2037.8 (+15.5 ± 72.7) (n.s.) |
| Boarding crisis | 185.9 / 155.5 | 165.5 / 41.4 | 2333.0 → 2506.2 (+173.2 ± 119.4) |
| Flu surge with bed block | 360.5 / 337.5 | 339.7 / 83.5 | 2618.2 → 2740.9 (+122.7 ± 167.9) (n.s.) |

- No patient is left in the ED at the end in 10 of 15 scenarios, and fewer than 4 per run in flu surge and heat wave.
- In the three gridlock scenarios many patients are still in the ED. The fixed policy leaves far more of them never seen by a doctor (52–340 per run) than the agents (6–84).
- **Admitted length of stay:**
  - falls in 6 scenarios;
  - **rises significantly in the boarding crisis (+173 ± 119 min)**. The agents see more patients there, but admitted patients still wait for the few ward beds;
  - in the gridlock scenarios it covers only patients who left, so it is biased in an unknown direction.

## Statements supported by these results

Use these sentences, or weaker ones. Each names its metric, scenario set and interval.

1. "Built a LangGraph multi-agent system (per-patient graph plus a supervisor) that re-routes emergency-department flow without adding staff; in a discrete-event simulation it cut mean door-to-doctor wait by 16% on a normal weekday (95% CI ±2.8%) and by 32–86% in 7 overload scenarios."
2. "Weighted prioritisation over the 6 FRENCH triage levels plus dynamic triage staffing cut simulated time-to-triage by 49% on a normal weekday (95% CI ±3.1%) and raised the share of critical patients seen within target from 70% to 86%."
3. "Validated across 15 simulated scenarios × 30 paired seeds (common random numbers, held-out seeds); time-to-triage improved significantly in all 15 scenarios and wait time in 14."

### Compared with the original CV claims

| Claim | Measured |
|---|---|
| "cutting simulated wait by 20%" | Normal weekday −15.7% ± 2.8. The median across the 15 scenarios is −19.2% (small mass casualty). Write "16% on a normal weekday" or give the range; "20%" on its own is not supported. |
| "cutting time-to-triage by 35%" | −49.0% ± 3.1 on a normal weekday. Most of this comes from the supervisor opening an extra triage post at busy times, not from the priority score alone; word it as in statement 2. |
| "5 urgency tiers" | The model uses the FRENCH scale, which has 6 levels (1, 2, 3A, 3B, 4, 5). |
| "15 simulated scenarios" | Supported: 15 scenarios, each run on 30 paired seeds. |

## Limits

- **Assumptions.** Parameters marked `[A]` in `src/edflow/params.py` are assumptions. Sources for the others are listed in `docs/research/2026-12-16-ed-evidence.md`. The model is not calibrated against a specific hospital's data.
- **Baseline.** The fixed baseline is a reasonable rule set, not a measured real-world process; gains are relative to that baseline.
- **Unequal places.** The agents can use overflow beds and bed lending that the baseline never uses (see "What is compared"). No ablation separates that effect from the staffing and routing decisions.
- **Level-1 random draws.** Their order can depend on doctor availability, so common random numbers hold slightly less tightly for level-1 patients.
- **Multiple comparisons.** About 40 metrics × 15 scenarios are reported with no correction. The claims above rest on the primary metrics, where effects are large.
