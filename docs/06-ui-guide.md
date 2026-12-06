# 6 · UI guide

The manager app is designed to sit inside Tekion's T1 Pro as a panel: a dark navigation rail, a calm light workspace, and red only where money is being lost.

**Stuck. Found. Moving.** One screen per stage, joined by a stepper at the top: Spot → Source → Re-plan → Approve.

## Layout

```
┌────────────┬──────────────────────────────────────────────────────────┐
│ ◆ Missing  │ (1) Spot ── (2) Source ── (3) Re-plan ── (4) Approve  ● Live 10:32│
│   Piece    ├──────────────────────────────────────────────────────────┤
│ Store A    │ SCREEN 1 · SPOT                                        │
│            │ Stuck                                                    │
│ WORKFLOW   │ ┌KPI┐┌KPI┐┌KPI┐┌KPI┐┌KPI┐                                  │
│ ▲ Stuck  2 │ ┌ Bay board ─────────────────────────────────────────┐   │
│ ⌕ Found    │ │ Bay 1  │ Bay 2  │ Bay 3 BLOCKED │ Bay 4 │          │   │
│ ▦ Moving   │ └────────────────────────────────────────────────────┘   │
│ TRUST      │ ┌ Stall card ──────────────────┐ ┌ Tech note ──────┐     │
│ ⛨ Audit    │ │ ● BAY STALLED · Idle 03:12   │ │ presets, RO, note│     │
│            │ │ Bay 3 is stuck: pump missing │ └─────────────────┘     │
│ [AI ◐]     │ │ note │ how it was read       │ ┌ Night-before ───┐     │
│ Reset demo │ │ parts table                  │ │ warnings        │     │
│            │ └──────────────────────────────┘ └─────────────────┘     │
└────────────┴──────────────────────────────────────────────────────────┘
```

## Screen 1 · Stuck

| Element | What it shows | Data |
|---------|---------------|------|
| KPI strip | Bays blocked, idle bay cost so far (ticks every second at ₹3,125/hour per stall), parts missing, parts held, early warnings | `/stalls`, `/board`, `/system/status` |
| Bay board | Each bay's car, job, customer, tech and due time; red and gently pulsing when blocked | `/board` (3 s) |
| Stall card | Red band: RO, flagged time, live idle timer and dollars lost. Headline: "Bay 3 is stuck: water pump missing". Customer, car, VIN, job, tech, promised time | `/stalls` (3 s) |
| How it was read | Read by AI / keyword rules / not recognised, the part found, confidence bar with the 60% line, matched phrase, response time, the fallback reason | `POST /notes` response |
| Parts table | Part name, VIN-matched part number, why it's needed ("Tech note" or the job), **0 in stock** / **In stock · held (n)** | stall `parts_detail` |
| Footer | "Nothing is ordered until the manager approves", Dismiss, **Find the fix →** (disabled when nothing is missing) | |
| Tech note | The four test notes as one-tap presets, RO picker with the car and VIN, note box, Post note | `/repair-orders` |
| Night-before check | Run now; one row per booking that is missing a part | `POST /checks/night` |

Amber instead of red means **needs a person to check**: the note named no part the agent recognises.

## Screen 2 · Found (Source shell)

Left: the live Stall hand-over (summary + JSON). Right: the total-cost formula with "Idle bay hours × ₹3,125" highlighted, and what Source adds. Source replaces the right side with ranked option cards and the Approve button.

## Screen 3 · Moving (Re-plan shell)

A per-bay timeline for today (8 AM – 6 PM) drawn from live ROs, coloured by job type; a stalled job is striped red. Re-plan swaps in the CP-SAT plan and the new pickup time.

## Sidebar controls

- **AI switch:** shows "AI on · Gemini", "AI off · keyword rules" or "AI not configured". Tapping it calls `POST /system/llm`, which is the live demo of fail-safe mode.
- **Reset demo data:** reseeds everything (`POST /demo/reset`), so every rehearsal starts the same way.

## Design system

| Token | Value | Use |
|-------|-------|-----|
| `--side` | `#0b1222` | Navigation rail |
| `--bg` / `--surface` | `#f3f5fa` / `#ffffff` | Workspace / cards |
| `--accent` | `#3b6cff` | Primary actions, current step, "working" bays |
| `--red` | `#e0383e` | Blocked bay, missing part, money lost |
| `--amber` | `#e08a00` | Needs review, early warnings, booked bays |
| `--green` | `#14995a` | Held parts, healthy states |
| `--violet` | `#7a4cff` | Anything the AI did |
| Type | Inter 400–800; JetBrains Mono for VINs and part numbers | |
| Radius | 14px cards, 10px controls, pills fully rounded | |

