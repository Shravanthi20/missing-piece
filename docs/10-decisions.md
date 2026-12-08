# 10 · Decisions

Short architecture decision records. Add one whenever a choice would surprise a new teammate.

## ADR-1 · Maths decides, AI explains

**Decision:** every number (cost, rank, schedule) and every action comes from deterministic code. The LLM only reads notes, explains the winning option and drafts texts.
**Why:** a manager must be able to trust and repeat the answer; LLM arithmetic isn't reliable; judges and dealers will ask "what if the AI is wrong?"
**Consequence:** the system works with the AI switched off, which is also our fail-safe demo.

## ADR-2 · A 3-second AI budget with a keyword fallback

**Decision:** an AI call gets 3 seconds, temperature 0, and must report ≥ 60% confidence; otherwise keyword rules answer. The result always says who read it and why a fallback was used.
**Why:** a technician won't wait, and the AI can be down.
**Note:** the call runs on a shared worker pool so the request stops waiting at the deadline. An earlier version waited for the slow call to finish when leaving the `ThreadPoolExecutor` block, which broke the budget.

## ADR-3 · Soft hold when spotting, hard reserve after Approve

**Decision:** Spot only records held parts on the stall. Source's `reserve()` changes `stock` after Approve.
**Why:** "Nothing changes in the database before Approve" is a promise to the manager.

## ADR-4 · One open stall per repair order

**Decision:** a second note on the same RO updates the open stall.
**Why:** techs add notes; the manager should see one alert per stuck car, not a stack.

## ADR-5 · Row locks plus unique order keys

**Decision:** `SELECT … FOR UPDATE` on the stock row and `order_key UNIQUE` with `ON CONFLICT DO NOTHING`.
**Why:** two bays or two stores can race for the last part; a double tap or retry must never order twice. Either guard alone leaves a gap.

## ADR-6 · OR-Tools CP-SAT for re-planning

**Decision:** CP-SAT on 15-minute slots with a 5-second limit.
**Why:** skills, shifts, no-overlap and part-arrival rules are hard constraints; a greedy heuristic breaks them in edge cases. 40 slots × a dozen jobs solves quickly.

## ADR-7 · Polling every 3 seconds instead of websockets

**Decision:** the UI polls `GET /stalls` and `GET /board` every 3 s.
**Why:** the build plan asks for it; it's simpler, survives backend restarts, and 3 s is fast enough for a bay manager.
**Later:** kept as the backup under ADR-15's live signal.

## ADR-8 · Demo VINs cached in `vehicles`

**Decision:** seed the demo VINs so `decode_vin()` never needs the network during the demo; NHTSA is used for anything new and the result is cached.
**Why:** venue Wi-Fi is unreliable. An undecodable VIN means "needs a person", never a crash.

## ADR-9 · Additive column migration instead of a migration tool

**Decision:** `database.ensure_columns()` adds the few new columns at start-up; anything bigger means reseeding.
**Why:** an 8-day prototype with seed data. Revisit with Alembic if it goes further.

## ADR-10 · A runtime AI switch and a demo reset endpoint

**Decision:** `POST /system/llm` flips the AI on or off live; `POST /demo/reset` reseeds, only when `DEMO_MODE=true`.
**Why:** showing the fail-safe live is more convincing than describing it, and every rehearsal must start from the same state.

## ADR-11 · The winning source is chosen by its day, then by cost

**Decision:** every source with a known delivery time that is safe to lend gets a real CP-SAT re-plan, and #1 is the one with the fewest missed promises, then fewest cars not ready today, then fewest minutes late, then the lowest total cost. Unknown delivery times and unsafe lends stay below, by cost. The days are saved on the options with a fingerprint of what they depend on, so *Why not* reuses them.
**Why:** ranking by the cost formula alone could recommend a source whose real day misses more promises than a dearer one. Trying every source with the same solver gives the best source and schedule together for a single missing part. With several parts, each is compared with the others held at their best until the choice settles.

## ADR-12 · An independent checker after every solve

**Decision:** `replan/validate.py` re-checks every solver plan without reusing the solver's constraint code. Violations are logged and audited as `plan_check_failed`, and the plan carries `checked` and `violations`; the plan itself is not changed.
**Why:** a second, simpler implementation of the rules catches modelling mistakes the solver would faithfully reproduce, at under a millisecond per plan.

## ADR-13 · A guard on everything the AI reads and writes

**Decision:** `ai_guard.py` refuses notes that try to instruct the model (or carry links, code, hidden characters, or are too long) before they are sent, redacts phone numbers, emails and VINs from every prompt, and throws away answers that name a part the note doesn't support or another repair order. Gemini moved to the `google-genai` SDK.
**Why:** a technician note or customer message is data, never an instruction. Refused notes cost nothing: the keyword rules read them. Speech audio and Sarvam Translate's customer texts are not redacted, because they can't be or must arrive whole.

## ADR-14 · A shared hosted demo, guarded instead of split per visitor

**Decision:** one demo day for all visitors, with a presenter lock during the walkthrough, an optional presenter token (`DEMO_ADMIN_TOKEN`) for demo controls, and an optional idle auto-reset. Hosting is Vercel (web app) plus a Render free web service (API) with SQLite.
**Why:** the tables, shop clock, scheduled jobs and caches are shared and keyed by store; a separate day per visitor would touch most of the backend and multiply memory on a 512 MB server. Free Postgres options expire (Render, 30 days) or would run out of compute hours with the 30-second reminder job (Neon).

## ADR-15 · A live "something changed" signal on top of polling

