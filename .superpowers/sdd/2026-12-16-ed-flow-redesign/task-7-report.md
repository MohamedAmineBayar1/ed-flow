# Task 7 report

**Status: DONE**

## What changed

- Added all 15 named scenarios with documented assumptions, unique titles, and one-sentence descriptions.
- Added the time-windowed staffing override to `Scenario` and the simulation engine. The triage absence applies only during minutes 1440–2880; normal staffing resumes at the end. Windowed scenarios reject non-shift capacity and staff overrides, and emit staff-change events at both boundaries.
- Added scenario tests for the scenario registry, full runs, MCI arrivals, mix validity, default-derived sickness staffing, window activation/expiry, and invalid window overrides.

## Raw full-suite pytest output

Command: `.venv-1/Scripts/python -m pytest -q`

```text
........................................................................ [ 94%]
....                                                                     [100%]
76 passed in 10.64s
```

## Concerns

None known.
