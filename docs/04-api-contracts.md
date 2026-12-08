# 4 · API contracts

Agreed before building started. As long as both people stick to these shapes, each stage can be built and tested on its own.

Base URL in development: `http://localhost:8000` (Vite proxies these paths from `http://localhost:5173`). Interactive docs: `http://localhost:8000/docs`.

## Endpoints

| Method | Path | Owner | State | What it does |
|--------|------|-------|-------|--------------|
| `POST` | `/notes` | Spot | Built | Takes a tech note and RO number, returns a **Stall** |
| `GET` | `/stalls` | Spot | Built | Open stalls and night-before warnings |
| `GET` | `/stalls/{id}` | Spot | Built | One stall |
| `POST` | `/stalls/{id}/dismiss` | Spot | Built | Close a stall raised by mistake |
| `POST` | `/checks/night` | Spot | Built | Night-before check for a date (default: tomorrow) |
| `GET` | `/board?store_id=1` | Spot | Built | Today's bay board for a store |
| `GET` | `/repair-orders?store_id=&on=` | Spot | Built | Open ROs for a date (default: today) |
| `GET` | `/system/status` | Shared | Built | AI on/off, provider, database, demo mode |
| `POST` | `/system/llm` | Shared | Built | Switch the AI layer on or off at runtime |
| `POST` | `/demo/reset` | Shared | Built | Reseed the demo data (only when `DEMO_MODE=true`) |
| `GET` | `/health` | Shared | Built | Liveness |
| `GET` | `/stream` | Shared | Built | Server-Sent Events (`text/event-stream`): `data: <version>` when the stream opens and after each saved change (a burst within 0.3 s is one line), `: keep-alive` every 15 s, and the stream ends after 30 s (`retry: 1000`, so the browser reconnects in 1 s). No data or ids, no sign-in |
| `GET` | `/stalls/{id}/options` | Source | Built | Ranked **Option** list per missing part; saves it as a `proposed` plan (nothing reserved) |
| `GET` | `/sourcing?store_id=1` | Source | Built | Approved stalls whose part is on its way: the stall, what was chosen, and when it arrives |
| `POST` | `/plans/{id}/approve` | Trust | Partly built | Source part built: locks the plan, reserves each chosen part, marks it approved. The full approval gate: reserve → re-plan → approved, all in one transaction and each step logged; any failure rolls everything back (`500`, logged as `approval_rolled_back`). Nothing is texted inside it: a sent text can't be undone. After the commit the customer text is drafted and returned as `draft_text` (`drafted_by`: AI or template); the manager reads it and sends it with `POST /messages`, logged as the service manager. Until then the plan's `alerts` show the customer hasn't been told. Response adds `replanned`, `pickup_at`, `changes`, `knock_on`, `draft_text`, `drafted_by`, `decision_needed`, `held_reason`. Moves the RO's open stall to `sourced`, so it leaves `GET /stalls` and the bay shows `waiting` on `/board` |
| `GET` | `/bays/{id}/schedule` | Re-plan | Built | A bay's timeline for the day (from the live plan) |
| `GET` | `/schedule?store_id=1` | Re-plan | Built | The store's live plan: every job's bay, technician and times, what changed, pickup times, jobs waiting or not fitting today, and `spots`: where each car stands now (`{ro_id: {where: bay|waiting_area, bay_id, bay, state: working|held|no_bay|not_today|loaner|hold_over, why, rank}}`). Before any re-plan it shows the day as booked |
| `GET` | `/tech/car-moves` | Re-plan | Built | Cars this technician has to move: `[{id, ro_id, customer, from_bay, to_bay, reason, at}]` (`from_bay`/`to_bay` null = the waiting area); a newer move of the same car replaces an older one |
| `POST` | `/tech/car-moves/done` | Re-plan | Built | `{ids?}`: the car is moved (that move and older ones for the same car) |
| `GET` | `/manager/awaited-parts` | Source | Built | `{parts: [{ro_id, customer, part, source, arrives_at, state: coming|deciding|no_source|here, note, where, bay, days?}], asked: [{store, manager, ro_id, vehicle, parts}], moves: [...]}` |
| `POST` | `/me/wait-choice` | Customer | Built | `{answer: home|leave}` after "Not today" on a part the car is safe without; 409 if the car isn't safe to drive without it |
| `POST` | `/me/rebook` | Customer | Built | `{start}`: one of `GET /me/car` → `rebook.slots[].start`. Books the car (start, bay, technician, promised time) and re-plans if it's today; 409 if the time was just taken or nothing waits for a booking. `GET /me/car` → `rebook: {status: waiting|booked|shelved|returned, parts, slots: [{start, end, label, bay, tech}], booked}` |
| `POST` | `/manager/part-here` | Source | Built | `{ro_id}`: a part nobody had came another way. Car in the shop: the job goes on. Car at home: set aside, and the customer is texted times to pick (`source/rebook.py`); 409 if nothing is being got another way |
| `POST` | `/manager/unclaimed/{ro_id}` | Source | Built | `{action: return|shelf}` for a part waiting for a customer who hasn't booked: back to the supplier (she's told), or into this store's stock |
| `GET` | `/manager/suppliers` | Source | Built | `{suppliers: [{source, deliveries, late, on_time_pct, avg_late_hours, problems, problem_rate, buffer_hours, trusted, note}]}`, least trusted first |
| `POST` | `/events` | Re-plan | Built | `no_show`, `walk_in` or `part_late`: applies it, re-plans the store and returns `{event, message, schedule}`. `409` for a no-show on a job already started; `404`/`422` for an unknown plan or bad walk-in |
| `GET` | `/audit?ro_id=&limit=` | Trust | Built | The decision log, newest first: actor, action, what it saw (`input`), reason |
| `POST` | `/scenarios/run?n=50&seed=7` | Trust | Built | Runs the scenario test and returns the results table (`table_markdown`); the 50/7 run is saved |
| `GET` | `/scenarios/latest` | Trust | Built | The last saved 50-scenario run |
| `GET` | `/insights/stocking?store_id=1&top=5` | Trust | Built | Stocking tips for the parts behind the most stalls in the last 30 days, most money lost first: on shelf vs suggested, 30-day strip, stocking cost vs idle bay cost, the formula, any order and its arrival |
| `POST` | `/insights/restock` | Trust | Built | Order a tip's extra units: a sister-store transfer if one has spare units, else the cheapest supplier |
| `GET` | `/queue/status` | Trust | Built | Redis event queue: connected, and each store stream's length and backlog |
| `POST` | `/messages` | Trust | Built | Send (simulated) a text to an RO's customer; saved in `messages` and logged |
| `GET` | `/messages?ro_id=` · `/messages/draft?ro_id=` | Trust | Built | Texts sent; a drafted text with the car's current pickup time (AI or template) |

