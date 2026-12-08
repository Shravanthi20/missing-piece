# 3 · Data model

Source of truth: [`backend/models.py`](../backend/models.py) (SQLAlchemy) and [`backend/schema.sql`](../backend/schema.sql) (plain PostgreSQL). Keep them in step.

## Entity diagram

```mermaid
erDiagram
    stores ||--o{ bays : has
    stores ||--o{ technicians : employs
    stores ||--o{ stock : holds
    stores ||--o{ repair_orders : books
    vehicles ||--o{ repair_orders : "is serviced in"
    bays ||--o{ repair_orders : "hosts"
    technicians ||--o{ repair_orders : "works on"
    parts ||--o{ stock : "stocked as"
    parts ||--o{ suppliers : "sold by"
    parts ||--o{ alternatives : "can swap for"
    repair_orders ||--o{ stalls : "raises"
    repair_orders ||--o{ night_warnings : "warned by"
    repair_orders ||--o{ reservations : "reserves"
    repair_orders ||--o{ plans : "planned by"
    repair_orders ||--o{ messages : "texts"
    job_parts }o--|| parts : "category of"

    stores {
        int id PK
        text name
        float distance_km
    }
    bays {
        int id PK
        int store_id FK
        text name
    }
    technicians {
        int id PK
        int store_id FK
        text name
        json skills
        text shift_start
        text shift_end
    }
    vehicles {
        text vin PK
        text make
        text model
        int year
        text engine
    }
    repair_orders {
        int id PK
        text vin FK
        int store_id FK
        int bay_id FK
        int tech_id FK
        text job_type
        text customer_name
        text status
        date scheduled_date
        timestamp promised_at
        int duration_minutes
    }
    job_parts {
        int id PK
        text job_type
        text part_category
        int qty
    }
    parts {
        text part_no PK
        text category
        text name
        text make
        text model
        int year_from
        int year_to
        text engine
    }
    stock {
        int store_id PK
        text part_no PK
        int qty
        int reserved
    }
    suppliers {
        int id PK
        text name
        text part_no FK
        float price
        float delivery_cost
        float eta_hours "nullable"
    }
    reservations {
        int id PK
        int ro_id FK
        text part_no FK
        text source
        text order_key UK
        text status
    }
    plans {
        int id PK
        int ro_id FK
        json options
        json chosen_option
        text status
        json schedule
    }
    audit_log {
        int id PK
        timestamp time
        text actor
        text action
        json input
        text reason
    }
    stalls {
        int id PK
        int ro_id FK
        text note
        json missing
        json held
        text read_by
        float confidence
        text note_category
        text status
        text flagged_at
    }
    alternatives {
        int id PK
        text part_no FK
        text alt_part_no FK
        bool approved
    }
    messages {
        int id PK
        int ro_id FK
        text text
        timestamp sent_at
    }
    night_warnings {
        int id PK
        date check_date
        int ro_id FK
        text vin
        text job_type
        json missing_parts
        json held_parts
    }
```

## Tables and owners

| Table | Key columns | Used by | Notes |
|-------|-------------|---------|-------|
| `stores` | id, name, distance_km | Spot, Source | `distance_km` drives sister-store delivery time (30 km/h + 15 min to pack) |
| `bays` | id, store_id, name | Re-plan | 4 per store |
| `technicians` | id, store_id, name, skills, shift_start, shift_end | Re-plan | `skills` is a list of job types |
| `vehicles` | vin, make, model, year, engine | Spot, Source | Cache of NHTSA decodes; demo VINs are pre-loaded |
| `repair_orders` | id, vin, store_id, bay_id, tech_id, status, promised_at | Spot, Re-plan, Trust | Also `job_type`, `customer_name`, `scheduled_date`, `duration_minutes` |
| `job_parts` | job_type, part_category, qty | Spot | The job-to-parts map, e.g. brake job → pads + rotors |
| `parts` | part_no, category, make, model, year_from, year_to, engine | Spot, Source | Fitment table: a part fits a car when all five match |
| `stock` | store_id, part_no, qty, reserved | Spot, Source | Available = `qty − reserved` |
| `suppliers` | id, name, part_no, price, delivery_cost, eta_hours | Source | `eta_hours` may be empty → "call to confirm" |
| `reservations` | id, ro_id, part_no, source, order_key (unique), status | Source, Trust | The final hold, written only after Approve |
| `plans` | id, ro_id, options, chosen_option, status, schedule | Source, Re-plan, Trust | status: `proposed` → `approved` (or `failed`) |
| `audit_log` | id, time, actor, action, input, reason | Trust | Every stage writes through one `audit()` helper |
| `stalls` | id, ro_id, missing, held, read_by, created_at | Spot, Source, Trust | Also `note`, `confidence`, `note_category`, `status`, `flagged_at` |
| `alternatives` | part_no, alt_part_no, approved | Source | Only `approved = true` rows are offered |
| `messages` | id, ro_id, text, sent_at | Trust | Simulated customer texts |
| `night_warnings` | check_date, ro_id, vin, job_type, missing_parts, held_parts | Spot | Written by the night-before check |

## Status values

| Field | Values |
|-------|--------|
| `repair_orders.status` | `scheduled` · `in_progress` · `stalled` · `completed` (Re-plan adds `no_show`) |
| `stalls.status` | `open` · `dismissed` · `sourced` (set by Trust after approval) |
| `stalls.read_by` | `AI` · `keywords` · `unrecognized` |
| `plans.status` | `proposed` · `approved` · `failed` |
| `reservations.status` | `reserved` · `ordered` · `received` · `released` |

## Held vs reserved

- **Held (soft):** Spot lists in-stock parts on the stall as held. Nothing changes in `stock`. This keeps the approval gate honest: no database change happens before Approve.
- **Reserved (final):** after Approve, Source's `reserve()` takes a row lock, increments `stock.reserved` and inserts into `reservations`.

## Seed data (`backend/seed.py`)

| What | Count | Highlights |
|------|------:|------------|
| Stores | 3 | Store A Downtown (home), Store B sister store (22.5 km), Store C Westside (45 km) |
| Bays | 12 | 4 per store |
| Technicians | 7 | Ravi, Maya, Carlos and Omar at Store A; Elena and Marcus at B; Priya at C |
| Vehicles | 6 | Sarah's 2021 RAV4 2.5L `2T3F1RFV5MW204521`, a 2015 RAV4 for the "different year" test, plus a CR-V, F-150, Camry and Outback |
| Parts | 30 | Per make, model, year range and engine |
| Suppliers | 3 | Supplier A, B (no delivery time) and C, across 4 price rows |
| Repair orders | 21 | RO #4521 is Sarah's SUV in Bay 3 (brake job, promised 1 PM) |

**The demo hinge:** Store A has **0** water pumps `TOY-WP-2021` but 4 pads and 4 rotors. The sister store has 2 water pumps. Store C has none, so Source ranks the sister store (₹8,375) first and Supplier A (₹18,250) second, with Supplier B (no delivery time) last.

**Nobody has it:** the Outback's water pump `SUB-WP-2021` has 0 in all three stores and no supplier lists it, so finding it on Olivia's car (RO #4526) gives the **No source found** card. The walkthrough's afternoon uses it, then books her back in when the part arrives.

Run `python seed.py` (inside `backend/`) to drop and reload everything, or use **Reset demo data** in the app.

## Migrations

There is no migration tool yet. `create_all()` creates missing tables; `database.ensure_columns()` adds the few columns added after the first release (`stalls.confidence`, `stalls.note_category`) to an existing database. For any bigger change, reseed.
