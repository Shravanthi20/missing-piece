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