## Hand-over objects

### Stall (Spot → Source, Trust)

The minimum agreed contract:

```json
{
  "Stall": {
    "ro_id": 4521,
    "bay": "Bay 3",
    "vin": "2T3F1RFV5MW204521",
    "missing": ["TOY-WP-2021"],
    "held": ["TOY-BP-2021", "TOY-BR-2021"],
    "flagged_at": "10:18 AM"
  }
}
```

The full response from `POST /notes` and `GET /stalls` adds the fields Screen 1 needs:

```json
{
  "id": 1,
  "ro_id": 4521,
  "bay": "Bay 3",
  "vin": "2T3F1RFV5MW204521",
  "vehicle_label": "2021 Toyota RAV4 2.5L",
  "tech_name": "Ravi",
  "note": "Water pump leaking, needs replacing.",
  "missing": ["TOY-WP-2021"],
  "held": ["TOY-BP-2021", "TOY-BR-2021"],
  "parts_detail": [
    {"part_no": "TOY-WP-2021", "category": "water pump", "name": "Water Pump (2019-2023 RAV4 2.5L)",
     "status": "0 in stock", "available_qty": 0, "source": "Tech note"},
    {"part_no": "TOY-BP-2021", "category": "brake pads", "name": "Front Brake Pads (RAV4)",
     "status": "In stock · held", "available_qty": 4, "source": "Brake Job"},
    {"part_no": "TOY-BR-2021", "category": "brake rotors", "name": "Front Brake Rotors (RAV4)",
     "status": "In stock · held", "available_qty": 4, "source": "Brake Job"}
  ],
  "read_by": "keywords",
  "confidence": 0.85,
  "note_category": "water pump",
  "needs_human_check": false,
  "flagged_at": "10:18 AM",
  "status": "open",
  "created_at": "2026-12-02T04:48:00Z",
  "store_id": 1,
  "store_name": "Store A - Downtown",
  "job_type": "brake job",
  "customer_name": "Sarah",
  "promised_at": "2026-12-02T13:00:00",
  "idle_cost_per_hour": 125.0,
  "processing_ms": 21,
  "evidence": "water pump",
  "fallback_reason": "No LLM API key"
}
```

