# 5 · Technical design specification

| | |
|---|---|
| **Document** | Missing Piece · Technical design specification |
| **Version** | 1.0 |
| **Status** | Spot, Source, Re-plan and Trust implemented |
| **Authors** | Team ImaginAI |
| **Related** | [Architecture](02-architecture.md) · [Data model](03-data-model.md) · [API contracts](04-api-contracts.md) · [Testing](08-testing-and-validation.md) |

## Contents

1. [Overview](#1-overview)
2. [Goals and non-goals](#2-goals-and-non-goals)
3. [Component summary](#3-component-summary)
4. [Spot · stall detection](#4-spot--stall-detection)
5. [Source · part sourcing and ranking](#5-source--part-sourcing-and-ranking)
6. [Re-plan · bay scheduling](#6-re-plan--bay-scheduling)
7. [Trust · approval, audit and resilience](#7-trust--approval-audit-and-resilience)
8. [Cross-cutting concerns](#8-cross-cutting-concerns)
9. [Acceptance criteria](#9-acceptance-criteria)
10. [Risks and open issues](#10-risks-and-open-issues)

---

## 1. Overview

Missing Piece turns a technician's note about a missing part into an approved, executed recovery plan. Four components share one database and pass two hand-over objects:

```mermaid
flowchart LR
    N[Technician note] --> SP[Spot]
    SP -- Stall --> SO[Source]
    SO -- "Option[] ranked" --> MGR{Manager approves}
    MGR -- chosen Option --> TR[Trust]
    TR -- arrival time --> RP[Re-plan]
    RP -- schedule + pickup time --> TR
    TR --> OUT[Part reserved · bays updated<br/>customer texted · audit written]
```

Design principle: **deterministic code decides, the language model explains, the manager approves.** No component lets the model change a number or trigger an action.

## 2. Goals and non-goals

**Goals**

- Flag a stalled repair within seconds of the technician's note, with the exact missing part for that vehicle.
- Rank every sourcing option by the total cost of delay, with a plain-language reason.
- Rebuild the bay schedule so no bay or technician idles while a part is in transit.
- Make no database change, order, schedule move or customer message before the manager approves.
- Keep working when the language model is slow, unsure or unavailable.

**Non-goals**

- Live integration with a production DMS or supplier APIs (seeded data stands in for both).
- Real SMS delivery (messages are stored and displayed).
- Multi-part notes (one primary part per note).
- Payments, purchase orders or supplier contracts.

## 3. Component summary

| Component | Responsibility | Screen | Main endpoints | Status |
|-----------|----------------|--------|----------------|--------|
| **Spot** | Read notes, fit parts to the VIN, check stock, warn about tomorrow | Stuck | `POST /notes`, `GET /stalls`, `POST /checks/night` | Implemented |
| **Source** | Collect options, score total cost, lock stock, explain the winner | Found | `GET /stalls/{id}/options` | Implemented |
| **Re-plan** | Re-schedule bays and technicians with CP-SAT; handle events | Moving | `GET /bays/{id}/schedule`, `POST /events` | Implemented |
| **Trust** | Approval gate, audit log, event queue, fail-safe, scenario test | Audit log | `POST /plans/{id}/approve`, `GET /audit`, `POST /scenarios/run` | Implemented |

---

## 4. Spot · stall detection

**Status:** implemented · **Code:** `backend/spot/` · **Tests:** `backend/tests/test_spot.py`

### 4.1 Purpose

Convert a technician's note into a Stall: which bay is stuck, which part is missing, and which parts are already available and held.

### 4.2 Processing flow

```mermaid
flowchart TD
    A["POST /notes<br/>{ro_id: 4521, note}"] --> B[Load RO #4521<br/>brake job · Bay 3 · VIN]
    B --> C["read_note(note)<br/>→ 'water pump'"]
    B --> D["parts_for_job('brake job')<br/>→ pads, rotors"]
    C --> E[Categories:<br/>water pump, brake pads, brake rotors]
    D --> E
    E --> F["fit_part(VIN, category) for each<br/>→ TOY-WP-2021, TOY-BP-2021, TOY-BR-2021"]
    F --> G["check_stock(store 1, part_nos)"]
    G --> H[missing: TOY-WP-2021]
    G --> I[held: TOY-BP-2021, TOY-BR-2021]
    H --> J[(stalls: one open row per RO)]
    I --> J
    J --> K[RO status → stalled<br/>Bay 3 shown as blocked]
```

### 4.3 Modules

| Module | Function | Behaviour |
|--------|----------|-----------|
| `parts_map.py` | `parts_for_job(job_type)` | Returns the part categories a job needs from `job_parts` |
| `vin.py` | `decode_vin(vin)` | Reads the `vehicles` cache, otherwise calls NHTSA `DecodeVinValues`; stores Make, Model, ModelYear, DisplacementL |
| | `fit_part(vin, category)` | Matches make, model, year range and engine; retries without engine on a mismatch; returns `None` if the VIN cannot be decoded |
| `stock_check.py` | `check_stock(store_id, part_nos)` | Splits parts into held (`qty − reserved > 0`) and missing |
| `note_reader.py` | `read_note(note)` | LLM with one tool, `lookup_part(name)`; temperature 0; JSON output; 3-second budget; keyword fallback |
| | `keyword_fallback(note)` | Phrase rules, then fuzzy matching for misspellings |
| `night_check.py` | `night_check(date)` | For each booking on the date: job → parts → VIN fit → stock → warning |
| `router.py` | HTTP layer | Notes, stalls, night check, bay board, repair orders, system status and demo reset |

### 4.4 Note interpretation

| Aspect | Specification |
|--------|---------------|
| Model contract | Returns `{"part_category": string \| null, "confidence": 0–1}` |
| Tool | `lookup_part(name)`: case-insensitive search of `parts.category` and `parts.name` |
| Provider order | Gemini (`GEMINI_API_KEY`), then OpenAI (`OPENAI_API_KEY`), otherwise keyword rules |
| Fallback triggers | AI disabled · no key · error · response after `LLM_TIMEOUT_SECONDS` (3 s) · confidence < 0.60 · no part named |
| Timeout enforcement | Calls run on a shared worker pool; the request stops waiting at the deadline |
| Traceability | Each result records `read_by`, `confidence`, `evidence` and `fallback_reason` |

Keyword rules, in order:

1. **Phrase match**, longest first, anchored at a word start (confidence 0.85). Examples: "water pump", "pump leak", "coolant leak" → water pump; "pads", "squeal" → brake pads; "rotor" → brake rotors.
2. **Fuzzy token match** for words of four or more letters, `difflib` cutoff 0.75 (confidence 0.72). Examples: "watr" → water, "rotr" → rotor.
3. **No match** → `read_by = "unrecognized"`; the stall is marked *needs a person to check* and sourcing is disabled.

### 4.5 Stock check and holds

| Part | Store A qty | Reserved | Available | Result |
|------|-----------:|---------:|----------:|--------|
| TOY-WP-2021 water pump | 0 | 0 | 0 | 0 in stock → missing |
| TOY-BP-2021 brake pads | 4 | 0 | 4 | In stock · held |
| TOY-BR-2021 brake rotors | 4 | 0 | 4 | In stock · held |

A *held* part is a soft hold recorded on the stall only; `stock` is not modified. The hold becomes a reservation only through Source's `reserve()` after approval.

A second note on an RO that already has an open stall updates that stall rather than creating another.

### 4.6 Night-before check

- Triggered by `POST /checks/night` (default: tomorrow) and by an APScheduler job daily at 19:00.
- Idempotent: re-running for a date replaces that date's warnings.
- Seed data yields warnings for RO #4528 (alternator), #4529 (rotors) and #4532 (alternator).

### 4.7 Test coverage

| Test | Verifies |
|------|----------|
| `test_parts_for_job` | Brake job requires pads and rotors |
| `test_vin_decode_and_fit_part_year_difference` | 2021 RAV4 → `TOY-WP-2021`; 2015 RAV4 → `TOY-WP-2015` |
| `test_check_stock_partial_availability` | Pump missing; pads and rotors held |
| `test_note_reader_variants` | Exact, misspelt, AI-off and unrecognisable notes |
| `test_api_notes_stalls_and_night_check` | End-to-end API path including night warnings |
| `test_ai_timeout_falls_back_to_keywords` | A slow model is abandoned at the deadline |
| `test_ai_low_confidence_and_error_fall_back` | Low confidence and errors fall back; a confident answer is used |
| `test_repost_updates_the_same_stall_and_tags_sources` | One open stall per RO; note part tagged and listed first |
| `test_unknown_ro_and_empty_note` | 404 and 422 responses |
| `test_unknown_vin_offline_needs_a_person` | Undecodable VIN returns no fit; cached VINs work offline |
| `test_board_dismiss_and_system_toggle` | Bay board state, dismissal, AI switch |

---

## 5. Source · part sourcing and ranking

**Status:** implemented · **Code:** `backend/source/` · **Tests:** `backend/tests/test_source.py` · **Screen:** Found

### 5.1 Purpose

For each missing part on a stall, return every way to obtain it, ranked by total cost, with a one-line reason for the top option.

### 5.2 Processing flow

```mermaid
flowchart LR
    ST[Stall<br/>missing: TOY-WP-2021] --> FO["find_options(part_no, store_id)"]
    FO --> SS[Sister stores<br/>qty − reserved ≥ 1]
    FO --> SU[Suppliers<br/>price, delivery, ETA]
    FO --> AL[Approved alternatives]
    SS --> SC["score(option, ro)"]
    SU --> SC
    AL --> SC
    SC --> RK[Rank: known ETA first,<br/>then by total]
    RK --> EX["explain(options)<br/>model ≤ 25 words, or template"]
    EX --> OUT["GET /stalls/{id}/options"]
```

### 5.3 Option sources

| Source | Eligibility | Arrival time |
|--------|-------------|--------------|
| Sister store | `qty − reserved ≥ 1`, VIN-matched part | `distance_km ÷ 30 km/h + 0.25 h` packing |
| Supplier | Row in `suppliers` for the part | `eta_hours`; if empty, flagged *call to confirm delivery time* |
| Alternative | `alternatives.approved = true` and VIN-compatible | As per its own sister-store or supplier source |

### 5.4 Cost model

```
total     = price + delivery + (hours until arrival × IDLE_BAY_COST_PER_HOUR) + wait cost
wait cost = LOANER_CAR_COST if the car would be ready after promised_at, else 0
```

Configuration (`config.py`, in rupees): `IDLE_BAY_COST_PER_HOUR = 3125` (env `IDLE_BAY_COST_PER_HOUR_INR`), `LOANER_CAR_COST = 1250` (env `LOANER_CAR_COST_INR`).

Ranking: options with a known arrival time first, ordered by `total`; options without one follow, ordered by `total`.

Reference case, RO #4521:

| Option | Part + delivery | ETA | Idle bay | Wait | Total |
|--------|----------------:|----:|---------:|-----:|------:|
| Store B (sister) | ₹5,250 | 1 h | ₹3,125 | ₹0 | **₹8,375** |
| Supplier A | ₹4,500 | 4 h | ₹12,500 | ₹1,250 | **₹18,250** |
| Supplier B | ₹5,000 | unknown | — | — | ranked last · call to confirm |

The sister-store transfer price is configuration data, not a constant in `score()`.

### 5.5 Reservation and concurrency control

`reserve(part_no, store_id, ro_id, order_key)` executes in a single transaction:

```sql
SELECT qty, reserved FROM stock
 WHERE store_id = :store AND part_no = :part
 FOR UPDATE;                                   -- row lock
-- if qty - reserved >= 1:
UPDATE stock SET reserved = reserved + 1
 WHERE store_id = :store AND part_no = :part;
INSERT INTO reservations (ro_id, part_no, source, order_key, status)
VALUES (:ro, :part, :source, :key, 'reserved')
ON CONFLICT (order_key) DO NOTHING;           -- idempotent retry
-- otherwise: raise OutOfStock; the caller tries the next option
```

`order_key = "{ro_id}:{part_no}:{source}"`, enforced `UNIQUE`.

```mermaid
sequenceDiagram
    participant A as Approve (request 1)
    participant B as Approve (request 2)
    participant DB as PostgreSQL
    A->>DB: BEGIN, SELECT … FOR UPDATE
    B->>DB: BEGIN, SELECT … FOR UPDATE (blocked)
    A->>DB: reserved + 1, INSERT order_key, COMMIT
    DB-->>B: lock released, qty − reserved = 0
    B->>DB: ROLLBACK → OutOfStock → next option
```

Concurrency tests must run on PostgreSQL; SQLite does not honour `FOR UPDATE`.

### 5.6 Explanation

`explain(options)` sends only computed values to the model and requests one sentence of at most 25 words explaining why option 1 ranks first. The response is display text only. Fallback template: `"Arrives {x} hours sooner and saves ${y}"`.

### 5.7 Interface

- `GET /stalls/{id}/options` → ranked `Option[]` (see [API contracts](04-api-contracts.md)).
- Found screen: one card per option (rank, source, arrival, part and delivery, total, flags), the reason line, and **Approve** calling `POST /plans/{id}/approve`.

---

## 6. Re-plan · bay scheduling

**Status:** implemented · **Code:** `backend/replan/` · **Tests:** `backend/tests/test_replan.py` · **Screen:** Moving

Implementation notes: the day is anchored on the demo clock (not fixed to 8 AM–6 PM); each repair order is split into one job per skill: the booked job (Sarah's brakes, 120 min) carries on as soon as its own parts are on the shelf, and each repair found during it (the water pump, 105 min from `ADDED_LABOR_MINUTES` in `config.py`) is its own job that starts after its part arrives and after the booked job ends (same car). Jobs under way are pinned in their bay with their technician. When a booked job itself waits for a part, a small tie-breaker keeps its bay's crew working on other waiting jobs. A car that can't be finished today is not texted until the manager chooses overtime (`OVERTIME_MINUTES`, 120) or tomorrow. Every re-plan is saved in the `schedules` table (newest = live plan) and on the approved plan's `plans.schedule`.

**Shop clock** (`backend/clock.py`): a demo reset starts the shop day at 10:15 AM (or `DEMO_CLOCK`), whatever the real time, and the clock ticks on from there, so shifts stay 8 AM–5 PM and no pickup is shown after closing; the offset is kept in the `app_state` table. Every "now" and "today" in the backend reads this clock, and the header shows "demo time" when it is shifted.

### 6.1 Purpose

Rebuild the day's schedule so bays and technicians stay productive while a part is in transit, and compute the new customer pickup time.

### 6.2 Reference outcome (Bay 3)

```mermaid
gantt
    title Bay 3 after approving the sister-store option
    dateFormat HH:mm
    axisFormat %H:%M
    section Bay 3
    Brake job (stalled)          :crit, done, 10:00, 10:30
    Oil change (moved in)        :active, 10:30, 11:30
    Brakes + water pump          :11:30, 15:15
    section Parts
    Water pump arrives           :milestone, 11:25, 0m
    section Customer
    Ready for pickup             :milestone, 15:30, 0m
```

Pickup time = end of the RO's last job + 15 minutes.

### 6.3 Optimisation model (OR-Tools CP-SAT)

| Element | Definition |
|---------|-----------|
| Time grid | 15-minute slots, 08:00–18:00 (40 slots) |
| Decision variables | Per job: `start`, `end`; per feasible (job, bay) and (job, technician): optional interval with presence literal |
| Assignment | `AddExactlyOne` over bay literals and over technician literals |
| Skills | No literal is created for a technician lacking the job type |
| Capacity | `AddNoOverlap` per bay and per technician |
| Shifts | Technician intervals within `shift_start`–`shift_end` |
| Part arrival | Stalled job `start ≥` arrival slot |
| Work in progress | Started jobs are fixed |
| Objective | Minimise `1000 × Σ late slots` + `Σ start` |
| Solver limit | 5 seconds |

```mermaid
flowchart LR
    IN[Open jobs<br/>+ current time<br/>+ part ETA] --> M[CP-SAT model]
    M --> C1[One bay + one technician]
    M --> C2[Skills only]
    M --> C3[No overlap]
    M --> C4[Within shift]
    M --> C5[After part arrival]
    C1 & C2 & C3 & C4 & C5 --> S[Solve ≤ 5 s]
    S --> OUT[plans.schedule + pickup times]
```

### 6.4 Triggers

| Trigger | Behaviour |
|---------|-----------|
| Approval | `replan(store_id, reason)` with the chosen option's arrival time |
| `no_show` event | Remove the booking, re-plan so waiting work fills the bay |
| `walk_in` event | Create an RO with job and duration, re-plan |
| `part_late` event | Update arrival time, re-plan |

### 6.5 Interface

- `POST /events` and `GET /bays/{id}/schedule` (see [API contracts](04-api-contracts.md)).
- Plans persist in `plans.schedule`.
- Moving screen: per-bay timeline coloured by job type, new pickup time, and the customer message.

---

## 7. Trust · approval, audit and resilience

**Status:** planned (runtime AI switch implemented) · **Code:** `backend/trust/`

### 7.1 Approval gate

`POST /plans/{id}/approve` executes only while the plan is `proposed`:

```mermaid
stateDiagram-v2
    [*] --> proposed: options ranked
    proposed --> reserving: manager approves
    reserving --> replanning: reserve() ok
    reserving --> failed: no option in stock
    replanning --> texting: replan() ok
    texting --> approved: message stored
    replanning --> failed: error → rollback
    texting --> failed: error → rollback
    approved --> [*]
    failed --> [*]: audit records the failure
```

1. `reserve()` the chosen option
2. `replan()` with its arrival time
3. Draft and store the customer message
4. Set the plan to `approved` and the stall to `sourced`

Any failure rolls back all database changes in the request and writes an audit entry.

### 7.2 Audit log

Every component writes through `audit(actor, action, input, reason)`. Each plan records what the agent observed, what it proposed, why, and who approved it. Exposed through `GET /audit` and an audit page.

| Time | Actor | Action | Reason |
|------|-------|--------|--------|
| 10:18:02 | agent | stall_flagged | Water pump: 0 in stock at Store A (read by AI, 93%) |
| 10:18:03 | agent | options_ranked | Sister store ₹8,375 ahead of Supplier A ₹18,250 |
| 10:19:40 | manager-1 | plan_approved | Approved option 1 |
| 10:19:40 | agent | part_reserved | order_key 4521:TOY-WP-2021:Store B |
| 10:19:41 | agent | replanned | Oil change → Bay 3 10:30; RO #4521 ready 15:30 |
| 10:19:41 | agent | text_sent | Customer notified of new pickup time |

### 7.3 Customer message

Drafted by the model from the old and new pickup times. Template fallback: `"Hi {name}, your car will be ready at {new} instead of {old}. Sorry for the delay."` Delivery is simulated through the `messages` table.

### 7.4 Event processing

```mermaid
flowchart LR
    E1[Note posted] -->|XADD| S1[(events:db:store:1)]
    E2[Stock change] -->|XADD| S1
    E3[RO change] -->|XADD| S2[(events:db:store:2)]
    S1 -->|XREADGROUP| W1[Worker · store 1] --> H[Spot / Re-plan]
    S2 -->|XREADGROUP| W2[Worker · store 2] --> H
```

One Redis stream per store preserves per-store ordering while stores process in parallel. Workers are stateless and scale horizontally.

### 7.5 Stocking recommendations

Aggregate the last 30 days of stalls by part number; recommend additional stock for the top five (e.g. "Keep 2 more water pumps at Store A").

---

## 8. Cross-cutting concerns

| Concern | Approach |
|---------|----------|
| **Model failure** | All model calls pass through `call_llm()` with a 3-second timeout; any failure returns nothing and the caller uses its deterministic fallback. `LLM_ENABLED` disables the model at start-up; `POST /system/llm` toggles it at runtime. |
| **Determinism** | Temperature 0; ranking and scheduling are pure functions of their inputs. |
| **Idempotency** | Unique order keys; one open stall per RO; night check replaces its own output. |
| **Consistency** | Reservation, re-plan and message run in one transaction behind the approval gate. |
| **Offline operation** | Demo VINs are cached; keyword rules are local. |
| **Observability** | Audit log for business events; every note result records how it was interpreted. |
| **Configuration** | Environment variables documented in [Setup and runbook](07-setup-and-runbook.md). |

## 9. Acceptance criteria

| # | Criterion | Component | Status |
|---|-----------|-----------|--------|
| 1 | Ravi's note on RO #4521 produces a stall within seconds | Spot | ✅ Met |
| 2 | The stall lists the water pump as missing and pads and rotors as held | Spot | ✅ Met |
| 3 | Tomorrow's bookings produce early warnings for missing parts | Spot | ✅ Met |
| 4 | The Stuck screen reflects the live API | Spot | ✅ Met |
| 5 | RO #4521 ranks the sister store first at ₹8,375 and Supplier A second at ₹18,250 | Source | Pending |
| 6 | Two simultaneous approvals for the last unit produce one reservation | Source | Pending |
| 7 | A supplier without a delivery time shows *call to confirm* | Source | Pending |
| 8 | Approving the sister store keeps RO #4521's brakes going in Bay 3 and runs the pump 12:15–2:00, ready 2:15 PM | Re-plan | ✅ Met |
| 9 | No-shows and walk-ins each produce a valid plan | Re-plan | Pending |
| 10 | No plan assigns a technician outside their skills | Re-plan | Pending |
| 11 | No database change occurs before approval; every change after it is audited | Trust | Pending |
| 12 | With the model disabled, the system still ranks and re-plans | Trust | Pending |
| 13 | The 50-scenario run produces a comparison table | Trust | Pending |

## 10. Risks and open issues

| Risk / issue | Impact | Mitigation |
|--------------|--------|------------|
| Notes naming more than one part | Second part not flagged | Technician posts a second note; multi-part extraction is a future enhancement |
| Soft holds are not exclusive across stalls | Two stalls may both show the last unit as held | `reserve()` resolves contention at approval |
| Model latency or outage | Slower or degraded note reading | 3-second budget and keyword fallback |
| CP-SAT exceeds the time limit on large days | Sub-optimal schedule | Return the best feasible solution found within 5 s |
| No migration framework | Schema changes need care | Additive column helper; adopt Alembic beyond prototype |
| Simulated DMS and supplier data | Results depend on seed realism | 50-scenario test with a fixed seed and varied inputs |
