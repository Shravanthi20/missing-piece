# 1 · Problem and solution

## The problem: one missing part freezes a bay for the morning

| Fact | Source |
|------|--------|
| 50.5% of a dealership's gross profit comes from service and parts | NADA data via Mercer Capital |
| In the US, one bay earns $1,000+ a day, about **$125 for every idle hour** (the demo uses ₹3,125 an hour) | MOTOR (2025, 2026) |
| Customers leave mainly over long, unexpected waits, not quality | Cox Automotive via Hireology |

### One morning at a dealership service centre

```mermaid
flowchart LR
    A["10:00 AM<br/>Sarah's SUV enters Bay 3<br/>for a routine brake job"] --> B["10:18 AM<br/>Ravi finds a leaking water pump<br/>None in stock"]
    B --> C["10:20 AM to 1:00 PM<br/>Bay 3 frozen, Ravi waits<br/>Advisor phones suppliers<br/>Sarah hears nothing"]
    style C fill:#fdeced,stroke:#e0383e
```

**The gap:** dealer software can flag a missing part, but finding it, weighing cost against delay and re-planning the bays is still done by phone.

> "We'll go to order a component… and suddenly they're out of stock." (BJ Tansey, Euro Clinic repair shop, 2026)

## The solution: Spot it. Source it. Re-plan it.

```mermaid
flowchart LR
    A["Tech note<br/>'Water pump leaking'"] --> S1
    subgraph S1 [01 · SPOT]
      direction TB
      s1a[Read the note] --> s1b[Match parts to the VIN] --> s1c[Check stock: held vs missing]
    end
    S1 -->|Stall| S2
    subgraph S2 [02 · SOURCE]
      direction TB
      s2a[Sister stores, suppliers,<br/>approved alternatives] --> s2b[Rank by total cost of delay]
    end
    S2 -->|Ranked options| M{{Manager taps Approve}}
    M --> S3
    subgraph S3 [03 · RE-PLAN]
      direction TB
      s3a[Order the part] --> s3b[Move waiting work into the free bay] --> s3c[Text the customer a new time]
    end
```

| Stage | What it does |
|-------|--------------|
| **Spot** | Every night, checks tomorrow's bookings against stock. By day, reads tech notes and flags a stuck job in seconds. |
| **Source** | Searches sister stores, outside suppliers and approved alternatives, all matched to the car's VIN, and ranks them by the **total cost of delay**, not the sticker price. |
| **Re-plan** | Keeps the booked work going while the found repair waits for its part, and drafts an honest new time for the manager to send to the customer. Also fills no-show gaps and slots in walk-ins. |

## How a fix is ranked: the water pump example

```
Total cost = part + delivery + (idle bay hours × ₹3,125) + customer wait cost
```

| Option | Part + delivery | Idle bay | Customer wait | **Total** |
|--------|---------------:|---------:|--------------:|----------:|
| 1. Sister store, 1 hr | ₹5,250 | ₹3,125 | ₹0 | **₹8,375** |
| 2. Supplier A, 4 hrs | ₹4,500 | ₹12,500 | ₹1,250 loaner | **₹18,250** |

Supplier A's part is ₹750 cheaper, but the sister store saves **₹9,875** once the idle bay is counted.
*Prices are illustrative, in rupees like the bill: ₹3,125 an hour = about ₹25,000 a bay-day ÷ 8 hours.*

## A human stays in charge

Nothing happens until the manager taps **Approve**. No part is ordered, no job is moved and no text is sent without that tap. Every decision is logged with its reason.

## Edge cases we handle

| Case | How |
|------|-----|
| Only some parts missing | Parts in stock are held; only the missing ones are sourced |
| Wrong part for the car | Every part is matched to the VIN: make, model, year range and engine |
| Two orders at once | Stock row locks plus unique order keys stop double orders |
| Missing or late data | An unknown delivery time is flagged "call to confirm", never guessed; a late part triggers a re-plan |
| AI is down | The maths still ranks and re-plans; notes fall back to keyword rules |

## What a dealer earns back (illustrative)

3 stores × 2 stalled repairs a day × about 3 wasted bay-hours each. Missing Piece wins back 60% of that time:

```
3.6 h a day × ₹3,125 × 26 days × 3 stores = ₹8,77,500 a month
```

- **Dealer:** ₹8,77,500 more service revenue a month, or ₹4,38,750 even at half the stalls
- **Technicians:** about 280 hours a month of real work instead of waiting
- **Customers:** their car back the same day, with an honest text if plans change

These are projections. The [50-scenario test](08-testing-and-validation.md#the-50-scenario-test) replaces them with measured numbers.