- `status` per part is one of `"0 in stock"`, `"In stock · held"`, `"needs a person to check"`.
- `processing_ms`, `evidence` and `fallback_reason` are only on the `POST /notes` response.
- `created_at` is UTC (with `Z`); `promised_at` is the store's local time.
- Posting a second note for an RO that already has an open stall **updates** that stall instead of adding another. The new note **adds** parts: anything an earlier note found that is still missing stays on the stall (tagged `"Earlier note"`). `notes` lists every note on the job, oldest first; `note` is the latest. `flagged_at` and `created_at` keep the first note's time, so the idle clock never restarts.
- If the note is understood and every part is on the shelf, nothing is stuck: the stall is saved with `status: "clear"`, the RO is not marked stalled, and it does not appear in `GET /stalls` or block the bay on `/board`. A note naming no part stays `open` (it needs a person).

### Option (Source → manager → Re-plan and Trust)

```json
{
  "Option": {
    "rank": 1,
    "source": "Sister store",
    "part_no": "TOY-WP-2021",
    "part_and_delivery": 210,
    "eta_hours": 1,
    "idle_bay_cost": 125,
    "wait_cost": 0,
    "total": 335,
    "reason": "Arrives 3 hours sooner and saves ₹9,875",
    "flags": []
  }
}
```

- **Order:** among options with a known delivery time that are safe to lend, `rank` 1 is the one whose re-planned day has the fewest missed promises, then the fewest cars not ready today, then the fewest minutes late, then the lowest `total`. Options with no delivery time or unsafe to lend come after, by cost. Each option carries `day` (its re-planned day: pickup time, promises missed, minutes late, worked out once and reused by *why not*). When #1 costs more than #2, `reason` says what it keeps that #2 doesn't, e.g. *"Keeps 1 more promised pickup than Supplier Z (Sarah), even though it costs ₹6,275 more."*
- `eta_hours` is `null` when a supplier gave no delivery time; `flags` then contains `"call to confirm delivery time"` and the option ranks below every option with a known time.
- `reason` comes from the AI (≤ 25 words) or the template; it never changes a number. An AI sentence containing a number that is not one of the scores is thrown away and the template is used.
- The response from `GET /stalls/{id}/options` wraps the options:

```json
{
  "plan_id": 1, "plan_status": "proposed", "stall_id": 1, "ro_id": 4521,
  "options": [ …Option…, … ],
  "parts": [{"part_no": "TOY-WP-2021", "part_name": "…", "category": "water pump",
             "explanation_by": "template", "options": [ …Option…, … ]}],
  "chosen": []
}
```

  `options` is the first missing part's list (the part from the tech note); `parts` has one list per missing part. Each Option also carries `source_type` (`sister_store` | `supplier`), `source_id`, `part_cost`, `delivery_cost`, `arrives_at`, `total_known`, `is_alternative` and `order_key`.
- Arrival times count from the stall's `flagged_at` on the RO's day. Once a plan is approved, the endpoint returns it as approved and stops recomputing it.

## Request bodies

