# Missing Piece

**No service bay should sit idle waiting for a part.**

Missing Piece is an AI agent for dealership service departments. It spots a stalled repair the moment a technician writes it up, finds the right part across sister stores and suppliers, and re-plans the bays so no one waits, all with one tap from the service manager.

> TEK-QUBIT: Women of Impact 2026 · Theme 1: AI & Automation · Use case: Service Parts Shortage Resolver Agent
> Team **ImaginAI**: Shravanthi S · Saravana Priyaa C R · Amrita Vishwa Vidyapeetham

<table>
<tr>
<td align="center"><b>Spot</b><br/>a stuck job in seconds,<br/>by note or by voice</td>
<td align="center"><b>Source</b><br/>the best part across stores,<br/>ranked by the cost of delay</td>
<td align="center"><b>Re-plan</b><br/>the bays, so nobody<br/>waits on one part</td>
<td align="center"><b>Follow through</b><br/>texts, reminders, deliveries<br/>and bad parts, handled</td>
</tr>
</table>

**What makes it different**

- **Acts alone only when nobody is affected.** Is anyone late? Is this new work? Is it another store's last unit? It asks a person whenever the answer is yes.
- **Speaks the customer's language.** Texts, chat, names and the whole technician and customer apps work in Tamil, Hindi or Kannada, and the pickup time is never mistranslated.
- **Doesn't stop at "approved".** It chases a customer who hasn't answered, pings the technician when the part reaches the bay, and finds another part if the first one is wrong or damaged.
- **Maths decides, AI explains, people approve what matters.** If the AI is down, everything still works.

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
| 04 | **Trust** · safe and measurable | Nothing happens until the manager approves. Every step is logged with its reason. If the AI is down, the maths still works. |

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

### A human decides whenever someone's time or money is at stake

The agent fixes a stuck job on its own only when nothing changes for anyone: the part belongs to work the customer already agreed to (brake pads for a brake job), the car is still ready by the promised time, no other customer's pickup moves and every delivery time is confirmed. The decision rests on impact, not price. Everything else goes to a person:

| Situation | Who decides |
|-----------|-------------|
| The customer's car would be late or not ready today, another customer's pickup would move, it's new work the customer hasn't agreed to (unless they tapped Approve in the app), or a delivery time is unknown | The car's own store manager |
| The best source is another store's **last unit** of the part | That store's manager, before anything is taken |
| A customer asks for a person or is unhappy in the chat | The store manager calls or messages them, and can change the price |

Every step, by the agent or a person, is logged with its reason.

**When the agent approves alone, it also tells the customer.** The text is a fixed, safe template ("we're bringing in the brake pads, arriving about 11:15 AM. Your car will be ready at 1:00 PM, on time.") in the customer's language, and is logged as *sent automatically*. Good news goes out the same way: whenever a re-plan makes a car ready **earlier** than the customer was told, they get the new time without anyone typing it. Bad news (a later time, new work, a price) is always written or checked by a person.

> **Demo case:** Noah's 2015 RAV4 (Ravi, Bay 1) needs brake pads for the brake job he booked. A sister store has them and the car stays on time, so the agent approves, reserves and texts Noah on its own. Sarah's water pump is new work that makes her late, so it still goes to Neha.

**Maths decides. AI explains. People approve what matters. The system executes.**

### Three people, three apps