**Decision:** every database commit that changed a row bumps a version number (SQLAlchemy session events), and `GET /stream` pushes it to open screens as Server-Sent Events. A screen that polls refreshes as soon as the number changes, at most once every 0.7 s. Polling stays exactly as it was. One stream per browser tab: the Live view's frames share their top window's stream. A stream ends after 30 seconds and the browser reconnects in 1.
**Why:** on a hosted server each poll is a round trip, so a change could take several seconds to show on another screen. The signal makes it near instant without touching the agent's logic. Server-Sent Events instead of WebSockets: one-way is all that's needed, it is plain HTTP through any proxy, and the browser reconnects by itself. Keeping polling means a dropped stream, a buffering proxy or a restart costs nothing new. One stream per tab, because over HTTP/1.1 a browser opens at most 6 connections to a server; a stream per frame would starve the apps' own requests. Streams end on their own so a server restart never waits on open connections.
**Limit:** the signal covers commits made in the web process. With `REDIS_URL` set, re-plans saved by a separate queue worker reach the screens through polling.

## ADR-16 · Where a waiting car stands is worked out after the plan, not inside it

**Decision:** the CP-SAT planner keeps deciding when each job runs and in which bay. A separate step (`replan/spots.py`) then hands the free bays to waiting cars: a waiting car keeps a free bay, and when a bay is needed with none free, the car least likely to be worked on today goes out to the waiting area (planned work, then work that doesn't fit today, then a pending decision, then no delivery time, then no source). A person can send a car out early: "Not today", a loaner, or "I'll get the part myself" after `BAY_HOLD_HOURS`. Each move is a card for the car's technician and a line for the manager.
**Why:** putting bay holds into the solver would trade a waiting car's comfort against other customers' start times; any weight high enough to matter would delay real work to avoid moving a parked car. Handing out only the plan's gaps means holding a car never delays anyone, and the "least likely today" order is a plain rule a manager can check.
**Limit:** a car is moved when the plan needs its bay, on the next re-plan or within 30 seconds (the background check), with a 15-minute look-ahead; there is no physical yard layout or yard capacity.

## ADR-17 · A car at home is booked back in by its customer, from free time, not put on today's plan

**Decision:** when a part nobody had arrives and the car went home ("Send home", or the customer tapped Take it home), the part is set aside for the car and the car stays off the plan. `source/rebook.py` offers the customer the next `REBOOK_SLOTS` times when a technician with the job's skills and a bay are both free for the whole job (today from `REBOOK_LEAD_MINUTES` on, then the first morning and afternoon times of later days); her tap books the car and re-plans today. No pick after `REBOOK_CALL_HOURS` brings a call task; she's reminded once a shop day; `RETURN_WARN_DAYS` before the supplier's return window (`Supplier.return_days`, else `PART_RETURN_DAYS`) the manager chooses: return the part, or shelve it.
The part joins her bill only once the technician ticks it fitted on the return visit, not when it arrives (`workflow/billing.py`).
**Why:** before this, the part arriving put the job on today's plan as if the car were in a bay, so the plan held a bay for a car that wasn't there. Letting the customer pick from real free time avoids a phone round, and the return-window question stops a dealer being left with a special-order part the supplier won't take back.
**Limit:** later days' free time is read from their bookings, not solved; a later day is planned properly when it comes. A shelved part is set aside again only if it's still on the shelf when she books.

## ADR-18 · Supplier reliability and rush delivery change the numbers the ranking already uses

**Decision:** every delivery is recorded (`models.Delivery`: promised, arrived, damaged or wrong). `source/reliability.py` adds a supplier's average lateness to its quoted time when it was on time less than `RELIABILITY_ON_TIME_MIN` of the last `RELIABILITY_DAYS` (with `RELIABILITY_MIN_DELIVERIES` or more), and adds `problem rate × hours × idle-bay cost` to its total. A supplier's rush delivery (`rush_eta_hours`, `rush_fee`) is its own option, kept only when its total, fee included, is below the standard delivery's.
**Why:** both are ways of getting the same part sooner or more surely, and the ranking already prices time in idle-bay money and is re-checked by the day each source gives. Feeding them in as an adjusted arrival time and a cost keeps one ranking rule instead of adding special cases, and every adjustment is a sentence on the option.
**Limit:** sister stores are recorded but not marked down (their courier is the group's own). The seeded history is made up; the rules are only as good as the receiving data behind them.

## ADR-19 · The walkthrough tells one day as a story, in four acts and at most 30 steps

**Decision:** **Watch the automation** plays one day at Store A in four acts. In Act 1, Sarah's pump is found and people decide. In Act 2, a walk-in at lunch brings rush delivery, an unreliable supplier, a no-show and a late van. In Act 3, the agent acts alone on Noah, nobody has Olivia's part and a delivery is damaged. In Act 4, Olivia books herself back in, the supplier record is shown, tomorrow is checked tonight and the day ends in numbers. Every step acts through a person's own app or a real event (`/events`, `/tech/report`, `/demo/booked-check`), and its caption is built from what that run actually did. The seed has one part nobody has (`SUB-WP-2021`, the Outback's water pump), so the no-source path is played live, not only in tests.
**Why:** the problem statement is about *what happens when the part isn't there*, and its hard cases are not the happy path: no source at all, a late or damaged delivery, a car that has to go home, a day that keeps changing. Each step is a scene, so one story shows them together instead of one feature at a time, and the presenter can still stop at any step.
**Limit:** 30 steps is the ceiling for a talk; cases left out of the walkthrough (AI off, hand-over, offline, unclaimed parts) stay in **How to Use** and the tests.
