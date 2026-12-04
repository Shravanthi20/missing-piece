# Missing Piece

**No service bay should sit idle waiting for a part.**

Missing Piece is an AI agent for dealership service departments. It spots a stalled repair the moment a technician writes it up, finds the right part across sister stores and suppliers, and re-plans the bays so no one waits, all with one tap from the service manager.

> TEK-QUBIT: Women of Impact 2026 · Theme 1: AI & Automation · Use case: Service Parts Shortage Resolver Agent
> Team **ImaginAI**: Shravanthi S · Saravana Priyaa C R · Amrita Vishwa Vidyapeetham

---

## The problem

Service and parts bring in **50.5% of a dealership's gross profit** (NADA). One bay earns **$1,000+ a day, about $125 for every idle hour** (MOTOR). Customers leave mainly over **long, unexpected waits**, not over quality (Cox Automotive).

One missing part can freeze a bay for a whole morning:

| Time | What happens today |
|------|--------------------|
| 10:00 AM | Sarah's SUV is driven into Bay 3 for a routine brake job (RO #4521) |
| 10:18 AM | Ravi, the technician, finds a leaking water pump. None in stock. |
| 10:20 AM – 1:00 PM | Bay 3 is frozen and Ravi waits. The advisor phones suppliers all morning. Sarah hears nothing. |

Dealer software can flag that a part is missing. But finding it, weighing cost against delay and re-planning the bays is still done by phone.

## The solution: Spot it. Source it. Re-plan it.

```mermaid
flowchart LR
    N["Tech note<br/>'Water pump leaking'"] --> SPOT
    SPOT["01 · SPOT<br/>Read the note, match parts to the VIN,<br/>check stock: held vs missing"] -->|Stall| SOURCE
    SOURCE["02 · SOURCE<br/>Sister stores, suppliers, approved alternatives,<br/>ranked by total cost of delay"] -->|Ranked options| M{{"Manager taps<br/>Approve"}}
    M --> REPLAN["03 · RE-PLAN<br/>Order the part, keep the booked work going,<br/>draft the customer's text for the manager to send"]
```

