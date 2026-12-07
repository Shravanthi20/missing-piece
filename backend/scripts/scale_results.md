# Re-plan scale benchmark

Generated 2026-12-07 16:33 by `python -m scripts.scale` (10 generated days per size, one stall per day, seed 11).

| Bays | Technicians | Jobs a day (avg / max) | Days | Median solve | Max solve | Proven optimal | Feasible, not proven | No plan | Jobs not fitted |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 4 | 4 | 16 / 19 | 10 | 3.57 s | 5.02 s | 6 of 10 | 4 | 0 | 0 |
| 12 | 12 | 56 / 63 | 10 | 5.05 s | 5.06 s | 0 of 10 | 10 | 0 | 2 |
| 20 | 20 | 95 / 101 | 10 | 5.12 s | 5.22 s | 0 of 10 | 10 | 0 | 10 |
| 40 | 40 | 201 / 218 | 10 | 5.43 s | 5.49 s | 0 of 10 | 0 | 10 | 1484 |
| 60 | 60 | 305 / 313 | 10 | 5.91 s | 6.33 s | 0 of 10 | 0 | 10 | 2217 |

Solver as the app runs it: 5 s wall-clock limit, no deterministic work limit, one worker. Times are wall-clock for the whole `solve()` call (model building + search) on the machine that ran this. "Proven optimal" is CP-SAT's OPTIMAL status; "feasible, not proven" means the time limit ended the search with a valid plan that may not be the best. "Jobs not fitted" counts jobs the plan left for another day, summed over the days.

## Where the app's limit found no plan

The same days again with a 30 s limit (at most 2 days per size):

| Bays | Day | Status with a 30 s limit | Solve | Jobs not fitted |
|---:|---:|---|---:|---:|
| 40 | 1 | FEASIBLE | 30.48 s | 5 |
| 40 | 2 | FEASIBLE | 30.48 s | 4 |
| 60 | 1 | UNKNOWN | 30.91 s | 211 |
| 60 | 2 | UNKNOWN | 30.93 s | 227 |
