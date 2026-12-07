# 200-scenario test

Generated 2026-12-07 17:16 by `python -m scripts.scenarios` (50 stalls for each of seeds 7, 8, 9, 10; see the docstring there for the rules of each method).

| Measure (200 stalls, seeds 7, 8, 9, 10) | Usual way | Fastest source, no re-plan | Cheapest source + re-plan | Fastest source + re-plan | Missing Piece |
|---|---:|---:|---:|---:|---:|
| Idle bay hours, total | 941.8 h | 400.0 h | 267.0 h | 52.0 h | 59.5 h |
| Promises kept (3170 jobs) | 65.0% | 64.5% | 93.6% | 93.4% | 93.7% |
| Late minutes per stall (all jobs that day) | 1337 min | 672 min | 337 min | 183 min | 189 min |
| Average cost per fix | ₹20,774 | ₹13,068 | ₹9,741 | ₹7,630 | ₹7,721 |
| Time to a ready plan | phone calls (not timed) | phone calls (not timed) | 1.20 s avg · 2.82 s max | 1.04 s avg · 2.94 s max | 3.45 s avg · 15.65 s max |
| Plans proven optimal (fixed solver work) | no plan | no plan | 91 of 200 | 113 of 200 | 110 of 200 |
| Jobs the plan could not fit today | 0 | 0 | 0 | 0 | 0 |
| Ordered with no confirmed delivery time | 35 of 200 | 3 of 200 | 40 of 200 | 3 of 200 | 3 of 200 |
| Notes read correctly (20 real-style notes) |  |  |  |  | AI not run (no key; 20/20 on 2026-12-05) · keyword rules 16/20 |

## Missing Piece against each baseline

| Missing Piece against | Idle bay hours | Promises kept | Late min per stall | Cost per fix |
|---|---:|---:|---:|---:|
| Usual way | -94% | +28.6 pts | -1147 min | -63% |
| Fastest source, no re-plan | -85% | +29.2 pts | -483 min | -41% |
| Cheapest source + re-plan | -78% | +0.1 pts | -148 min | -21% |
| Fastest source + re-plan | +14% | +0.2 pts | +6 min | +1% |

## By seed

| Seed (idle bay hours / promises kept) | Usual way | Fastest source, no re-plan | Cheapest source + re-plan | Fastest source + re-plan | Missing Piece |
|---|---:|---:|---:|---:|---:|
| 7 (50 stalls) | 240.8 h / 66% | 113.5 h / 63% | 52.8 h / 94% | 17.0 h / 93% | 18.0 h / 94% |
| 8 (50 stalls) | 227.2 h / 66% | 102.8 h / 66% | 69.8 h / 94% | 15.0 h / 93% | 18.5 h / 94% |
| 9 (50 stalls) | 248.8 h / 64% | 98.5 h / 66% | 75.5 h / 94% | 14.2 h / 94% | 14.2 h / 94% |
| 10 (50 stalls) | 225.0 h / 64% | 85.2 h / 63% | 69.0 h / 93% | 5.8 h / 93% | 8.8 h / 94% |

## Reading

Against the usual way the gap is large: idle bay hours 941.8 h → 59.5 h (-94%), promises kept 65% → 94%, cost per fix ₹20,774 → ₹7,721. Most of that gap comes from two simple ideas a shop could adopt without the agent: order the quick part, and re-plan the day around the stuck car.

Re-planning the day is the big lever: just ordering the fastest part and leaving the car frozen (Fastest source, no re-plan) still leaves 400.0 h idle and keeps 64% of promises, while the same fastest part with a CP-SAT re-plan gets to 52.0 h and 93%.

Against the strongest baselines the gain is small. Idle hours: best baseline is Fastest source + re-plan at 52.0 h vs Missing Piece 59.5 h (+14%). Promises kept: Cheapest source + re-plan 93.6% vs 93.7%. Late minutes per stall: Fastest source + re-plan 183 vs 189. Cost per fix: Fastest source + re-plan ₹7,630 vs ₹7,721 (+1%); Missing Piece is cheaper in 1 of 200 stalls and dearer in 6.

Why: Missing Piece picks the same source as the fastest-source rule in 193 of 200 stalls (and the same as the cheapest-source rule in 39). Once idle bay time is priced in, the quickest part is almost always also the cheapest fix, and where both pick the same source the plan is identical. Its whole edge over Fastest source + re-plan comes from the other 7 stalls, where comparing the real days led it to a different source: -₹18,188 saved across them, +8 promises kept and +1290 late minutes in total. So choosing the source by its day is worth some money and a few promises here, but the re-plan is what moves idle hours. The choice also uses only the quoted delivery time, so a source with no quoted time is never preferred even when it would have been quick.

Limits: these are made-up stalls from one generator (one stall per day, 4 bays, parts always arrive at their true time, no second stall, no customer changes), and the costs use the app's own ₹3,125 per idle bay hour and ₹1,250 loaner, so a store with different numbers would see different gaps.