| | Stage | What it does |
|---|-------|--------------|
| 01 | **Spot** · catch the stall | Reads tech notes and flags a stuck job in seconds. Every evening it also checks tomorrow's bookings against stock and warns early. |
| 02 | **Source** · find the best fix | Searches sister stores, outside suppliers and approved alternatives, all matched to the car's VIN, then ranks them by the **total cost of delay**, not the sticker price. |
| 03 | **Re-plan** · keep the bay earning | Splits each repair order into one job per skill: the booked work (Sarah's brakes) carries on now, and the repair found during it (the water pump) runs once its part arrives. Jobs already under way stay where they are. Texts the customer an honest new time, fills no-show gaps and slots in walk-ins. |
| ✓ | **Trust** · safe and measurable | Nothing happens until the manager approves. Every step is logged with its reason. If the AI is down, the maths still works. |

### How a fix is ranked

```
Total cost = part + delivery + (idle bay hours × $125) + customer wait cost
```

| Option | Part + delivery | Idle bay | Customer wait | **Total** |
|--------|---------------:|---------:|--------------:|----------:|
| 1. Sister store, 1 hr | $210 | $125 | $0 | **$335** |
| 2. Supplier A, 4 hrs | $180 | $500 | $50 loaner | **$730** |

Supplier A's part is $30 cheaper, but the sister store saves **$395** once the idle bay is counted.
*Prices are illustrative. $125 = about $1,000 a bay-day ÷ 8 hours.*

### A human stays in charge

Nothing happens until the manager taps **Approve**. No part is ordered, no job is moved and no text is sent without that tap, and every decision is logged with its reason.

**Maths decides. AI explains. Humans approve. The system executes.**

---

## Architecture

```mermaid
flowchart LR
    subgraph IN["From the DMS"]
      RO[Repair orders and VINs]
      ST[Stock and supplier ETAs]
      TN[Tech notes and shifts]
    end
    subgraph ENG["Missing Piece engine · Python, FastAPI"]
      AI["AI layer<br/>LLM with tools: reads notes,<br/>explains plans, drafts texts"]
      MATH["Maths layer<br/>VIN fitment, cost scoring,<br/>OR-Tools scheduling, stock locks"]
      AI <--> MATH
    end
    MGR["Manager app (React)<br/>one-tap approval"]
    OUT["Orders the part · updates the bays<br/>drafts the customer's text · logs every step"]
    IN --> ENG <--> MGR
    MGR -->|Approve| OUT
```

- **AI layer:** a language model with tool calling reads messy notes ("watr pump leakng"), explains why option 1 wins, and drafts the customer text. Temperature 0, a 3-second budget, and it never changes a number.
- **Maths layer:** VIN fitment, total-cost scoring, the OR-Tools CP-SAT bay scheduler, and stock row locks with unique order keys. Same input, same answer.
- **Built to scale and stay up:** stock and repair-order changes are queued per store (Redis Streams) and handled by stateless workers. If the AI is down, keyword rules read the notes and the maths still ranks and re-plans.

### Edge cases, handled

| Case | How |
|------|-----|
| Only some parts missing | Parts in stock are held; only the missing ones are sourced |
| Wrong part for the car | Every part is matched to the VIN: make, model, year range and engine |
| Two orders at once | The stock row is locked when picked; unique order keys stop repeats |
| Missing or late data | An unknown delivery time is flagged "call to confirm", never guessed; a late part triggers a re-plan |
| AI down, slow or unsure | Keyword rules take over; the result always says who read the note and why |
| A job already under way | It stays pinned in its bay with its technician; only work that hasn't started moves |
| Approving one fix delays another customer | Shown under Approve before the tap ("This also moves Grace's pickup from 1:45 to 2:30 PM") and written into the approval's log entry; Grace's next text is a short update, not a repeat |
| A text to the customer | Never sent inside the approval: the text opens for the manager to read and press Send. "Not now" leaves a yellow "hasn't been told" banner with a Text button |
| The car can't be finished today | Nobody is texted yet: the manager chooses overtime (up to 2 hours) or tomorrow, then the customer gets a real time, never the internal reason |

---

## What's built

| Stage | State |
|-------|-------|
| Foundation: repo, database schema, seed data, app shell, API contracts | ✅ Done |
| **Spot**: note reading, VIN fitment, stock check, night-before check, Stuck screen | ✅ Done, 11 automated tests |
| **Source**: options, scoring, stock locks, order keys, AI explanation, Found screen | ✅ Done, 33 automated tests (5 need PostgreSQL) |
| **Re-plan**: OR-Tools scheduler, one job per skill, pinned jobs under way, approval re-plan, no-shows, walk-ins, late parts, Moving screen | ✅ Done, 41 automated tests |
| **Trust**: approval gate (reserve → re-plan → text → approve, all-or-nothing), knock-on preview, audit log, customer texts and updates, the manager's overtime-or-tomorrow choice, Redis Streams queue, fail-safe AI, stocking tips, 50-scenario test | ✅ Done, 18 automated tests |

### The Stuck screen

- **Summary numbers:** bays blocked, a live counter of money lost while bays sit idle, parts missing, parts held and early warnings for tomorrow
- **Bay board:** each bay's car, job, technician and due time; a blocked bay turns red
- **Stall cards:** the technician's note, how it was read (AI or keyword rules, confidence, the matched words), and every part tagged **0 in stock** or **In stock · held**
- **Note composer:** one-tap test notes: Ravi's exact note, a misspelt note, squealing pads, and a note that names no part
- **Night-before check:** tomorrow's bookings that are missing a part
- **Sidebar:** switch the AI off live to show the fallback, and reset the demo data

---

## Quick start

**Prerequisites:** Python 3.11+, Node.js 18+, PostgreSQL 16 (local or Docker).

### 1. Database

```powershell
Copy-Item .env.example .env      # set POSTGRES_PASSWORD
docker compose up -d postgres
```

Or use a local PostgreSQL with a database called `missing_piece`. For a quick look without Postgres, set `DATABASE_URL=sqlite:///./missing_piece.db` in `backend/.env`.

### 2. Backend

```powershell
cd backend
pip install -r requirements.txt
Copy-Item .env.example .env      # set DATABASE_URL; add GEMINI_API_KEY or OPENAI_API_KEY for AI note reading
python seed.py                   # load the demo dealer group
uvicorn main:app --reload --port 8000
```

API docs at http://localhost:8000/docs. Without an LLM key the agent reads notes with keyword rules.

### 3. Frontend

```powershell
cd frontend
npm install
npm run dev
```

Open http://localhost:5173.

### Try it

1. Under **Technician note**, tap **Ravi's note**, then **Post note**. Bay 3 turns red: the water pump is "0 in stock", and the brake pads and rotors are "In stock · held".
2. Switch the AI off in the sidebar and post the **Misspelt** note. The keyword rules still find the water pump.
3. Post **No part named**. The stall asks for a person to check.
4. Under **Night-before check**, tap **Run check now** to see tomorrow's bookings that are missing parts.
5. **Reset demo data** in the sidebar starts again from a clean state.

### Optional: the event queue

With Redis running (`docker compose up -d redis`) and `REDIS_URL=redis://localhost:6379/0` in `backend/.env`, start one worker per store:

```bash
cd backend
python -m trust.worker --store 1
```

Without Redis the app works the same; every step runs directly.

### The 50-scenario test

```bash
cd backend
python -m scripts.scenarios   # prints the table and writes scripts/scenario_results.md
```

### Tests

```powershell
cd backend
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = "1"
python -m pytest -q
```

Tests use their own SQLite file and switch the AI off, so they need no network or keys.

---

## Demo data

A made-up dealer group: **3 stores, 12 bays, 7 technicians** with skills and shifts, **31 parts**, **3 suppliers** and **21 repair orders**. Store A's four bays are all busy in the morning (Bay 4: Grace's suspension repair with Omar), so while Sarah's water pump is on its way, Bay 3 is the only bay that can take waiting work.
The hero case is **RO #4521**: Sarah's 2021 Toyota RAV4 2.5L in Bay 3 for a brake job, promised at 1:00 PM. The home store has no water pump for it; the sister store has two.

