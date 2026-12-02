# 8 · Testing and validation

## Automated tests

| Suite | Where | Runs on |
|-------|-------|---------|
| Spot | `backend/tests/test_spot.py` (11 tests) | SQLite, AI off |
| Source | `backend/tests/test_source.py` (to build) | PostgreSQL for the lock test |
| Re-plan | `backend/tests/test_replan.py` (to build) | SQLite |
| Trust | `backend/tests/test_trust.py` (to build) | PostgreSQL |

Run: `cd backend; $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD="1"; python -m pytest -q`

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
| Two approvals at once | One reservation | Source | to build |
| Supplier with no ETA | "Call to confirm", ranked last | Source | to build |
| Sister store sold out | Next option wins | Source | to build |
| Tech without the skill | Never assigned | Re-plan | to build (20 random cases) |
| No-show / walk-in / late part | Sensible new plan | Re-plan | to build |
| Failure after Approve | Full rollback, logged | Trust | to build |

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