| App | Who | What they do |
|-----|-----|--------------|
| **Technician** (phone) | Ravi | Sees today's jobs, reports a missing part by **voice** (Hindi, Kannada, Tamil or English) or by picking parts that fit the car, sees each part's state (finding, waiting for approval, on the way, delivered to the bay, on the shelf), gets a ping when a part reaches the bay, and can report it as wrong or damaged |
| **Service manager** (desk) | Neha (Store A), Arjun (Store B) | Approvals inbox, customers (chat, log a call, change the bill, hand back to the assistant), **reports** (30 days of stock-outs, borrowing between stores, who approved, escalations), activity, stock, plus the floor, day plan and audit views. The same person approves their own store's fixes and is asked when another store wants their last unit |
| **Customer** (phone) | Sarah | Live status and ready time, in-app updates, chat assistant (answers in the app's language) with hand-over to a person, store pickup or home delivery, bill and Razorpay checkout (test mode) |

`#/live` shows all three side by side on one backend, for presenting. `#/story` keeps the guided single-screen walkthrough. Every role app has a language switch (English, हिन्दी, ಕನ್ನಡ, தமிழ்); the choice carries across all open apps.

**Voice notes.** On a job, the technician taps the mic and says what the car needs: "वाटर पंप लीक हो रहा है और ब्रेक पैड भी घिस गए हैं". Sarvam's speech-to-text (`saaras`) hears the clip twice in parallel, once as said and once translated to English, with the car's part names as key terms. The AI (or keyword rules that also know the common words in Devanagari, Kannada and Tamil script) turns it into a list of parts. Each part has its own approve and retry buttons, and there are **Approve all** and **Retry all** for the batch. Parts that don't fit the car, aren't known, or were already reported are flagged and never logged. Approved parts go through exactly the same report as a picked part.

### In the customer's own language

| | What happens |
|---|---|
| **Texts** | The manager writes in English and the customer receives the text in their language. The manager sees both versions before pressing Send, and the customer can tap **Show English**. |
| **Times stay exact** | Sarvam Translate tries first, then the language model, then a hand-written template (Tamil, Hindi and Kannada). A translation is used only if **every clock time in the English is still there**, so "2:15 PM" never becomes the wrong hour. |
| **Approve in the app** | Instead of "Reply YES", the customer taps **Approve** on the message. It is logged and the job goes on. |
| **The whole app** | Choose Tamil and the technician and customer apps are fully in Tamil: buttons, plan changes, the agent's reasons, notes, and even **names** (Sarvam transliteration: Ravi → ரவி). The manager's screens stay in English. |
| **Chat** | The assistant answers in the app's language, and its **Talk to a person** button and the staff names are in that language too. |
| **Voice** | The AI reads both the technician's words as spoken and the English translation, so a part named in Tamil isn't lost in translation. |

### After the approval: following through

```mermaid
flowchart LR
    A["Approved"] --> T["Customer texted<br/>(by a person, or automatically<br/>when nothing changes for them)"]
    T -->|no answer in 15 min| R["Reminder text<br/>in their language"]
    R -->|still nothing at 30 min| C["Call task<br/>for the manager"]
    T -->|taps Approve| OK["Job goes on;<br/>call task closes itself"]
    A --> P{"Part checked in"}
    P -->|"It arrived"| D["Delivered to Bay 3<br/>Ravi gets a ping"]
    P -->|"Wrong part / Damaged"| W["Sent back or written off,<br/>that source left out,<br/>agent finds another"]
    D -->|"Ravi opens the box: it's wrong"| W
```

| Event | Who reports it | What Missing Piece does |
|-------|----------------|-------------------------|
| **Customer hasn't approved** | Nobody: the agent notices | 15 min: a reminder text. 30 min: a "Call Sarah" task in the manager's Customers list. It closes on its own when she taps Approve. |
| **Part arrived** | Manager (Day plan → *A part was checked in*) | Marks it delivered to the car's bay. Ravi's phone shows *"Water pump delivered to Bay 3. Ready to fit."* and Sarah's app says it is being fitted. |
| **Wrong or damaged part** | Manager, or the **technician** from his phone | Returns the part (wrong) or writes it off (damaged), leaves that source out, re-opens the job and lets the agent find another, under the usual approval rules. Ravi gets a red *"Don't fit it"* warning. |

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
| A sister store has one unit left | Its manager is asked first and the job waits. If the unit is gone by the time they answer, the request closes and the agent tries the next source. Two jobs asking for the same unit are shown as competing |
| A manager picks another store's last unit by hand | Not taken: that store's manager is asked first (or the pick is refused if they already declined). An approval never falls back onto another store's last unit |
| Another part reported while a manager decides | The open request is withdrawn and one new request covers every part, so nothing is left unsourced |
| The job moved on before someone answered | The request closes with the reason; nothing is ordered or sent |
| A discount after the customer paid | The bill shows the refund due, to the manager and the customer |
| A part said by voice is on the shelf, unknown or doesn't fit | On the shelf: set aside, and the technician is told. Unknown or not fitting: flagged in the list and never logged |
| A bay sits free but the job waits for a busier one | The plan says why: "with Ravi, the only technician who does alternators" |
| The agent could approve alone, but it's new work | It still asks, unless the customer already tapped **Approve** in the app. Parts for the booked job (pads for a brake job) don't count as new |
| Another customer's pickup moves but stays on time | Not a reason to ask a person; it's only a reason if they'd be later than promised or than they were told |
| A re-plan makes a car ready sooner | The customer is texted the earlier time automatically |
| A translation drops or changes a time | It's thrown away and the hand-written template is used |
| The customer doesn't answer | Reminder at 15 minutes, call task at 30. The reminder keeps the pickup time they were already told, so no false "hasn't been told" alert |
| A part arrives wrong or damaged | The unit is returned or written off and its stock fixed; that store or supplier is never offered again for this car |
| A part is checked in twice | The second check-in is refused |
| The first AI call of the day is slow | The AI is warmed up when the backend starts, and the "why" line waits a little longer before falling back to the template |

---

## What's built

| Stage | State |
|-------|-------|
| Foundation: repo, database schema, seed data, app shell, API contracts | Done |
| **Spot**: note reading, VIN fitment, stock check, night-before check, Stuck screen | Done, 11 automated tests |
| **Source**: options, scoring, stock locks, order keys, AI explanation, Found screen | Done, 33 automated tests (5 need PostgreSQL) |
| **Re-plan**: OR-Tools scheduler, one job per skill, pinned jobs under way, approval re-plan, no-shows, walk-ins, late parts, Moving screen | Done, 41 automated tests |
| **Follow-through**: impact-based auto-approve, automatic texts, translated texts and apps, approve in the app, approval reminders and call tasks, part delivered to the bay, wrong or damaged parts (manager or technician) | Done, part of the 140-test suite |
| **Trust**: approval gate (reserve → re-plan → text → approve, all-or-nothing), knock-on preview, audit log, customer texts and updates, the manager's overtime-or-tomorrow choice, Redis Streams queue, fail-safe AI, stocking tips, 50-scenario test | Done, 18 automated tests |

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

### Try it: the three roles

Open http://localhost:5173 and pick **Live demo: all roles side by side** (or sign in as one person).

1. **Ravi** (left): on Sarah's brake job tap the **mic** and say "the water pump is leaking" (any of the four languages), then **Approve**. Or tap **Report a missing part** and pick **Water pump**. The part shows "Finding it…", then "Waiting for approval".
2. Store B has only one water pump left, so switch the middle pane to **Arjun · Store B** and tap **Send it**.
3. Sarah's car would now be late, so switch back to **Neha · Store A**: the request says why. Tick the goodwill discount, **Approve**, then check the text and **Send text**.
4. **Sarah** (right) sees the new ready time, the text and the discount. In **Chat**, ask "Why is it late?", then write that you want the manager.
5. **Neha → Customers**: reply, log the call, change the bill, **Mark as sorted**.
6. **Bill → Pay** opens the Razorpay test checkout once the test keys are in `backend/.env`.
7. **Neha → Reports**: the last 30 days at Store A, with today's numbers live. Switch the language at the top of any app.

### Try it: what the agent does on its own

1. **Reset demo**, then open `#/live`.
2. **Auto-approve:** in Ravi's app, report **Brake pads** on Noah's job. No approval appears for Neha. The Audit log says *Auto-approved*, and Noah has an automatic text: still on time.
3. **Part arrives:** Neha → **Day plan** → *A part was checked in* → **It arrived: send it to the bay**. Ravi's phone pings *"Brake Pads delivered to Bay 1"*.
4. **Bad part:** on Ravi's job, under the green banner, tap **Damaged**. He gets the red warning, and the agent picks another store and texts Noah the new time.
5. **Reminders:** run Sarah's water pump to the point where Neha sends the text. Press **+15 min** by the shop clock: Sarah gets a reminder. Press it again: a call task appears in **Customers**. Tap **Approve** in Sarah's app and it closes.
6. **Tamil:** switch Ravi's or Sarah's app to **தமிழ்**. Everything, including names, switches.

### Try it: the guided story (`#/story`)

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
| `POST` | `/events` | `no_show`, `walk_in`, `part_late` (`delay_hours`), `part_arrived` or `part_wrong` (`problem`: `wrong` or `damaged`) *(Re-plan)* |
| `POST` | `/repair-orders/{id}/not-today` | The manager's choice for a car that doesn't fit today: `overtime` or `tomorrow` *(Trust)* |
| `POST` | `/tech/voice` | A voice clip (base64) or typed text → the parts it names, with the transcript and its English translation |
| `POST` | `/tech/report` | Log parts (and a note) for a job; the agent's pipeline runs |
| `POST` | `/tech/part-problem` | The technician reports the delivered part as `wrong` or `damaged` |
| `POST` | `/messages/preview` | The text in the customer's language, before the manager sends it |
| `POST` | `/me/approve-repair` | The customer approves the extra repair in the app |
| `POST` | `/translate` · `GET /names` | English lines and people's names in the app language |
| `POST` | `/demo/advance` | Move the demo shop clock ahead and run any reminders that are due |
| `GET` | `/manager/inbox` · `POST /manager/approvals/{id}/decide` | What the agent may not do alone, and the manager's decision |
| `GET` | `/manager/reports` | 7, 14 or 30 days at the store: stock-outs, top parts, borrowing, who approved, escalations |
| `POST` | `/me/chat` | The customer's assistant; `lang` = `en`, `hi`, `kn` or `ta` |

The full contracts, including the Stall and Option hand-over objects, are in [docs/04-api-contracts.md](docs/04-api-contracts.md).

## Technology

| Component | Technology |
|-----------|------------|
| Backend | Python, FastAPI, SQLAlchemy |
| Database | PostgreSQL (SQLite for tests) |
| AI | LLM with tool calling (Gemini or OpenAI), keyword fallback |
| Indian languages | Sarvam: speech-to-text (`saaras`), translation (`mayura`), transliteration of names |
| Optimisation | Google OR-Tools CP-SAT |
| Events | Redis Streams |
| Scheduling | APScheduler (night-before check at 7 PM, approval reminders every 30 seconds) |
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
│   ├── source/            options, cost scoring, stock locks, sources to avoid
│   ├── replan/            OR-Tools scheduler, events, what changed and why
│   ├── trust/             approval gate, audit, texts, translation, automatic texts, reminders, queue
│   ├── workflow/          role apps' API, agent pipeline and auto-approve rules, voice, chat assistant
│   ├── customer/          customer texts and their translations
│   └── tests/
├── frontend/
│   └── src/               screens (Stuck, Found, Moving, Trust), role apps (technician, manager, customer), translations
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
- Moving idle stock between stores before it is needed (a part sitting unused at Store C that Store A keeps running out of)
- A deposit or pre-authorisation for expensive special-order parts, taken in the customer app
- Demand forecasting across the dealer group
- Service performance analytics for managers

## Documentation

Everything else is in [`docs/`](docs/README.md): architecture and data diagrams, the API contracts, the technical design specification, the UI guide, the setup runbook, the test plan, the demo script and the decision log.

---

*Missing Piece: making every service bay count.*
