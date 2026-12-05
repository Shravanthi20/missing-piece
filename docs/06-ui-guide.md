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

## Files

| File | Purpose |
|------|---------|
| `frontend/src/App.jsx` | Shell: rail, stepper, clock, AI switch, toasts |
| `frontend/src/api.js` | API calls and formatters |
| `frontend/src/hooks.js` | `usePolling`, `useNow` |
| `frontend/src/components/Icons.jsx` | Inline SVG icons |
| `frontend/src/screens/*.jsx` | The three screens |
| `frontend/src/styles.css` | Design tokens and all styles |
