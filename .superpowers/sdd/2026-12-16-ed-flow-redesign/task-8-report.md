# Task 8 report

**Status: DONE_WITH_CONCERNS**

## What changed

- Added the pure priority scoring function and patient decision / move guardrails, including the specified rejection messages.
- Added `EDSimulation.apply_move` with logged apply/reject events, live stale-move checks, triage and team-triage flex capacity adjustments, bed lending / return, fast-track re-routing, boarder overflow handling, and immediate SAUV bed reclamation for L1 arrivals.
- Added snapshot state for active flex usage, lent beds, team triage, extra triage posts, and UHCD hallway patients.
- Team triage records doctor contact at triage completion. Diagnostic delays are pre-drawn per patient from that patient's service RNG so team triage can start the test clock at triage end without adding draws to the arrival stream.
- Added tests for score behavior, guardrail messages, move logging and idempotency, fast-track rerouting, overflow transfers, flex capacity, bed lending, and same-minute L1 reclaim.

## Verification

Raw output of `.venv-1/Scripts/python -m pytest -q`:

```text
........................................................................ [ 81%]
................                                                         [100%]
88 passed in 11.22s
```

`git diff --check` passed.

## Deviations and concerns

- Test-delay pre-drawing changes the subsequent per-patient service RNG sequence for patients who need tests. The controller ruling explicitly allows this for common-random-number alignment; arrival RNG behavior is unchanged.
- The new test suite covers the required move behavior through focused cases, but does not exhaustively test combinations of multiple simultaneous lends and repeated shift-window transitions.

## Commit

Commit message: `Add priority score, guardrails and move API`.
