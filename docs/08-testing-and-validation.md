# 8 · Testing and validation

## Automated tests

| Suite | Where | Tests | What it covers |
|-------|-------|------:|----------------|
| Spot | `test_spot.py` | 11 | Note reading, VIN fitment, stock check, night-before check |
| Source | `test_source.py` | 33 | Options, scoring, stock locks and order keys (5 need PostgreSQL via `TEST_POSTGRES_URL`) |
| Why not, and the day-first choice | `test_why_not.py` | 13 | A re-plan per source; #1 is the source whose day keeps the most promises, even when the cost formula disagrees; truthful reasons when #1 costs more |
| Re-plan | `test_replan.py` | 42 | CP-SAT scheduling, pinned jobs, no-shows, walk-ins, late parts, overtime; 20 random days |
| Plan checker | `test_validate.py` | 39 | Real plans pass with 0 violations; a hand-made bad plan is caught for every rule |
| Trust | `test_trust.py` | 22 | Approval gate, rollback, AI down, customer texts, Redis Streams (fakeredis), audit |
| AI guard | `test_ai_guard.py` | 55 | Redaction of phones, emails and VINs in every outbound prompt; all 23 misleading notes refused; honest notes not refused; AI answers checked |
| Roles | `test_roles.py` | 89 | Technician, manager and customer flows end to end through the API |
| Hand-over | `test_handover.py` | 6 | Handing jobs over, inactive technicians |
| Presenter | `test_presenter.py` | 19 | The 30-step walkthrough's backend: clock, preflight, told times, payments after a reset |
| Shared demo safety | `test_demo_safety.py` | 13 | Presenter lock, `DEMO_ADMIN_TOKEN`, `/health`; a reset while screens are open: they wait and get the fresh day, saved customer links win, two screens making the same first link get one link |
| Evidence scripts | `test_scenarios.py` | 5 | The scenario and scale scripts on tiny counts: output shape, and every method's plan is sane |
| Live updates | `test_live.py` | 7 | A saved change bumps the version and a read or rollback doesn't; a burst of changes is one signal; streams send keep-alives, end by themselves and stop when the screen has gone; `GET /stream` is an event stream |
| Bay holds and roll-outs | `test_spots.py` | 13 | A waiting car keeps a free bay; with no bay free the car least likely to be worked on today goes out; "I'll get it myself" holds a bay a day; moves are told to the technician and manager with the reason; "Not today" lets the customer choose when it is safe; no-source parts are raised daily with every store; an arrived part goes to whoever is free with the car's story; Job done on a car left for its part moves it to the waiting area and never texts "ready" |
| After the part is found | `test_rebook.py` | 15 | A part for a car at home offers her free times instead of planning an empty bay; her pick books the car; a time taken meanwhile is refused; slots never overlap another booking; no pick brings a call task then a daily reminder; the manager is asked to return or shelve before the return window closes; a shelved part is set aside again; a car in the shop carries on as before; a late supplier gets its lateness added and its damaged parts costed; a short record isn't held against it; deliveries are recorded against the time first promised; rush is offered only when it pays for itself |
| **Total** | | **382** | **377 pass and 5 skip without PostgreSQL**; all run in CI, the 5 against a real PostgreSQL |

All tests use their own SQLite file and switch the AI off, so they need no network or keys. GitHub Actions runs them on every push, plus a production build of the web app.

The end-to-end browser test, `e2e/presenter_walkthrough.py`, plays the 30-step walkthrough in a real browser. It needs a running backend with the AI on and a public `APP_URL`, so it runs by hand, not in CI.

Run: `cd backend; $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD="1"; python -m pytest -q`

To include the PostgreSQL row-lock tests, point `TEST_POSTGRES_URL` at an empty scratch database (the tests drop and recreate its tables):

```bash
createdb missing_piece_test
TEST_POSTGRES_URL=postgresql://<user>@localhost:5432/missing_piece_test python -m pytest -q
```

## Edge-case matrix