## API

| Method | Path | What it does |
|--------|------|--------------|
| `POST` | `/notes` | Read a tech note for an RO and return a Stall |
| `GET` | `/stalls` | Open stalls and night-before warnings |
| `POST` | `/checks/night` | Check tomorrow's bookings against stock |
| `GET` | `/board` | Today's bay board for a store |
| `GET` | `/repair-orders` | Open repair orders |
| `POST` | `/system/llm` | Switch the AI on or off |
| `GET` | `/stalls/{id}/options` | Ranked options *(Source)* |
| `POST` | `/plans/{id}/preview` | Before the tap: the new pickup time and who else it moves; nothing is saved *(Trust)* |
| `POST` | `/plans/{id}/approve` | The approval gate *(Trust)* |
| `GET` | `/schedule` | The store's live plan: every bay, what changed, pickup times, alerts *(Re-plan)* |
| `GET` | `/bays/{id}/schedule` | A bay's re-planned day *(Re-plan)* |
| `POST` | `/events` | No-show, walk-in or late part (`delay_hours` is added to the current arrival) *(Re-plan)* |
| `POST` | `/repair-orders/{id}/not-today` | The manager's choice for a car that doesn't fit today: `overtime` or `tomorrow` *(Trust)* |

The full contracts, including the Stall and Option hand-over objects, are in [docs/04-api-contracts.md](docs/04-api-contracts.md).

## Technology

| Component | Technology |
|-----------|------------|
| Backend | Python, FastAPI, SQLAlchemy |
| Database | PostgreSQL (SQLite for tests) |
| AI | LLM with tool calling (Gemini or OpenAI), keyword fallback |
| Optimisation | Google OR-Tools CP-SAT |
| Events | Redis Streams |
| Scheduling | APScheduler (night-before check at 7 PM) |
| Vehicle data | NHTSA VIN decoder |
| Frontend | React, Vite |

## Repository layout

```
missing-piece/
├── backend/
│   ├── main.py            FastAPI app, start-up seeding, 7 PM night check
│   ├── models.py          database tables
│   ├── schemas.py         API contracts (Stall, Option, …)
│   ├── seed.py            demo dealer group
│   ├── schema.sql         plain PostgreSQL schema
│   ├── spot/              note reader, VIN fitment, stock check, night check, routes
│   └── tests/
├── frontend/
│   └── src/               app shell, screens (Stuck, Found, Moving), styles
├── docs/                  full project documentation
└── docker-compose.yml     PostgreSQL and Redis
```

## How we prove it works

We replay **50 stall scenarios** twice, the usual way (first supplier with the part, car left in the bay) and with Missing Piece. Then we compare idle bay hours, promises kept, cost per fix, time to a plan, and how many of 20 labelled notes are read correctly. A fixed random seed makes every run give the same numbers.

## Expected impact

Illustrative estimate for three stores, each with 2 stalled repairs a day wasting about 3 bay-hours each. Missing Piece wins back 60% of that time:

```
3.6 h a day × $125 × 26 days × 3 stores = $35,100 a month
```

| Who | What they get |
|-----|---------------|
| Dealer | $35,100 more service revenue a month, or $17,550 even at half the stalls |
| Technicians | About 280 hours a month of real work instead of waiting |
| Customers | Their car back the same day, with an honest text if plans change |

## Future scope

- Live integration with the dealer management system and supplier inventories
- Learning which parts stall most often and suggesting what to keep on the shelf
- Demand forecasting across the dealer group
- Service performance analytics for managers

## Documentation

Everything else is in [`docs/`](docs/README.md): architecture and data diagrams, the API contracts, the technical design specification, the UI guide, the setup runbook, the test plan, the demo script and the decision log.

---

*Missing Piece: making every service bay count.*
