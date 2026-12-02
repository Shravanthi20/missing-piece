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
| `GET` | `/stalls/{id}/options` | Source | To build | Ranked **Option** list for a stall |
| `POST` | `/plans/{id}/approve` | Trust | To build | The approval gate: reserve, re-plan, text, log |
| `GET` | `/bays/{id}/schedule` | Re-plan | To build | A bay's timeline for the day |
| `POST` | `/events` | Re-plan | To build | `no_show`, `walk_in` or `part_late` |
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
- Posting a second note for an RO that already has an open stall **updates** that stall instead of adding another.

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
- `reason` comes from the AI (≤ 25 words) or the template; it never changes a number.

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
```

```http
POST /events                     (Re-plan)
{"type": "no_show", "ro_id": 4524}
{"type": "walk_in", "store_id": 1, "vin": "…", "job_type": "oil change", "duration_minutes": 60}
{"type": "part_late", "plan_id": 7, "new_eta_hours": 3}
```

## Errors

FastAPI's standard shape: `{"detail": "Repair order #9999 not found"}`. The UI shows `detail` in a toast.
