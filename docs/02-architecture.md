# 2 · Architecture

**Maths decides. AI explains.** Deterministic code owns every number and every action. The language model is a helper with a 3-second budget: when it is slow, unsure or down, the system carries on without it.

## System context

```mermaid
flowchart LR
    subgraph Tekion["From Tekion (DMS, Service AI, Scheduler AI)"]
      RO[Repair orders and VINs]
      ST[Stock and supplier ETAs]
      TN[Tech notes and shifts]
    end

    subgraph Engine["Missing Piece engine · Python, FastAPI"]
      direction TB
      AI["AI layer · LLM with tools<br/>reads notes, explains plans, drafts texts"]
      MATH["Maths layer · same input, same answer<br/>VIN fitment, cost scoring,<br/>OR-Tools scheduling, stock locks"]
      AI <-->|tool calls| MATH
    end

    MGR["Manager<br/>React app inside T1 Pro<br/>one-tap approval"]

    subgraph Act["Then it acts"]
      O[Orders the part]
      B[Updates the bays]
      T[Texts the customer]
      L[Logs every step]
    end

    RO --> Engine
    ST --> Engine
    TN --> Engine
    Engine <--> MGR
    MGR -->|Approve| Act
    NHTSA[(NHTSA VIN decoder)] -.-> MATH
```

## Components

```mermaid
flowchart TB
    subgraph FE["frontend/ · React + Vite"]
      S1[Stuck screen]
      S2[Found screen]
      S3[Moving screen]
      AU[Audit log page]
    end

    subgraph BE["backend/ · FastAPI"]
      direction TB
      subgraph spot["spot/ · Spot"]
        NR[note_reader.py<br/>LLM + keyword fallback]
        VIN[vin.py<br/>decode_vin, fit_part]
        PM[parts_map.py<br/>parts_for_job]
        SC[stock_check.py<br/>check_stock]
        NC[night_check.py<br/>night_check]
      end
      subgraph source["source/ · Source"]
        OP[options.py · find_options, score]
        RS[reserve · row locks + order keys]
        EX[explain · AI 'why #1']
      end
      subgraph replan["replan/ · Re-plan"]
        SCH[scheduler.py · CP-SAT]
        RP[replan · events]
      end
      subgraph trust["trust/ · Trust"]
        AP[approve gate]
        AL[audit helper]
        LLM[call_llm · 3s timeout]
        SCN[scenarios.py]
      end
    end

    DB[(PostgreSQL)]
    RD[(Redis Streams)]
    APS[[APScheduler · 7 PM]]

    FE -->|REST, polled every 3s| BE
    BE -.->|GET /stream · Server-Sent Events: something changed, refresh now| FE
    BE --> DB
    trust --> RD
    APS --> NC
```

Spot is built. Source, Re-plan and Trust are specified in their own docs; the folder names above are the agreed layout.

## The full flow, end to end

```mermaid
sequenceDiagram
    autonumber
    actor Ravi as Ravi (tech)
    participant Spot as Spot
    participant LLM as LLM
    participant DB as PostgreSQL
    participant Source as Source
    actor Mgr as Service manager
    participant Gate as Approve gate
    participant Replan as Re-plan
    actor Sarah as Sarah (customer)

    Ravi->>Spot: POST /notes {ro_id 4521, "Water pump leaking…"}
    Spot->>LLM: read note (tool: lookup_part, temp 0, ≤3 s)
    LLM-->>Spot: {"part_category": "water pump", "confidence": 0.93}
    Note over Spot: AI slow, wrong or <60% sure → keyword rules
    Spot->>DB: job parts + note part → fit to VIN → check stock
    Spot->>DB: save Stall (missing: pump · held: pads, rotors)
    Spot-->>Mgr: Stuck screen: Bay 3 is stuck
    Mgr->>Source: GET /stalls/{id}/options
    Source->>DB: sister stock, suppliers, alternatives
    Source-->>Mgr: Found screen: 1. Sister store ₹8,375 · 2. Supplier A ₹18,250
    Mgr->>Gate: POST /plans/{id}/approve
    Gate->>DB: reserve() · SELECT … FOR UPDATE + unique order key
    Gate->>Replan: replan(store, part ETA)
    Replan-->>Gate: Bay 3: brakes carry on 10:15–12:15, pump 12:15–2:00, ready 2:15 PM
    Gate->>Sarah: "Your car will be ready at 2:15 PM instead of 1:00 PM."
    Gate->>DB: plan approved · audit log written
    Gate-->>Mgr: Moving screen
```

If any step after Approve fails, the gate rolls back the database changes and logs what happened, so nothing is half done.

## Hand-over between stages

```mermaid
flowchart LR
    SP[Spot] -- Stall --> SO[Source]
    SO -- "Option[] ranked" --> MGR{Approve}
    MGR -- chosen Option --> TR[Trust]
    TR -- arrival time --> RP[Re-plan]
    RP -- schedule + pickup time --> TR
    TR -- customer text + audit --> OUT[(messages, audit_log)]
```

The exact shapes are in [API contracts](04-api-contracts.md).

## Built to scale and stay up

| Concern | Design |
|---------|--------|
| **Event-driven** | Stock and RO changes become events on Redis Streams, one stream per store: `events:{db}:store:{id}` (one set per database). |
| **Scales out** | A worker per store reads with `XREADGROUP`. Workers are stateless, so more stores means more workers. |
| **Fails safe** | Every AI call goes through one wrapper with a 3-second timeout. On any error it returns nothing and the caller uses its fallback: keyword rules for notes, a sentence template for explanations and texts. |
| **No double orders** | `SELECT … FOR UPDATE` on the stock row plus `order_key UNIQUE` with `ON CONFLICT DO NOTHING`. |
| **Same input, same answer** | The LLM runs at temperature 0, and every ranking and schedule is computed by deterministic code. |
| **Works offline for the demo** | Demo VINs are pre-loaded into `vehicles`, so VIN fitment needs no internet. |

## Fail-safe paths in Spot (built)

```mermaid
flowchart TD
    N[Tech note] --> E{AI enabled<br/>and key set?}
    E -- no --> K[Keyword rules]
    E -- yes --> C[Call LLM with lookup_part tool]
    C --> T{Answered<br/>within 3 s?}
    T -- no --> K
    T -- yes --> ER{Error?}
    ER -- yes --> K
    ER -- no --> CF{Confidence ≥ 60%<br/>and a part named?}
    CF -- no --> K
    CF -- yes --> AIOK[Use the AI answer · read_by = AI]
    K --> KM{Phrase or<br/>fuzzy match?}
    KM -- yes --> KOK[read_by = keywords]
    KM -- no --> H[read_by = unrecognized<br/>'needs a person to check']
```

## Technology

| Layer | Choice | Why |
|-------|--------|-----|
| API | Python 3.11, FastAPI, SQLAlchemy 2 | Fast to build, typed contracts with Pydantic |
| Database | PostgreSQL 16 (SQLite for tests) | Row locks and unique constraints for safe ordering |
| Scheduler | Google OR-Tools CP-SAT | Exact constraints (skills, shifts, no overlap) with a time limit |
| AI | LLM with tool calling (Gemini or OpenAI), temperature 0 | Reads messy notes; explains decisions |
| Queue | Redis 7 Streams | Per-store ordering, consumer groups, replay |
| Jobs | APScheduler | Night-before check at 7 PM |
| VIN | NHTSA vPIC DecodeVinValues (free) | Make, model, year, engine |
| UI | React 18, Vite 5 | Lives inside T1 Pro as a panel |