```http
POST /notes
{"ro_id": 4521, "note": "Water pump leaking, needs replacing.", "flagged_at": "10:18 AM"}
```
`flagged_at` is optional (defaults to the server's current time). Returns `404` for an unknown RO and `422` for an empty note.

```http
POST /checks/night
{"date": "2026-12-03"}
```
Body optional; default date is tomorrow.

```http
POST /system/llm
{"enabled": false}
```

```http
POST /plans/{id}/approve         (Trust)
{"manager_id": "manager-1", "option": { …Option… }}
{"manager_id": "manager-1", "options": [ …one Option per missing part… ]}
```
Only `part_no`, `source_type` and `source_id` are read from each option; the numbers come from the saved plan. Body optional (default: rank 1 for every part). A second call returns `already_approved: true` with the same reservations. If the chosen sister store has just run out, the next option is reserved and `fell_back_from` says so. `422` for an option not in the plan. `409` if the job is no longer stuck (dismissed, cleared or already sourced), if nothing on the plan is still missing, or if nothing can be reserved. Approving marks any other proposed plan for the job `superseded`.

```http
POST /events                     (Re-plan)
{"type": "no_show", "ro_id": 4524}
{"type": "walk_in", "store_id": 1, "vin": "…", "job_type": "oil change", "duration_minutes": 60}
{"type": "part_late", "plan_id": 7, "delay_hours": 2}
```
`delay_hours` is added to the part's current arrival ("2 hours late": 11:18 AM → 1:18 PM). `new_eta_hours` (hours from now) is still accepted. Each repair order becomes one job per skill (`job_id` `"4521-0"` for the booked job, `"4521-1"` for the repair found during it, with `after` naming the job it follows); `pickups` holds one time per repair order. The re-plan's `changes` start with the repair order the event was about.

```http
POST /plans/{id}/preview                (Trust)
{"options": [{"part_no": "TOY-WP-2021", "source_type": "sister_store", "source_id": 2}]}
→ {"pickup_at": "…T14:15:00", "not_today": false, "lines": ["This also moves Grace's pickup from 2:45 PM to 3:45 PM."], "effects": [...]}
```
Same body as approve. Works the day out with and without the fix and lists every other customer whose pickup gets later or who no longer fits today. Nothing is reserved or saved. Approve logs the same lines in its `plan_approved` entry and returns them as `knock_on`. A customer who was already texted a different time gets a short update ("it will now be ready at 3:45 PM, not 2:45 PM"), not the first text again.

```http
POST /repair-orders/{id}/not-today      (Trust)
{"choice": "overtime"}   or   {"choice": "tomorrow"}
```
For a car the plan can't finish today. When an approval leaves it unfinished, no text is sent: the approval returns `decision_needed: true` and `held_reason`, and the plan's `alerts` carry `choices`. `overtime` lets the work run up to 2 hours past the technician's shift; `tomorrow` books the rest for the next morning. Either one re-plans and is logged, and returns `draft_text` with the real time (never the internal reason) for the manager to read and send. `409` if the car fits today, or if even overtime can't fit it (book tomorrow instead).

### Plan checks (Re-plan)

Every solver plan carries `checked: true`, `violations: []` and `solver.check_ms`. A violation is `{"code": "bay_overlap", "message": "…", "job": …, "other": …}`; codes: `bay_overlap`, `tech_overlap`, `missing_skill`, `outside_shift`, `too_early`, `pinned_moved`, `missing`, `wrong_duration`, `both`, `unknown_job`, `unknown_bay`, `unknown_tech`, `excluded_tech`, `outside_day`, `out_of_order`. A plan with violations is still returned, logged, and audited as `plan_check_failed`. The as-booked day (not a solver plan) has `checked: false`.

### AI guard fields

- `POST /notes`: when the note was refused before reaching the AI, `fallback_reason` says why (e.g. *"Not sent to the AI: the note gives the AI instructions"*). An AI answer that was thrown away gives a `fallback_reason` starting *"AI answer discarded"*.
- `POST /tech/voice`: `guard` is the refusal reason, or `null`.

## Errors

FastAPI's standard shape: `{"detail": "Repair order #9999 not found"}`. The UI shows `detail` in a toast.

| Status | When |
|---|---|
| `401` | `DEMO_ADMIN_TOKEN` is set and a demo control (reset, shop clock, Director events, AI switch) was called without `X-Demo-Token` |
| `423` | Another browser's walkthrough holds the presenter lock; the same demo controls are paused until it ends. Every response also carries `X-Demo-Locked` |