| Case | Expected | Stage | Covered by |
|------|----------|-------|-----------|
| Ravi's exact note | Water pump missing; pads and rotors held | Spot | `test_api_notes_stalls_and_night_check` |
| Misspelt note "watr pump leakng" | Still water pump | Spot | `test_note_reader_variants` |
| AI switched off | Keyword rules answer | Spot, Trust | `test_note_reader_variants`, sidebar switch |
| AI slow (> 3 s) | Keyword rules answer within the budget | Spot | `test_ai_timeout_falls_back_to_keywords` |
| AI unsure (< 60%) or erroring | Keyword rules answer | Spot | `test_ai_low_confidence_and_error_fall_back` |
| Note names no part | "Needs a person to check"; sourcing disabled | Spot | `test_note_reader_variants`, API test |
| Partial stock | Only the missing part is flagged | Spot | `test_check_stock_partial_availability` |
| Wrong VIN / no internet | No fit → a person checks; demo VINs still fit offline | Spot | `test_unknown_vin_offline_needs_a_person` |
| Different model year | Different part number | Spot | `test_vin_decode_and_fit_part_year_difference` |
| Same RO posted twice | One stall, updated | Spot | `test_repost_updates_the_same_stall_and_tags_sources` |
| Two approvals at once | One reservation; the other falls back to the next option | Source | `test_pg_many_bays_race_for_the_last_part`, `test_pg_two_approvals_at_once_for_the_last_part`, `test_pg_two_approvals_of_the_same_plan` |
| Supplier with no ETA | "Call to confirm", ranked last | Source | `test_missing_eta_is_flagged_never_guessed_and_ranked_last`, `test_switching_off_a_suppliers_eta_moves_it_below_known_options` |
| Sister store sold out | Next option wins | Source | `test_sister_store_sold_out_supplier_a_wins`, `test_approve_falls_back_when_the_sister_store_runs_out` |
| Double tap on Approve | One order | Source | `test_approve_reserves_once_and_freezes_the_plan`, `test_pg_double_tap_same_order_key` |
| AI changes a number | Template used instead | Source | `test_ai_explanation_is_used_only_if_it_keeps_the_numbers` |
| Tech without the skill | Never assigned | Re-plan | `test_random_days_never_break_skills_bays_or_shifts` (20 random days) |
| No-show / walk-in / late part | Sensible new plan | Re-plan | `test_no_show_frees_the_slot_and_waiting_work_moves_up`, `test_walk_in_is_slotted_into_free_time_with_a_skilled_technician`, `test_late_part_moves_the_restart_and_the_pickup`, `test_a_part_too_late_for_today_is_reported_not_squeezed_in` |
| Failure after Approve | Full rollback, logged | Trust | `test_a_failure_mid_approval_rolls_everything_back_and_is_logged` |

## The 200-stall scenario test

**Question:** how much better is Missing Piece than the usual way, and than the strongest simple rule?

```mermaid
flowchart LR
    G["scripts/scenarios.py<br/>seeds 7, 8, 9, 10"] --> S[200 stalls<br/>parts · stock · supplier times · bookings]
    S --> U[Usual way<br/>first supplier, car frozen]
    S --> F[Fastest source, no re-plan]
    S --> C[Cheapest source + re-plan]
    S --> FR[Fastest source + re-plan]
    S --> M[Missing Piece<br/>a re-plan per source, day first, then cost]
    U & F & C & FR & M --> K[Plan check on every method] --> R[Results table]
```

| Metric | How it's measured |
|--------|-------------------|
| Idle bay hours | Time the stuck car's bay holds no work between the stall and the restart |
| Promises kept | % of the day's jobs finished by their promised time |
| Late minutes per stall | Minutes past the promise, over every job that day |
| Cost per fix | Part + delivery + idle bay hours × ₹3,125 + a ₹1,250 loaner if late |
| Time to a ready plan | Wall-clock seconds for choosing and re-planning |
| Notes read correctly | 20 labelled notes, AI and keyword rules |

Results (7 Dec 2026):

| 200 stalls | Usual way | Fastest, no re-plan | Cheapest + re-plan | Fastest + re-plan | Missing Piece |
|---|---:|---:|---:|---:|---:|
| Idle bay hours | 941.8 h | 400.0 h | 267.0 h | 52.0 h | 59.5 h |
| Promises kept | 65.0% | 64.5% | 93.6% | 93.4% | 93.7% |
| Late minutes per stall | 1,337 | 672 | 337 | 183 | 189 |
| Cost per fix | ₹20,774 | ₹13,068 | ₹9,741 | ₹7,630 | ₹7,721 |

Re-planning the day is the big lever. Against the strongest rule, Missing Piece keeps slightly more promises for slightly more idle time and cost. Full tables, per seed, and the reading: [`backend/scripts/scenario_results.md`](../backend/scripts/scenario_results.md). Fixed seeds and fixed solver work → every run gives the same numbers (timings vary by machine).

## Scale, notes and misleading notes

| Script | What it measures | Results |
|---|---|---|
| `python -m scripts.scale` | Solve time and status on 4 to 60 bays with the app's 5 s limit | [`scale_results.md`](../backend/scripts/scale_results.md): a plan up to 20 bays, none at 40+ |
| `python -m scripts.note_eval` | 23 misleading notes and 33 fresh notes through the guard, the keyword rules and (with a key) the AI | [`note_eval_results.md`](../backend/scripts/note_eval_results.md): 23/23 refused, 0 of 86 honest notes refused, rules 25/33 |

## Manual checks before the demo

- [ ] Reset demo data; Bay 3 shows **working**
- [ ] Post Ravi's note; Bay 3 turns **blocked** within 3 s; the idle cost starts ticking
- [ ] Parts table: pump **0 in stock**; pads and rotors **In stock · held (4)**
- [ ] Switch the AI off; post the misspelt note; it still reads "water pump"
- [ ] Post "No part named"; amber card, Find the fix disabled
- [ ] Run the night check; three warnings for tomorrow
- [ ] Find the fix → Found shows the hand-over
