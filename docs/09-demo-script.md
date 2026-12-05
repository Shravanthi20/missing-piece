# 9 · Demo script (2 minutes)

**Story:** Sarah's SUV, RO #4521, Bay 3. Ravi finds a leaking water pump at 10:18. None in stock.
**Rule:** rehearse until it runs the same way every time; keep a recorded backup of the full run.

## Before you start

1. Backend and frontend running; browser at http://localhost:5173, full screen
2. Tap **Reset demo data**
3. AI switch: **on** if you have a key, otherwise leave it showing "keyword rules"

## Run of show

| Time | Say | Do |
|------|-----|----|
| 0:00 | "One missing part freezes a bay worth ₹3,125 an hour. Today that's found and fixed by phone, all morning." | Stuck screen. Point at the bay board: Bay 3, Sarah's brake job, **working** |
| 0:15 | "Ravi opens the brakes and finds a leaking water pump. He types what he'd type anyway." | Tap **Ravi's note** → **Post note** |
| 0:25 | "In a few milliseconds Missing Piece reads the note, matches every part to Sarah's exact car by VIN, and checks stock." | Bay 3 turns red. Toast: "flagged in N ms" |
| 0:40 | "The water pump: zero in stock. But the pads and rotors are here, so they're held, not re-ordered. And the clock is running: that's real money." | Point at the parts table, then at the idle cost ticking |
| 0:55 | "What if the AI is down? Ravi misspells it too." | Toggle the AI **off**. Tap **Misspelt** → Post note. It still reads "water pump" via keyword rules |
| 1:10 | "And it plans ahead: every night it checks tomorrow's bookings." | **Run check now**: three early warnings |
| 1:20 | "Now the fix." | **Find the fix →** Found screen: the hand-over and the total-cost formula |
| 1:35 | *(with Source, Re-plan and Trust merged)* "The sister store wins at ₹8,375 against ₹18,250 because the idle bay counts. One tap." | **Approve** |
| 1:45 | "Sarah's brakes carry on right now. Only the pump waits for its part, then runs straight after. She's ready at 2:15. Here's the text to Sarah: I read it, then I send it. Every step is logged." | The text opens after Approve: read it, press **Send text**, then the Moving screen and the audit log |
| 1:55 | "Maths decides. AI explains. The manager approves." | End |

## If something breaks

| Problem | Recovery |
|---------|----------|
| API offline banner | Restart `uvicorn`; the screen recovers by itself within 3 s |
| Wi-Fi gone | Nothing in Spot needs the internet: demo VINs are cached, the keyword rules are local |
| LLM slow | The 3-second budget keeps the demo moving; say "and that's the fail-safe" |
| Wrong state | **Reset demo data** and start from 0:15 |
| Anything else | Play the backup video |
