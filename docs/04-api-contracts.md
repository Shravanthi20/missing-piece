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
| `GET` | `/stalls/{id}/options` | Source | Built | Ranked **Option** list per missing part; saves it as a `proposed` plan (nothing reserved) |
| `GET` | `/sourcing?store_id=1` | Source | Built | Approved stalls whose part is on its way: the stall, what was chosen, and when it arrives |
| `POST` | `/plans/{id}/approve` | Trust | Partly built | Source part built: locks the plan, reserves each chosen part, marks it approved. Also re-plans the bays with the part's arrival time (`replanned`, `pickup_at`, `changes` in the response); text and log still to add. Moves the RO's open stall to `sourced`, so it leaves `GET /stalls` and the bay shows `waiting` on `/board` |
| `GET` | `/bays/{id}/schedule` | Re-plan | Built | A bay's timeline for the day (from the live plan) |
| `GET` | `/schedule?store_id=1` | Re-plan | Built | The store's live plan: every job's bay, technician and times, what changed, pickup times, jobs waiting or not fitting today. Before any re-plan it shows the day as booked |
| `POST` | `/events` | Re-plan | Built | `no_show`, `walk_in` or `part_late`: applies it, re-plans the store and returns `{event, message, schedule}`. `409` for a no-show on a job already started; `404`/`422` for an unknown plan or bad walk-in |
| `GET` | `/audit` | Trust | To build | The audit log |
| `POST` | `/scenarios/run` | Trust | To build | Runs the 50-scenario test and returns the results |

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
    "reason": "Arrives 3 hours sooner and saves $395",
    "flags": []
  }
}
```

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
{"type": "part_late", "plan_id": 7, "new_eta_hours": 3}
```

## Errors

FastAPI's standard shape: `{"detail": "Repair order #9999 not found"}`. The UI shows `detail` in a toast.
