# 8 · Testing and validation

## Automated tests

| Suite | Where | Runs on |
|-------|-------|---------|
| Spot | `backend/tests/test_spot.py` (11 tests) | SQLite, AI off |
| Source | `backend/tests/test_source.py` (19 tests) | SQLite; the 4 lock tests need PostgreSQL via `TEST_POSTGRES_URL` and are skipped without it |
| Re-plan | `backend/tests/test_replan.py` (31 tests, 20 of them random days) | SQLite |
| Trust | `backend/tests/test_trust.py` (10 tests: approval gate, rollback, AI down, customer text, Redis Streams via fakeredis, stocking tips, audit, scenarios) | SQLite |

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

## The 50-scenario test

**Question:** how much better is Missing Piece than the usual way?

```mermaid
flowchart LR
    G["scripts/scenarios.py<br/>seed = 42"] --> S[50 stall situations<br/>parts · stock · supplier times · bookings]
    S --> U[The usual way<br/>first supplier with the part,<br/>car waits in the bay]
    S --> M[With Missing Piece<br/>options · scoring · re-plan]
    U --> R[Results table]
    M --> R
```

| Metric | How it's measured |
|--------|-------------------|
| Idle bay hours | Sum of hours a bay holds a car that can't be worked on |
| Promises kept | % of ROs ready by `promised_at` |
| Average cost per fix | Mean of part + delivery + idle + wait |
| Seconds to a ready plan | Wall time from note to ranked, re-planned plan |
| Notes read correctly | Out of 20 labelled notes (exact, misspelt, slang, multi-part, no part) |

Output format:

| Metric | Usual way | Missing Piece | Change |
|--------|----------:|--------------:|-------:|
| Idle bay hours | … | … | … |
| Promises kept | … | … | … |
| Avg cost per fix | … | … | … |
| Seconds to a plan | … | … | … |
| Notes read correctly | n/a | …/20 | |

Fixed seed → every run gives the same numbers.

## Manual checks before the demo

- [ ] Reset demo data; Bay 3 shows **working**
- [ ] Post Ravi's note; Bay 3 turns **blocked** within 3 s; the idle cost starts ticking
- [ ] Parts table: pump **0 in stock**; pads and rotors **In stock · held (4)**
- [ ] Switch the AI off; post the misspelt note; it still reads "water pump"
- [ ] Post "No part named"; amber card, Find the fix disabled
- [ ] Run the night check; three warnings for tomorrow
- [ ] Find the fix → Found shows the hand-over