## Rules we follow

1. **Red means money.** Only blocked bays, missing parts and the idle cost are red.
2. **Show the reason.** Every AI output shows how it was read and how sure it was. A fallback says why.
3. **Say what won't happen.** Every action area says nothing is ordered until Approve.
4. **Live, not mocked.** Every screen reads the API, refreshing every 3–5 seconds. Shells for Found and Moving show real data, labelled with what's coming.
5. **Works on a phone.** The rail becomes a top bar below 860px; nothing scrolls sideways at 375px.
6. **Respects reduced motion.** Pulses and fades switch off with `prefers-reduced-motion`.

## The role apps: built to feel like real apps

The technician, manager and customer apps (`#/tech`, `#/manager`, `#/c`, all three on `#/live`) follow these on top of the rules above.

| Piece | What it is | Driven by |
|-------|------------|-----------|
| Phone status bar | The shop's demo time, signal and battery on both phone frames | `/system/status` (shop clock offset) |
| Banners | Slide down inside the phone with a chime and a short vibration (after the first tap): part on its way, delivered, wrong or damaged, plan changed, new texts | The jobs, notices and car the apps already poll; the first load is the starting point, not news |
| Technician tabs | **Jobs** (with *My bay*: the car from above and its parts as a checklist), **Parts**, **Messages**, each with a count | `/tech/jobs`, `/tech/notices` |
| Voice | A waveform that follows the microphone while recording, then the *I heard* card with each part popping in | The browser's audio analyser; `/tech/voice` |
| Manager frame | Icon rail, store switcher, bell with an unread count, toasts | `/manager/inbox`, `/manager/customers`, `/sourcing`, `/schedule` |
| Service floor | Cars in bays, queues, *Waiting on part*, *Ready for pickup*; moves one car at a time on a re-plan with an outline left behind; a puzzle piece snaps on when a part reaches the car | `/schedule` and `/manager/customers` with the shop clock |
| Customer tracker | *Part found → On the way → At your car → Being fitted*; the van sits where the real ETA puts it | `/me/car` (`arrives_at`, `eta_hours`) |
| Receipt | A tick and the receipt when the bill turns paid | `/me/car` `bill.paid` |
| Reports | Three count-up tiles with a sparkline of the days shown | `/manager/reports` `daily` |
| Director bar (`#/live` only) | Part late, part arrived, wrong or damaged, walk-in, no-show, +15 min, sample notes, Watch the automation | Sends `/events`, `/demo/advance`, `/notes` like the real systems would |

- **Every animation comes from real state.** The floor moves because the plan changed, the van moves because of the real ETA, the replay acts through the same API the apps use. Nothing is a scripted video.
- **Colour is for status.** Working green, waiting on a part red, needs an answer amber, ready teal. The blue gradient (`#087aff` → `#01b3ff`) is only for the brand and the AI at work (the floor's change line, the tracker, the voice being read).
- **Timing.** 150 ms for controls, 300 ms for panels and the drawer, about 700 ms for each move on the floor, spring easing. With `prefers-reduced-motion` the floor jumps straight to the new places and animations switch off.
- **Empty states** use the finished-puzzle drawing: *All parts in place*.
- The phone frames are never resized; the status bar sits inside the same frame.

## Files

| File | Purpose |
|------|---------|
| `frontend/src/App.jsx` | Shell: rail, stepper, clock, AI switch, toasts |
| `frontend/src/api.js` | API calls and formatters |
| `frontend/src/hooks.js` | `usePolling`, `useNow` |
| `frontend/src/components/Icons.jsx` | Inline SVG icons |
| `frontend/src/screens/*.jsx` | The three screens |
| `frontend/src/styles.css` | Design tokens and all styles |
| `frontend/src/components/Art.jsx` | Puzzle-piece logo, top-down and side-view cars, part icons, *All parts in place* |
| `frontend/src/components/Phone.jsx` | Phone status bar, frame and slide-down banners, the shop clock |
| `frontend/src/screens/ServiceFloor.jsx` | The service floor and its car drawer |
| `frontend/src/roles/Director.jsx` | The Live view's Director bar |
| `frontend/src/roles/ManagerChrome.jsx` | Manager rail, store switcher, bell, toasts and the feed behind them |
| `frontend/src/roles/CustomerTracker.jsx` | The customer's part tracker and payment receipt |
| `frontend/src/roles/TechBay.jsx` | The technician's bay display on a tablet, and the one part-state look (colours, fit tick) shared with the phone |
| `frontend/src/roles/ui.css` | Styles and timing for all of the above |
