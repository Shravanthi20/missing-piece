<div align="center">

# Missing Piece

### No service bay should sit idle waiting for a part.

An AI agent for dealership service departments. It **spots** a stalled repair the moment a technician says it, **sources** the right part across sister stores and suppliers, and **re-plans** every bay so the customer still gets their car on time.

[![checks](https://github.com/Shravanthi20/missing-piece/actions/workflows/checks.yml/badge.svg)](https://github.com/Shravanthi20/missing-piece/actions/workflows/checks.yml)
![Tests](https://img.shields.io/badge/tests-382%20(377%20without%20PostgreSQL)-2ea44f)
![Languages](https://img.shields.io/badge/languages-English%20·%20हिन्दी%20·%20ಕನ್ನಡ%20·%20தமிழ்-4f8cff)
![FastAPI](https://img.shields.io/badge/backend-FastAPI-009688)
![React](https://img.shields.io/badge/frontend-React%20%2B%20Vite-61dafb)
![OR-Tools](https://img.shields.io/badge/planning-OR--Tools%20CP--SAT-f4b400)
![PWA](https://img.shields.io/badge/apps-installable%20PWA-8b5cf6)

**TEK-QUBIT: Women of Impact 2026** · Theme 1: AI & Automation · Use case: Service Parts Shortage Resolver Agent<br/>
Team **ImaginAI**: Shravanthi S · Saravana Priyaa C R · Amrita Vishwa Vidyapeetham

<table>
<tr>
<td align="center" width="50%">
<a href="https://www.youtube.com/watch?v=EWvr8IELXnU"><img src="https://img.youtube.com/vi/EWvr8IELXnU/hqdefault.jpg" alt="Missing Piece promo video" width="100%"/></a><br/>
<b><a href="https://www.youtube.com/watch?v=EWvr8IELXnU">Promo video</a></b><br/>
The problem and the product in a minute
</td>
<td align="center" width="50%">
<a href="https://www.youtube.com/watch?v=Cigv3nSoJz8"><img src="https://img.youtube.com/vi/Cigv3nSoJz8/hqdefault.jpg" alt="Missing Piece feature walkthrough" width="100%"/></a><br/>
<b><a href="https://www.youtube.com/watch?v=Cigv3nSoJz8">Feature walkthrough</a></b><br/>
Every feature, screen by screen
</td>
</tr>
</table>

**Try it live:** [missing-piece-rho.vercel.app](https://missing-piece-rho.vercel.app)

</div>

<table>
<tr>
<td align="center" width="25%"><b>Spot</b><br/>a stuck job in seconds,<br/>by note or by voice</td>
<td align="center" width="25%"><b>Source</b><br/>the best part across stores,<br/>ranked by the cost of delay</td>
<td align="center" width="25%"><b>Re-plan</b><br/>the bays, so nobody<br/>waits on one part</td>
<td align="center" width="25%"><b>Follow through</b><br/>texts, reminders, deliveries<br/>and bad parts, handled</td>
</tr>
</table>

> **₹750 cheaper is ₹9,875 dearer.** The cheapest part leaves a bay idle for three more hours. Missing Piece ranks by the cheapest *fix*, re-plans the day for every option, and tells you in one sentence why each loser lost. Comparing every source's day for Sarah's pump takes about 100–180 ms on a laptop; across the 200-stall run it averaged 3.5 s a stall.

---

## Contents

**The pitch**
- [What makes it different](#what-makes-it-different)
- [Screenshots](#screenshots): the whole day in 12 screens
- [A morning at Store A](#a-morning-at-store-a): the whole product in one stuck water pump
- [Feature tour](#feature-tour): [technician](#for-the-technician) · [service manager](#for-the-service-manager) · [customer](#for-the-customer) · [the agent](#behind-the-scenes-the-agent) · [presenting](#for-presenting-and-judging)
- [Hard questions, and where the app answers them](#hard-questions-and-where-the-app-answers-them)

**How it works**
- [The problem](#the-problem)
- [Spot it. Source it. Re-plan it.](#spot-it-source-it-re-plan-it)
- [How a fix is ranked](#how-a-fix-is-ranked) · [Why not the other sources](#why-not-the-other-sources) · [Lending risk for sister stores](#lending-risk-for-sister-stores)
- [A human decides whenever someone's time or money is at stake](#a-human-decides-whenever-someones-time-or-money-is-at-stake)
- [After the approval: following through](#after-the-approval-following-through)
- [Hand the job over](#a-technician-who-cant-carry-on-hand-the-job-over) · [Plan-change notices](#technicians-confirm-plan-changes) · [The service floor](#the-service-floor) · [Voice notes](#voice-notes)
- [The customer's own language](#in-the-customers-own-language) · [Offline](#when-the-customers-connection-drops) · [Installable apps and notifications](#installable-apps-and-phone-notifications)
- [Architecture](#architecture) · [Edge cases, handled](#edge-cases-handled) · [How it would plug into Tekion](#how-it-would-plug-into-tekion)

**Run it**
- [Quick start](#quick-start) · [Try it](#try-it) · [Tests and proof](#tests-and-proof)
- [What it's worth](#what-its-worth) · [Demo data](#demo-data) · [API](#api) · [Technology](#technology) · [Repository layout](#repository-layout)
- [What's built](#whats-built) · [Limits](#limits) · [Future scope](#future-scope) · [Documentation](#documentation)

---

## What makes it different

| | |
|---|---|
| **Acts alone only when nobody is affected** | Is anyone late? Is this new work? Is it another store's last unit? If the answer is yes, a person decides. |
| **Maths decides, AI explains** | Numbers come from VIN fitment, cost scoring and an OR-Tools plan. The AI reads notes and words the reasons. Switch the AI off and everything still works. |
| **Shows its working** | Every source that lost says why, from a real re-plan of the day. Lending risk comes from a model scored on held-out data. The ROI calculator shows the sum behind every number. |
| **Speaks everyone's language** | Technicians talk in Hindi, Kannada, Tamil or English. Customers get texts, chat and the whole app in their language, and a pickup time is never mistranslated. |
| **Doesn't stop at "approved"** | It chases a customer who hasn't answered, pings the technician when the part reaches the bay, and finds another part if the first one is wrong or damaged. |
| **Keeps the floor in the loop** | Every technician whose job moved sees *old bay and time → new* and presses **Got it**; the manager sees who hasn't. |

---

## Screenshots

The day in order, left to right (screens 2 to 11 come from the **Watch the automation** walkthrough). Click a screen to open it full size.

<table>
<tr>
<td align="center" width="33%"><a href="docs/screenshots/01-landing.jpg"><img src="docs/screenshots/01-landing.jpg" alt="Landing page" width="100%"/></a><br/><sub><b>1.</b> Landing page</sub></td>
<td align="center" width="33%"><a href="docs/screenshots/03-live-view-morning.jpg"><img src="docs/screenshots/03-live-view-morning.jpg" alt="Live view: three roles, one backend" width="100%"/></a><br/><sub><b>2.</b> Live view: three roles, one backend</sub></td>
<td align="center" width="33%"><a href="docs/screenshots/04-voice-report-hindi.jpg"><img src="docs/screenshots/04-voice-report-hindi.jpg" alt="Missing part reported by voice, in Hindi" width="100%"/></a><br/><sub><b>3.</b> Missing part reported by voice, in Hindi</sub></td>
</tr>
<tr>
<td align="center" width="33%"><a href="docs/screenshots/05-cheapest-fix-not-cheapest-part.jpg"><img src="docs/screenshots/05-cheapest-fix-not-cheapest-part.jpg" alt="Cheapest fix, not cheapest part" width="100%"/></a><br/><sub><b>4.</b> Cheapest fix, not cheapest part</sub></td>
<td align="center" width="33%"><a href="docs/screenshots/06-sister-store-lends-last-unit.jpg"><img src="docs/screenshots/06-sister-store-lends-last-unit.jpg" alt="Sister store asked for its last unit" width="100%"/></a><br/><sub><b>5.</b> Sister store asked for its last unit</sub></td>
<td align="center" width="33%"><a href="docs/screenshots/07-manager-approves.jpg"><img src="docs/screenshots/07-manager-approves.jpg" alt="Manager approves, seeing the knock-on" width="100%"/></a><br/><sub><b>6.</b> Manager approves, seeing the knock-on</sub></td>
</tr>
<tr>
<td align="center" width="33%"><a href="docs/screenshots/09-text-in-tamil.jpg"><img src="docs/screenshots/09-text-in-tamil.jpg" alt="Customer text in English and Tamil" width="100%"/></a><br/><sub><b>7.</b> Customer text in English and Tamil</sub></td>
<td align="center" width="33%"><a href="docs/screenshots/10-customer-approves-on-phone.jpg"><img src="docs/screenshots/10-customer-approves-on-phone.jpg" alt="Customer approves on her phone" width="100%"/></a><br/><sub><b>8.</b> Customer approves on her phone</sub></td>
<td align="center" width="33%"><a href="docs/screenshots/12-agent-acts-alone.jpg"><img src="docs/screenshots/12-agent-acts-alone.jpg" alt="Agent acts alone when nobody is affected" width="100%"/></a><br/><sub><b>9.</b> Agent acts alone when nobody is affected</sub></td>
</tr>
<tr>
<td align="center" width="33%"><a href="docs/screenshots/13-damaged-part-replaced.jpg"><img src="docs/screenshots/13-damaged-part-replaced.jpg" alt="Damaged delivery caught" width="100%"/></a><br/><sub><b>10.</b> Damaged delivery caught</sub></td>
<td align="center" width="33%"><a href="docs/screenshots/14-end-of-day-summary.jpg"><img src="docs/screenshots/14-end-of-day-summary.jpg" alt="The day, from its event log" width="100%"/></a><br/><sub><b>11.</b> The day, from its event log</sub></td>
<td align="center" width="33%"><a href="docs/screenshots/18-proof-200-stalls.jpg"><img src="docs/screenshots/18-proof-200-stalls.jpg" alt="Proof on the same 200 stalls" width="100%"/></a><br/><sub><b>12.</b> Proof on the same 200 stalls</sub></td>
</tr>
</table>

---

## A morning at Store A

Sarah's 2021 RAV4 is in Bay 3 for a routine brake job (RO #4521), promised at 1:00 PM. Ravi finds a leaking water pump. None in stock.

<table>
<tr><th width="50%">Today, without Missing Piece</th><th width="50%">With Missing Piece</th></tr>
<tr>
<td valign="top">

**10:18** Ravi walks to the advisor's desk.<br/>
**10:20 – 1:00** Bay 3 is frozen. The advisor phones suppliers one by one. Ravi waits.<br/>
**~1:00** The first supplier with a pump is chosen because it's cheapest. It arrives in 4 hours.<br/>
**Afternoon** Sarah hears nothing until she calls to ask where her car is.<br/><br/>
*Cost of the cheap part: ₹18,250 once the idle bay and a loaner are counted.*

</td>
<td valign="top">

**10:18** Ravi taps the mic: *"वाटर पंप लीक हो रहा है"*. The **You said** card shows his words, the English, and **Water pump** to approve.<br/>
**Seconds later** Bay 3 is flagged: pump *0 in stock*, pads and rotors *in stock · held*.<br/>
**+100–180 ms** Every source is ranked and its day re-planned. **Store B, ₹8,375** wins. Under Supplier A: *"Customers would wait 2 hours longer, and it costs ₹9,875 more."*<br/>
**Store B has one pump left**, so Arjun, its manager, is asked first and sees his own risk: *"6% chance you run short before your next delivery."* **Send it.**<br/>
**Sarah would now be late**, so Neha decides: **Approve & ask Sarah**. The pump is *held*, not shipped.<br/>
**Sarah's phone** gets the text in Tamil with the honest new time. She taps **Approve**; the transfer ships.<br/>
**Meanwhile** Ravi carries on with the brakes, and any technician whose job moved gets *Your plan changed* → **Got it**.<br/>
**Pump checked in** → Ravi's phone: *"Water pump delivered to Bay 3. Ready to fit."*<br/>
**Pickup** Sarah pays in the app (Razorpay).

</td>
</tr>
</table>

What if Arjun says **Keep it here**? The request moves to the next usable source and says why: *"Store B kept its last water pump, so the plan now uses Supplier A."* What if Sarah says **Not now**, or never answers? See [following through](#after-the-approval-following-through). The [How to Use page](#for-presenting-and-judging) walks through every one of these branches.

---

## Feature tour

### For the technician

*Phone in the bay, or a tablet mounted beside it.* `#/tech/101`

| Feature | What it does |
|---|---|
| **Report by voice** | Speak in Hindi, Kannada, Tamil or English. A live waveform follows the voice while recording. The **I heard** card shows what was heard, in their words and in English, and each part pops in with its icon to approve or retry, plus **Approve all** and **Retry all**. [More](#voice-notes) |
| **Or pick the part** | **Report a missing part** lists only parts that fit this car's VIN. |
| **Every part's state** | Finding it → waiting for approval → held → on the way → delivered to the bay → on the shelf. |
| **My bay** | The car in the bay seen from above, coloured by status, with what it needs as a checklist. Tabs at the bottom: **Jobs**, **Parts** (every part across the jobs, one checklist) and **Messages**, each with a count. |
| **"Delivered to Bay 3"** | A banner slides down from the top of the phone, with a chime and a buzz, when a part is on its way, reaches the bay, or the plan changes. **Wrong part** or **Damaged** from the phone gets a red *Don't fit it* warning while the agent finds another. |
| **Your plan changed** | Old bay and time crossed out, new ones in bold, and why. **Got it** or **Got it, all 3**. [More](#technicians-confirm-plan-changes) |
| **Hand over** | One job or all of them, with a reason and a note. The next technician gets the job's whole history. **I'm back** when they return. [More](#a-technician-who-cant-carry-on-hand-the-job-over) |
| **Built for the bay** | Installable app, push notifications, a two-column tablet layout, 48 px buttons for gloved hands, the whole app in their language. |

### For the service manager

*At the desk: Neha runs Store A, Arjun runs Store B.* `#/manager/201`

| Section | What's in it |
|---|---|
| **Today** | What needs a decision, with a count. **Approve & ask Sarah**, **Approve & order**, or **Reject** → **Not today** / **I'll get the part myself**. Before the tap: *"This also moves Grace's pickup from 1:45 to 2:30 PM."* Then the **Service floor** (below), pickup times, **Awaited parts** (every part on its way, every part nobody has with a **Part is here** button, parts here for a car at home and whether she has booked, **Return it** / **Put it on the shelf** before a supplier's return window closes, what other stores still need, and cars someone still has to move), *Plan changes not seen yet* and *Jobs handed over today*. **Day plan** switches the floor to the bay timeline six hours ahead. |
| **Service floor** | One column per bay with a top-down car in it, coloured by status (working green, waiting on a part red, needs an answer amber, ready teal), its RO, and a ring for the time left before the promise. In front of each bay, the cars queued for it with their start times; below, *Waiting on part* and *Ready for pickup*. Tap a car for its jobs, part steps and latest arrival. [More](#the-service-floor) |
| **Bell and toasts** | A slim icon rail, a store switcher, and a bell that counts what happened: a new request, a customer asking for a person, a part sent by another store or checked in, a re-plan. Each also slides in as a toast. |
| **Customers** | Search by name, phone, RO, plate or car. Filter chips with counts (Needs your OK, Waiting on part, Late, Ready). A side panel with messages, approvals, parts and the bill. Texts are written in English and arrive in the customer's language; both versions are shown before **Send**. |
| **Parts** | The **Supplier record**: each supplier's on-time share, the hours added to its quoted times, and damaged or wrong deliveries. What to keep on the shelf: on the shelf vs suggested, a 30-day strip of stalls, stocking cost against idle-bay cost, *Why N?* for the formula, and an **Order** button. Plus tomorrow's bookings that are missing a part. |
| **Reports** | 7, 30 or 90 days against the period before: idle bay hours and money saved, promises kept, time to a plan, stalls by how they were solved, top parts, hand-overs by reason, the 200-stall proof, the **ROI calculator** and the *Full record* of every step by the agent or a person. |
| **Asked by another store** | When another store wants your last unit: **Send it** or **Keep it here**, with your own lending risk. |

### For the customer

*Sarah, on her phone, from a private link in her text.* `#/c/<code>`

| Feature | What it does |
|---|---|
| **Live tracking** | Status, ready time, and every update, without logging in (the link is a random code, never the RO number). New updates slide down as banners. |
| **Where's my part** | A delivery-style tracker: *Part found → On the way → At your car → Being fitted*. On the way, the van sits where the real ETA puts it, with minutes to go. |
| **Pick a time** | Her car went home to wait for a part, and the part is here: **Your water pump is here** with three times a technician and a bay are free (*Today 2:30 PM*, *Tomorrow 9:00 AM*, *Tomorrow 1:30 PM*). One tap books the car in. |
| **Answer on the message** | **Approve**, **Not now** (with an honest warning about the risk) or **Call me**, instead of "Reply YES". |
| **Chat assistant** | Answers "Why is it late?" in her language, and hands over to a person on **Talk to a person**. |
| **Her language** | Tamil, Hindi or Kannada for every button, text and even names (Ravi → ரவி). **Show English** any time. |
| **Works offline** | Shows the last confirmed update; what she taps is queued and sent when she's back online. |
| **Pay and collect** | The bill (including any goodwill discount or refund due), store pickup or home delivery, and Razorpay checkout. When the payment lands, a tick and a receipt. |
| **Notifications** | Install it as *My car* and get every text in the phone's notification bar. |

### Behind the scenes: the agent

| What it does on its own | What it never does on its own |
|---|---|
| Reads messy notes ("watr pump leakng") and voice, matches parts to the VIN, holds what's in stock | Guess a part the note doesn't name: it asks a person |
| Ranks every source by total cost of delay, re-plans the day per source, scores lending risk | Take another store's last unit without that store's manager |
| Approves alone when nothing changes for anyone (Noah's brake pads), and texts the customer from a safe template | Approve new work, a later pickup, or anything that moves another customer past their promise |
| Reminds a silent customer at 15 min, raises a call task at 30, releases the held part at 45 | Leave a stall with no next step: no source means five choices and a follow-up deadline |
| Learns each supplier's record from its own deliveries: adds a late supplier's lateness to its quoted time, and the cost of damaged or wrong parts to its total | Trust a supplier's quoted time just because it's the quote |
| Offers rush delivery when the idle bay it saves costs more than the fee | Pay for rush when it doesn't pay for itself |
| Books a car back in when its part arrives: offers free times, books the one she taps, raises a call task if she doesn't, and asks the manager before a part's return window closes | Plan a job for a car that's at home, or keep a part until the supplier won't take it back |
| Re-plans bays and technicians after every no-show, walk-in, late, wrong or damaged part | Move a job that's already under way |
| Checks tomorrow's bookings against stock every evening at 7 PM, and each booked job's parts again an hour before it starts | Text a pickup time that's still moving: it waits for it to settle |

### For presenting and judging

| Route | What it is |
|---|---|
| `#/` | **Landing page.** The pitch in motion: a bay board that loops *moving → stuck → found → re-planned*, an idle-bay meter, the four-step flow, a cost race (cheapest part vs cheapest fix), the features, the three apps in device frames and the judges' questions. All animation stops when the device asks for reduced motion. |
| `#/how` | **How to Use.** 27 walkthroughs in seven groups. Each has numbered steps tagged by *whose screen* (Ravi, Carlos, Neha, Arjun, Sarah, Guided story), *what you should see*, and links that open the right screen. It covers every branch: Store B sends or keeps its last unit, approve / reject / *I'll get it myself*, an unsafe lender, the agent approving alone, *Not now* and no answer, wrong, damaged or late parts with the overtime choice, a car at home booked back in, late suppliers and rush delivery, hand-over, plan changes, no-shows and walk-ins, voice, offline, languages, install, AI off, and Reports with ROI. |
| `#/live` | **All three roles side by side** on one backend: technician, manager (switch between Neha and Arjun) and customer, the phones with a status bar showing the demo time. The **Director** bar makes things happen at Store A: **Part late**, **Part arrived**, **Wrong / damaged**, **Walk-in**, **No-show**, **+15 min** on the shop clock, **Sample notes**, and **Watch the automation**. The same bar sits above the manager app opened on its own on a computer (`#/manager/201`), outside the app itself; **X** hides it. The technician and customer pages show only the phone or tablet, scaled to fill the window. **Expand** opens the manager full width; **Sound on/off** for the chimes. |
| `#/story` | **Guided story**: the single-screen walkthrough of Stuck → Found → Moving, with the AI switch and **Reset demo data**. |
| `#/signin` | **Sign in as someone** (no password in the demo), with **How to use**, **Guided story** and **Live demo** at the top. |

**Watch the automation** (on `#/live`) is a 30-step story of one day at Store A, told in four acts. Each act adds a harder case than the one before:

| Act | Steps | What happens | What it proves |
|---|---|---|---|
| **1 · Sarah, the hero** | 1–12 | Ravi reports Sarah's leaking water pump by voice in Hindi. The cheapest part is the dearest fix. Store B's manager is asked for his last pump. Neha sees the knock-on, the floor keeps working, Sarah is texted in Tamil, reminded and asked to approve. The pump arrives, is fitted, and she pays. | Detect, source across stores, re-plan the bay, and people decide where it matters |
| **2 · A walk-in at lunch** | 13–17 | Aarav walks in with a CR-V that won't charge, and there's no alternator on the shelf. **Rush delivery** is offered because the idle bay it saves pays for its fee, and **Supplier C** gets an extra hour because it is often late. Emma doesn't show up and her slot goes to the next car. Then Store B's van runs 2 hours late. | Rush and reliability decide the ranking; the day re-plans itself after no-shows and late vans |
| **3 · The afternoon** | 18–25 | The agent approves Noah's pads alone. Carlos finds Olivia's water pump leaking, and **no store or supplier has one**. Neha picks *Send home and rebook* from five choices, and Olivia is told the truth with no made-up date. She drives home after her brakes. Noah's pads arrive damaged and are caught before fitting. Aarav's car and Noah's car are finished. | Nothing has the part; a bad delivery; the agent acting alone only when it's on time |
| **4 · Closing the loops** | 26–30 | Olivia's pump arrives while her car is at home, so she gets three free times instead of a planned empty bay, and books one with a tap. The supplier record shows who is trusted less. Tonight's check finds tomorrow's cars missing a part. The day ends in numbers. | Booking a car back in, supplier reliability, the night-before check, and what it saved |

The presenter sets the pace:

- **Before step 1**, a check stops the walkthrough if `APP_URL` is on localhost or doesn't answer (a customer's link must open on their phone), or if the AI is switched off. Then the demo is reset to a clean 10:15 AM morning.
- **→** goes to the next step, **←** shows the one before, **P** pauses. At a *Live choice* (Neha's approval, Sarah's answer, overtime or tomorrow) tap the real button on the screen, or press → for the usual answer.
- **The shop clock is held** while it runs (*Clock paused* in the Director bar). Time moves only when a step moves it, so every run shows the same times however long you talk. Stop, Reset, the end card, or a closed tab let the clock run again.
- Each step checks what has already happened and does only what's missing, so a tap made by hand never breaks a later step.
- **The end card** counts this run from its own event log: missing parts found, a part nobody had, late vans, walk-ins and no-shows, damaged deliveries caught, decisions by the agent and by people, texts and reminders.

---

## Hard questions, and where the app answers them

| The question | The short answer | Where to see it |
|---|---|---|
| Why this source and not the others? | Each source's day is **re-planned for real** (the same OR-Tools solver, nothing saved). #1 is the source whose day keeps the most promises, then the cheapest; every loser gets one sentence: more promises missed, more waiting, unsafe to lend, or higher cost. | Found screen and the manager's request card: *Why not* under each source, with the pickup time that source would give. [More](#why-not-the-other-sources) |
| Isn't the cheapest part the best? | No: the total counts the idle bay and a loaner car. The ₹750-cheaper supplier costs ₹9,875 more. | Found screen: *How we got ₹8,375*. [More](#how-a-fix-is-ranked) |
| Won't borrowing just move the shortage to the sister store? | Each lend is scored for the lender's own risk of running short before its next delivery, by a demand model trained on two years of data. Above 1 in 5 it is flagged *unsafe to lend* and ranked below safe sources. A store's last unit always needs that store's manager. | Lending-risk chip on each sister store; the lender's manager sees the same risk when asked. [More](#lending-risk-for-sister-stores) |
| What if the AI is wrong, down or manipulated? | The AI only reads notes and words the explanation. Numbers come from the maths, and keyword rules take over if the AI is off. A note that tries to instruct the AI is never sent to it (23 of 23 misleading notes refused, 0 honest notes refused), phone numbers, emails and VINs are removed before anything leaves, and an answer naming a part the note doesn't support is thrown away. | Story → Demo → AI switch; *Why not AI* on the Stuck screen. [More](#keeping-the-ai-honest) |
| Who's accountable when the agent acts alone? | It acts alone only when nothing changes for any customer. Every step, by the agent or a person, is logged with its reason. | Reports → *Full record*. [More](#a-human-decides-whenever-someones-time-or-money-is-at-stake) |
| Does the floor actually know the plan changed? | Every technician whose job moved gets *old bay/time → new bay/time* and presses **Got it**. The manager sees who hasn't yet. | Technician app banner; manager → Today → *Plan changes not seen yet*. [More](#technicians-confirm-plan-changes) |
| What if a technician is sick or pulled away? | They hand the job over with a reason. The day is re-planned to a free technician with the skill, who gets the job's history; nothing is handed back to them that day. | Technician → *Hand over*. [More](#a-technician-who-cant-carry-on-hand-the-job-over) |
| Can technicians use it with greasy hands, in their own language? | They can speak the problem in Hindi, Kannada, Tamil or English. The **"You said"** card shows what was heard, in their words and in English, with each part to approve or retry. | Technician → mic. [More](#voice-notes) |
| How does the customer know what's going on? | A private tracking page: live status and ready time, texts in her language, approve or decline new work, chat, bill and payment. It keeps working offline. | `#/c/<code>` from her text. [More](#when-the-customers-connection-drops) |
| What's it worth to a dealer? | It depends on your numbers, so the calculator uses them. Stuck jobs, hours saved and promises kept come from the store's own data; everything else can be edited, and each result shows its sum. | Manager → Reports → *What it's worth a month*. [More](#what-its-worth) |
| Does it scale and survive failures? | With Redis configured, stock changes are queued per store (Redis Streams) and handled by stateless workers; without it, the same steps run directly. Stock rows are locked, and orders have unique keys. Every plan is re-checked by an independent checker. Measured honestly: the demo day's re-plans are proven optimal (a test checks it after a no-show and a walk-in); up to 20 bays it returns the best plan it finds in 5 seconds, without proving it optimal; at 40 bays or more it finds none yet. | [Edge cases](#edge-cases-handled) · [Scale](#how-we-prove-it-works) |
| How do you know it works? | 381 automated tests (376 run without PostgreSQL), run on every push by GitHub Actions; a 30-step end-to-end browser walkthrough; 200 replayed stalls against four baselines, including the strongest simple rule; 23 misleading notes, all refused; the lending-risk model checked on 90 held-out days. And a list of what it does *not* prove. | [Tests and proof](#tests-and-proof) · [Limits](#limits) |

---

## The problem

In the US a service bay at full use can bring in **$1,000 or more a day** ([MOTOR, 2025](https://www.motor.com/2025/07/why-empty-service-bays-cost-more-than-you-think/)); the demo prices an idle hour at ₹3,125. Waiting frustrates service customers **more than dealer pricing or not getting a loaner** ([Cox Automotive 2018 Service Industry Study](https://www.coxautoinc.com/insights-hub/2018-fixed-ops-study/)), and in 2025 the dissatisfied ones pointed mainly to **unexpected costs and poor communication** ([Cox Automotive 2025 Service Industry Study](https://www.coxautoinc.com/wp-content/uploads/2025/11/Press-Release_CAI-Service-Study-Nov-2025_FINAL.pdf)).

Dealer software can flag that a part is missing. But finding it, weighing cost against delay and re-planning the bays is still done by phone, while the bay earns nothing.

## Spot it. Source it. Re-plan it.

```mermaid
flowchart LR
    N["Tech note<br/>'Water pump leaking'"] --> SPOT
    SPOT["01 · SPOT<br/>Read the note, match parts to the VIN,<br/>check stock: held vs missing"] -->|Stall| SOURCE
    SOURCE["02 · SOURCE<br/>Sister stores, suppliers, approved alternatives,<br/>ranked by total cost of delay"] -->|Ranked options| M{{"Manager taps<br/>Approve"}}
    M --> REPLAN["03 · RE-PLAN<br/>Order the part, keep the booked work going,<br/>draft the customer's text for the manager to send"]
```

| | Stage | What it does |
|---|-------|--------------|
| 01 | **Spot** · catch the stall | Reads tech notes and voice, and flags a stuck job in seconds. Every evening it also checks tomorrow's bookings against stock and warns early. |
| 02 | **Source** · find the best fix | Searches sister stores, outside suppliers and approved alternatives, all matched to the car's VIN, then ranks them by the **total cost of delay**, not the sticker price. |
| 03 | **Re-plan** · keep the bay earning | Splits each repair order into one job per skill: the booked work (Sarah's brakes) carries on now, and the repair found during it (the water pump) runs once its part arrives. Jobs already under way stay where they are. Texts the customer an honest new time, fills no-show gaps and slots in walk-ins. |
| 04 | **Trust** · safe and measurable | A person approves whatever changes someone's time or money. Every step is logged with its reason. If the AI is down, the maths still works. |

### How a fix is ranked

In two steps. **First the day:** every source with a known delivery time that is safe to lend gets a real re-plan of the whole day, and the one whose day keeps the most promises wins: fewest missed promises, then fewest cars not ready today, then fewest minutes late. **Then the money:** when the days come out the same, the lowest total cost wins.

```
Total cost = part + delivery + (idle bay hours × ₹3,125) + customer wait cost + damaged-or-wrong risk
```

| Option | Part + delivery | Idle bay | Customer wait | **Total** |
|--------|---------------:|---------:|--------------:|----------:|
| 1. Sister store, 1 hr | ₹5,250 | ₹3,125 | ₹0 | **₹8,375** |
| 2. Supplier A, 4 hrs | ₹4,500 | ₹12,500 | ₹1,250 loaner | **₹18,250** |

Supplier A's part is ₹750 cheaper, but the sister store saves **₹9,875** once the idle bay is counted.

Every source is tried, and each day is solved by the same CP-SAT model as the live plan. So for a single missing part, the source and the schedule are chosen together (within the solver's 5-second limit), not a guess followed by a plan. With several missing parts, each part's sources are compared with the other parts held at their best, until the choice stops changing. Sources with no delivery time, or unsafe to lend, are ranked below the rest by cost.
*Prices are illustrative, in rupees like the bill: ₹3,125 an hour = about ₹25,000 a bay-day ÷ 8 hours.*

**A supplier is trusted as far as its own record goes.** Every delivery is recorded when it's checked in (and when it's late, damaged or wrong), and [`backend/source/reliability.py`](backend/source/reliability.py) reads the last 90 days. A supplier on time less than 80% of the time (with at least 3 deliveries) gets its average lateness added to the time it quotes, so Supplier C's "3 hours" is planned as 4. A supplier that sent damaged or wrong parts gets that share of a second wait added to its total (1 in 6 × hours × ₹3,125), the expected cost of having to find another. The option says why: *"Late 3 of its last 6 deliveries, so 1 hour is added to the time it quotes; 1 of 6 came damaged or wrong."* Supplier A, on time 9 times in 10, is used as quoted. The manager's **Parts** screen shows each supplier's record.

**Rush delivery, only when it pays for itself.** A supplier can offer express delivery for a fee. It's listed as its own option, **Supplier A (rush)**, only when the idle bay and waiting it saves cost more than the fee, so the ranking decides when it's worth paying: for the Ford's brake rotors, *"Rush costs ₹1,000 more and arrives 1.5 hours sooner: ₹4,688 less idle bay and waiting, so it pays for itself."* A rush fee bigger than the bay time it saves is never offered.

### Why not the other sources

A ranking alone doesn't show what each choice does to the day. So for every source, Missing Piece **re-plans the whole day as if that source were chosen**. It uses the same OR-Tools solver as the live plan, nothing is saved, and sources that arrive at the same time share one plan. Under each source the Found screen shows the pickup time it would give and how many promised pickups it would miss. Each source that lost also gets **one sentence on why**, checked in this order:

| Why it lost | When |
|---|---|
| **Unsafe to lend** | The sister store would likely run short itself ([lending risk](#lending-risk-for-sister-stores)) |
| **More promises missed** | More customers would get their car after the time they were promised (named) |
| **More waiting** | Customers would wait longer past their promised times, this car wouldn't be ready today, or it would be ready later |
| **Higher cost** | The same day for every customer, but it costs more |

For Sarah's water pump, Supplier A gets: *"Customers would wait 2 hours longer past their promised times, and it costs ₹9,875 more."* For a Honda alternator, Store C's part arrives 45 minutes after Store B's but the plan still has the car ready at 2:00 PM, so the honest answer is *"The same day for every customer, but it costs ₹2,344 more."* Because #1 is chosen by its day, no source below it keeps more promises. #1 can cost more than #2 when it keeps more promises, and its reason says so: *"Keeps 1 more promised pickup than Supplier Z (Sarah), even though it costs ₹6,275 more."* A cheaper loser's line ends *"…, even though it costs ₹X less."* A supplier with no delivery time is never guessed: *"its effect on the day can't be worked out until someone calls."* The same lines appear on the manager's approval card. The days are worked out once, when the options load (about 100 to 180 ms on a laptop for Sarah's water pump), and *Why not* reuses them; `GET /plans/{id}/why-not`.

### Lending risk for sister stores

Borrowing from a sister store helps only if it doesn't leave that store short. So every lend is scored, not just a store's last unit:

```
risk = P(demand at the lending store before its next delivery > units it has left after lending)
```

**The data.** [`backend/lend_risk/demand_history.csv`](backend/lend_risk/demand_history.csv) is a synthetic dataset: two years (1 Dec 2024 to 30 Nov 2026) of daily demand for all 31 parts at the 3 stores, about 9,000 units. [`make_data.py`](backend/lend_risk/make_data.py) generates it from a fixed seed, with the patterns real parts demand has:

- each part has its own rate (oil filters often, alternators rarely), and common cars need parts more often than rare ones
- stores differ in size
- Indian seasons: batteries and cooling parts in summer, brakes and struts in the monsoon, oil changes before the festive months
- a busy Saturday and a nearly shut Sunday
- about 6% growth a year
- day-to-day bursts (gamma-Poisson noise)
- a **Ford taxi fleet** that started servicing at Store C (Westside) in March 2025, wearing through brake parts

**The model.** [`lend_risk/model.py`](backend/lend_risk/model.py) is a negative-binomial demand forecast in plain Python, trained in about 40 ms the first time it's needed:

- a weekday pattern, learned across all stores
- a season per part type and month, pulled towards "no season" where data is thin
- each store's own rate for each part, with recent days counting more (half-life 120 days) so a new pattern like the fleet is picked up; a rarely sold part borrows strength from its category at that store
- how bursty each part type is, fitted on real 3-day windows

Next to the forecast it shows the plain record: in how many of the last 365 three-day spells the units left would not have been enough.

**Is it any good?** It was trained on everything but the last 90 days, then asked about every store, part and day in those 90 days (24,552 cases, leaving 0, 1 or 2 units).

| | Brier score (lower is better) |
|---|---:|
| The model | **0.0883** |
| The plain past record ("how often were they short last year") | 0.0896 |

| The model said | Cases | It happened |
|---|---:|---:|
| 0–10% | 15,076 | 2.7% |
| 20–30% | 2,283 | 26.4% |
| 40–50% | 1,108 | 46.0% |
| 60–70% | 471 | 67.7% |
| 90–100% | 23 | 91.3% |

It found the taxi fleet by itself: Ford brake rotors sell about 6× faster at Store C than at Store B. `GET /lend-risk` returns this model card.

**In the app.** Each sister-store option carries a *Lending risk N%* chip with the past record ("short in 157 of 365 past 3-day spells"). At 20% or more (`LEND_RISK_UNSAFE`, with the next delivery `LEND_RESTOCK_DAYS` = 3 days away) the option is flagged **unsafe to lend** and ranked below every safe source with a known arrival. For a Ford brake rotor, Store C is ₹1,469 cheaper than Supplier A but is ranked below it: *"Unsafe to lend: 30% chance Store C runs short itself before its next delivery."* When a store's manager is asked for their last unit, the request shows their own risk: *"If you send it: 6% chance you run short before your next delivery in 3 days."* (The figures move with the season and the weekday.)

*Swap in real data:* the model reads `date, store_id, part_no, category, units`. Point it at a DMS parts-sales export and nothing else changes. We used synthetic data so the demo is reproducible and its patterns are known.

### A human decides whenever someone's time or money is at stake

The agent fixes a stuck job on its own only when nothing changes for anyone: the part belongs to work the customer already agreed to (brake pads for a brake job), the car is still ready by the promised time, no other customer's pickup moves and every delivery time is confirmed. The decision rests on impact, not price. Everything else goes to a person:

| Situation | Who decides |
|-----------|-------------|
| The customer's car would be late or not ready today, another customer's pickup would move, it's new work the customer hasn't agreed to (unless they tapped Approve in the app), or a delivery time is unknown | The car's own store manager |
| The best source is another store's **last unit** of the part | That store's manager, before anything is taken |
| A customer asks for a person or is unhappy in the chat | The store manager calls or messages them, and can change the price |

**When the agent approves alone, it also tells the customer.** The text is a fixed, safe template ("we're bringing in the brake pads, arriving about 3:30 PM. Your car will be ready at 5:15 PM, on time.") in the customer's language, and is logged as *sent automatically*. A customer who turns down a repair hears back the same way, with a plain text ("Thanks for letting us know. Without the water pump, your brake job is done at 12:30 PM"). A pickup that moves because of another car, earlier or later, is the manager's call: they get an alert with a **Text** button. New work and a price are always written or checked by a person.

> **Demo case:** Noah's 2015 RAV4 (Bay 1) is booked for a brake job at 3:30 PM, promised at 5:30 PM. An hour before it starts (`BOOKED_CHECK_LEAD_MINUTES`), the agent checks its parts: no brake pads on the shelf. A sister store has them and the car stays on time, so the agent approves, reserves and texts Noah on its own, in Hindi. Sarah's water pump is new work that makes her late, so it still goes to Neha.

**New work is approved in two steps, so nothing is bought for a repair the customer then turns down.** For Sarah's water pump Neha taps **Approve & ask Sarah**: Store B's pump is **held** (set aside, not shipped; a supplier order is not placed yet) and Sarah is asked. Only when Sarah taps Approve does the transfer ship or the order go in. If she says Not now, the hold is released; if she never answers, it is released at 45 minutes so another bay can use the pump. Parts for the job she booked show **Approve & order** and go straight away. Meanwhile Ravi carries on with the brake job: *the bay keeps earning even while the customer is thinking.*

| While Sarah decides | What everyone sees |
|---|---|
| Ravi's phone | "Waiting for Sarah to approve the water pump · 12 min. Carry on with the brake job." The pump row says **Held** · at Store B, not shipped |
| Today (manager) | The pump work is drawn **dashed** (tentative) until she answers |
| Activity log | "Held at Store B, not shipped. Waiting for Sarah to approve", then "Sarah approved: transfer from Store B sent" |
| The bill | Unchanged until she approves |

**Maths decides. AI explains. People approve what matters. The system executes.**

### After the approval: following through

```mermaid
flowchart LR
    A["Approved<br/>(new work: part held)"] --> T["Customer texted<br/>(by a person, or automatically<br/>when nothing changes for them)"]
    T -->|no answer in 15 min| R["Reminder text<br/>in their language"]
    R -->|still nothing at 30 min| C["Call task<br/>for the manager"]
    C -->|still nothing at 45 min| X["Hold released,<br/>booked job only"]
    T -->|taps Approve| OK["Transfer ships or order placed;<br/>call task closes itself"]
    A --> P{"Part checked in"}
    P -->|"It arrived"| D["Delivered to Bay 3<br/>Ravi gets a ping"]
    P -->|"Wrong part / Damaged"| W["Sent back or written off,<br/>that source left out,<br/>agent finds another"]
    D -->|"Ravi opens the box: it's wrong"| W
```

| Event | Who reports it | What Missing Piece does |
|-------|----------------|-------------------------|
| **Customer hasn't approved** | Nobody: the agent notices | 15 min: a reminder text. 30 min: a "Call Sarah" task in the manager's Customers list. 45 min: the held part is released, only the booked job goes ahead, and she is told she can still ask for it. Everything closes on its own when she taps Approve. |
| **Part arrived** | The parts desk (in the demo: Live view → **Director** → **Part arrived**) | Records the delivery against the time first promised (for the supplier's record), marks it delivered and re-plans so the job starts as soon as anyone with the skill is free. If that's the technician who had the car, they're told which bay to bring it to. If they're busy, the technician who is free gets the job as a hand-over with the car's story so far (what was booked, what was found, what's done, what's left, the promised time), and the first technician is told who took it. Sarah's tracker moves to *Being fitted*, and on the Service floor a puzzle piece snaps onto the car. |
| **Customer says "Not now"** | The customer | After a warning about what can happen without the repair (a stronger one for brakes, steering or airbags), the part's reservation is released, the repair comes off the plan and the bill, and the day is re-planned, so her car is usually ready sooner and she is told automatically. It's logged with the warning she saw and saved as **deferred work** on her car: a reminder after 14 days, and "still due" on her next booking. Declined work that comes back later is real revenue for the dealer. |
| **Nobody has the part** | Nobody: the agent notices | No sister store, supplier or approved alternative has it, so the manager gets a **No source found** card (also on the Found page) with five choices: send home and rebook (only when the car is safe to drive without the part), keep the car with a loaner, call the supplier, escalate to the manufacturer, or **Not today** (the car waits outside for the part; see below). Each choice creates a follow-up task with a deadline ("Check with Supplier A and Supplier B about the water pump by 4:15 PM") and Neha is reminded if it passes with no update. Every shop day after that (9 AM, `NO_SOURCE_REMINDER_HOUR`) the part is brought up again with Neha and with every sister store's manager, who may find one on their shelf or from their own suppliers. Sarah's text promises when she'll hear next, never a made-up arrival date. Sending the car home, a loaner or Not today takes the work off the day's plan, so the bay keeps earning. |
| **"Not today"** | Manager (on the request, after **Reject**, or on the No source card) | Found work the car is safe to drive without: the booked job goes ahead, the repair is saved as recommended work, and Sarah's page asks **Take it home** or **Leave it here** (then the part becomes Neha's task, reminded every day, and the car waits in the waiting area). The booked job's own part, or a part the car isn't safe without (brakes, steering, struts, tyres, airbags): nothing is dropped, the car goes out to the waiting area, and the text says it stays until the part is fitted, with an update every day. A safe car's owner can also choose to take it home and be booked back in. |
| **The part is here, the car is at home** | Manager (**Part is here** on the Awaited parts row) | The car went home to wait (*Send home*, or she tapped *Take it home*), so it isn't put on today's plan as if it were in a bay. The part is set aside for the car, and [`backend/source/rebook.py`](backend/source/rebook.py) finds the next 3 times a technician with the skills and a bay are both free for the whole job (today from an hour on, then the first morning and afternoon times of the next days). Sarah gets a text and taps one in the app; that books the car (start, bay, technician, promised time) and re-plans the day if it's today. No pick after 4 hours (`REBOOK_CALL_HOURS`): a "Call Sarah" task for Neha. Every shop day after that she's reminded once. |
| **A part nobody comes back for** | Nobody: the agent notices | A part waiting for its car is counted against the supplier's return window (`Supplier.return_days`, else 30 days). 5 days before it closes, Neha is asked on the Awaited parts row: **Return it** (back to the supplier; Sarah is told it'll be ordered again when she's ready) or **Put it on the shelf** (anyone can use it; if Sarah books later it's set aside again if it's still there, else it's a follow-up task to get another). Dealers don't get stuck with parts the supplier won't take back. |
| **Wrong or damaged part** | Manager, or the **technician** from his phone | Returns the part (wrong) or writes it off (damaged), leaves that source out, re-opens the job and lets the agent find another, under the usual approval rules. Ravi gets a red *"Don't fit it"* warning. It goes on the supplier's record too. |

### A technician who can't carry on: hand the job over

A technician can be pulled onto urgent work, find a job needs a skill or tool they don't have, fall ill or reach the end of a shift. On any job, **Hand over** asks two things:

1. **Which jobs:** this job, or **all my jobs** (which also makes them inactive).
2. **Why:** pulled onto other urgent work · needs a skill or tool I don't have · unwell or must leave · end of shift or a long break · other (a few words are then required). An optional note tells the next technician where the job stands ("wheel off, caliper bolts loosened, pads not fitted").

For a single job there is also **Stop taking new jobs (go inactive)**. Then:

- **The day is re-planned** without them. Each job goes to the best free technician with the skill (the same OR-Tools plan as every other change), and it never comes back to the technician who handed it over that day. A job they had under way is no longer pinned to them, and the car keeps its bay. A job waiting for a part goes to the skilled technician with the fewest jobs. If nobody free has the skill, it is left **unassigned** and flagged to the manager.
- **The new technician gets everything:** a "Handed over by Ravi · reason" banner on the job (marked *New* until opened); tapping it shows what happened so far: the hand-over, every note and voice note, the parts and their states, the texts to the customer, the customer's chat and every logged step, newest first. They also get a phone notification.
- **The manager gets a report:** *Jobs handed over today* in **Today** (unassigned jobs first, and who is inactive and why) and a phone notification. **Reports** has *Jobs handed over, by reason*: a chart by reason, counts by technician, and a table of every hand-over. Each one is also in the audit log (`job_dropped`, `tech_inactive`, `tech_active`).
- **Coming back:** an inactive technician sees "You're inactive" with **I'm back**, which re-plans the day so new jobs can come to them again. Jobs they handed over stay with the new technician.

Nothing is texted to the customer about who works on the car. If the new plan moves the pickup time, the usual texting rules apply.

### Technicians confirm plan changes

A re-plan is only as good as the floor knowing about it. After every re-plan, each technician whose job moved gets a notice at the top of their app, and on their phone if notifications are on:

| What changed | What they see |
|---|---|
| Another bay, or a start 15 minutes or more away | RO #4525 · Noah · Brake job<br/>~~Bay 1 · 3:30 PM~~ → **Bay 1 · 2:00 PM**<br/>Because a customer didn't turn up |
| A job added to their list | **New for you:** Bay 3 · 10:30 AM · was with Ravi |
| A job taken off their list | **Off your list** · now with Maya |

They press **Got it**, or **Got it, all 3**. The manager's **Today** shows *Plan changes not seen yet*, one row per technician with what changed and how long it has waited, plus how many were seen today, so they can walk over or call.

- **No noise.** Each job and technician has one open notice. A later re-plan updates it but keeps "before" as what the technician last saw. A reshuffle that puts the job back before they look closes the notice quietly.
- **No double telling.** A job handed over is announced by the hand-over banner, not a second notice.

### The service floor

The manager's **Today** opens on the floor: one column per bay, a top-down car in each, the cars queued in front, and lanes for *Waiting on part* and *Ready for pickup*. Nothing on it is scripted. Every place comes from the plan and the shop clock:

| A car is | When |
|---|---|
| **In a bay** | One of its plan jobs is under way there (started, or held in its bay by the plan until it ends), or it's waiting and a bay is free (see below) |
| **Queued for a bay** | Its next job is planned there; the queue is in plan order, with start times |
| **Waiting on part** | Its part is still being found, or is on its way |
| **Ready for pickup** | Its last job has ended on the shop clock, or the repair order is completed |

The colour is its status: working (green), waiting on a part (red), needs an answer from the manager or the customer (amber), ready (teal). The ring beside each car in a bay shows the time left before its promise, red once the pickup is past it.

When the backend re-plans (a no-show, a walk-in, a late or wrong part), the cars move to their new places one at a time, about 0.7 s each, a faded outline stays at the old place for two seconds, and a line says what changed: *"Emma: Bay 3 → Bay 2 · ready 1:30 PM (was 2:00 PM)"*. A walk-in drives in from the gate, a no-show fades out, a finished car moves to *Ready for pickup* when the clock passes its end. When a stall is resolved (the part reached the car), a puzzle piece snaps onto it with a chime and it shows *Ready to fit*. Devices that ask for reduced motion get the new places without the movement.

Tap a car for its jobs (bay, technician, times), each missing part's steps (found → approved → on the way → at the car), the latest arrival, and at most two actions: review the request, text the customer, or open them in **Customers**. **Day plan** switches back to the timeline. In the Live view's narrow middle pane, the bays show two by two with the next car in each queue and **+N** for the rest.

### Where a waiting car stands: in a bay, or the waiting area

The plan decides when each job runs and in which bay. Between jobs, [`backend/replan/spots.py`](backend/replan/spots.py) decides where each car physically is, and tells people when one has to move:

1. **A car being worked on is in its job's bay.**
2. **A waiting car keeps a free bay.** A car waiting for a part, a decision or a technician never sits outside while a bay stands empty: it stays in the bay it's in, or goes to its own bay, or to the bay that stays free the longest.
3. **When a bay is needed and none is free, the car least likely to be worked on today goes out**, even if it isn't the one in that bay (the likelier car moves over into the bay it frees). Most likely first: its next job is planned today (sooner first), its part is coming but the work doesn't fit today, a fix waits for someone's decision, its part has no delivery time, no store or supplier has its part.
4. **A person can send a car out early.** *Not today* and *loaner* send it to the waiting area. *I'll get the part myself* lets it keep its bay for up to a day (`BAY_HOLD_HOURS`, 24) unless another car needs the bay; after that it goes out.

Every move is a card on the technician's phone (*"Bay 1 → waiting area: Bay 1 is needed for Emma's oil change at 10:15 AM, and this car is the least likely to be worked on today (no store or supplier has its part)"*) with a **Done** button, a phone notification, and a line in the manager's activity; the manager's **Awaited parts** panel lists the moves nobody has marked done. Nothing here changes the plan itself: bays are handed out in the plan's gaps.

### Voice notes

On a job, the technician taps the mic and says what the car needs: *"वाटर पंप लीक हो रहा है और ब्रेक पैड भी घिस गए हैं"*. Sarvam's speech-to-text (`saaras`) hears the clip twice in parallel, once as said and once translated to English, with the car's part names as key terms. The AI (or keyword rules that also know the common words in Devanagari, Kannada and Tamil script) turns it into a list of parts. Each part has its own approve and retry buttons, and there are **Approve all** and **Retry all** for the batch. Parts that don't fit the car, aren't known, or were already reported are flagged and never logged. Approved parts go through exactly the same report as a picked part.

### In the customer's own language

| | What happens |
|---|---|
| **Texts** | The manager writes in English and the customer receives the text in their language. The manager sees both versions before pressing Send, and the customer can tap **Show English**. |
| **Times stay exact** | Sarvam Translate tries first, then the language model, then a hand-written template (Tamil, Hindi and Kannada). A translation is used only if **every clock time in the English is still there**, so "2:15 PM" never becomes the wrong hour. |
| **Approve, Not now or Call me** | Instead of "Reply YES", the customer answers on the message itself. **Approve**: logged and the job goes on. **Call me**: a call task for the manager. **Not now**: the repair is released and the day re-planned. |
| **The whole app** | Choose Tamil and the technician and customer apps are fully in Tamil: buttons, plan changes, the agent's reasons, notes, and even **names** (Sarvam transliteration: Ravi → ரவி). The manager's screens stay in English. |
| **Chat** | The assistant answers in the app's language, and its **Talk to a person** button and the staff names are in that language too. |
| **Voice** | The AI reads both the technician's words as spoken and the English translation, so a part named in Tamil isn't lost in translation. |

### When the customer's connection drops

- A yellow bar says **You're offline** and shows the **last confirmed update** time, so she knows how fresh the page is. The last confirmed state is saved on the phone, so even reopening the page offline shows it.
- What she does is **queued**, not lost: approving or declining the repair, "Call me", choosing pickup or home delivery, and chat messages (shown as *Waiting for connection*). Paying waits for the connection, since checkout needs it.
- When the connection is back, the queue is **replayed in order**. A green bar says how many were sent, and anything that came in meanwhile is shown ("3 new updates on your car"). An action the server no longer accepts (say, the repair was already decided) is dropped with a message, never retried forever.

### Installable apps and phone notifications

The technician and customer apps install like phone apps (a Progressive Web App): each has its own manifest, icon and name ("MP Tech", "My car"), opens full screen without the browser bar, and reopens on the page it was installed from. A strip under the bar offers **Install app** and **Turn on notifications** (on an iPhone: Share → Add to Home Screen, iOS 16.4 or later).

With notifications on, the phone's **notification bar** shows updates even when the app is closed (Web Push, through the service worker):

- **Customer:** every text from the service team (in her app language) and every chat reply. Tapping one opens her car's page.
- **Technician:** a job handed over to you, a part delivered to your bay, and *Your plan changed*.
- **Manager:** a technician handed over jobs (and how many still need someone).

The server makes its VAPID key pair once and keeps it in the database (or set `VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY` and `VAPID_SUBJECT` in `backend/.env`). Pushes go out on a background thread after the change is saved, so a rolled-back change never notifies anyone, and a phone that unsubscribed is forgotten. Push needs HTTPS or `localhost`: for other phones, open the app through an HTTPS tunnel.

**On a tablet** (768 px and wider) the technician app is a bay display, read from a metre or two away. A thin bar shows the bay of the job they're on, the technician and the shop clock; **Hand over** and **Go inactive** sit in its ⋮ menu. **Now** is the job the live plan has them on at this minute (under way, else the next to start), never a tapped one: the car from above with each part drawn where it goes as a dot in its state colour, one instruction in large dark type (*Fit the brake pads & brake rotors*, *Water pump is here · fit it*), one main button, and a tracker for any part on its way. The van sits where the time puts it; once it's past due and not checked in it stops short of the bay with *N min late* and **Call Store B**. If a delivery was damaged and nothing new is on its way yet, it says *Finding a new source*, with no van. Warnings are white cards with a coloured left edge and a small chip. The right side is the technician's day as a timeline in start-time order: finished jobs faded, Now highlighted, the rest with *Starts 2:30 PM · ready 3:30 PM*, and a job the plan gave to someone else faded as *Moved to Carlos* until **Got it**. A move whose old and new times have both passed closes by itself. A large **Hold to speak** button records while held and sends on release. After 30 seconds untouched it switches to glance mode: the bay, the job, the next part and the ready time in very large type; any tap brings the full view back.

The technician's list follows the live plan, not the booking: a car the plan gives to another technician leaves their list (and their *Hand over all*), and a car the plan hasn't placed stays with whoever it is booked to.

Every part shows one state, the same on the phone and the tablet: grey while waiting (finding, waiting for an OK, held), blue on the way, green at the bay or fitted, red for a problem. A tick only ever means *I fitted it*: the technician ticks a part once it is at the bay, and the customer's tracker moves to **Fitted**.

On a computer, **Tablet view** in the phone frame (or `#/tech/101/full`) shows it inside a tablet frame scaled to fill the window, with a **Portrait** / **Landscape** button to turn it.

### The Stuck screen

The guided story's first screen (`#/story`):

- **Summary numbers:** bays blocked, a live counter of money lost while bays sit idle, parts missing, parts held and early warnings for tomorrow
- **Bay board:** each bay's car, job, technician and due time; a blocked bay turns red
- **Stall cards:** the technician's note, how it was read (AI or keyword rules, confidence, the matched words), and every part tagged **0 in stock** or **In stock · held**
- **Note composer:** one-tap test notes: Ravi's exact note, a misspelt note, squealing pads, and a note that names no part
- **Night-before check:** tomorrow's bookings that are missing a part
- **Sidebar:** switch the AI off live to show the fallback, and reset the demo data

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
      MATH["Maths layer<br/>VIN fitment, cost scoring,<br/>OR-Tools scheduling, stock locks,<br/>lending-risk forecast"]
      AI <--> MATH
    end
    APPS["Three apps (React PWA)<br/>technician · manager · customer"]
    OUT["Orders the part · updates the bays<br/>texts the customer · logs every step"]
    IN --> ENG <--> APPS
    APPS -->|Approve| OUT
```

- **AI layer:** a language model with tool calling reads messy notes ("watr pump leakng"), explains why option 1 wins, and drafts the customer text. Temperature 0, a 3-second budget, and it never changes a number.
- **Maths layer:** VIN fitment, total-cost scoring, the OR-Tools CP-SAT bay scheduler, the lending-risk forecast, and stock row locks with unique order keys. Same input, same answer.
- **Built to scale and stay up:** stock and repair-order changes are queued per store (Redis Streams) and handled by stateless workers. If the AI is down, keyword rules read the notes and the maths still ranks and re-plans.
- **Every plan is checked twice.** After each solve, an independent checker ([`replan/validate.py`](backend/replan/validate.py)) re-verifies the plan without reusing the solver's code: no bay or technician double-booked, the right skills, inside shifts, no work before its part arrives, jobs under way left where they are, and every job either placed or reported. A failure is logged and written to the audit log as `plan_check_failed`; every plan in the API carries `checked` and `violations`. It takes under a millisecond.
- **Screens update the moment something changes.** Every saved change sends a small signal down one Server-Sent Events stream per browser tab ([`backend/live.py`](backend/live.py), `GET /stream`), and the open screens fetch fresh data at once instead of waiting for their next poll. Only a version number travels, never data. The screens still poll as before, so a dropped stream or a server restart only means waiting a few seconds, as it did before. The Live view's frames share their tab's stream, because a browser opens at most 6 connections to one server.

### Keeping the AI honest

The AI only handles words, so the guard ([`ai_guard.py`](backend/ai_guard.py)) sits on every word that goes in or comes out:

| Step | What happens |
|---|---|
| **Before a note is sent** | A technician note, voice transcript or customer chat message is refused if it gives the model instructions ("ignore the above", in English, Hinglish, Hindi, Kannada or Tamil, look-alike letters included), contains a link, code, markup, hidden characters or base64-like strings, tries to pull in another repair order, or runs over 600 characters or 8 lines. A refused note never leaves the server: the keyword rules read it, and the Stuck screen's *Why not AI* says why. |
| **Personal data** | Phone numbers, emails and VINs are replaced with `[phone]`, `[email]` and `[vin]` in every prompt to Gemini, OpenAI or Sarvam chat. For translations they are put back afterwards, and a translation that drops one is rejected. Parts are still fitted by the VIN on the repair order, which never leaves. |
| **After the answer** | An AI answer that names a part the note gives no sign of, another repair order, or a VIN is thrown away. Every part is still checked against the car's VIN fitment, and a person approves whatever costs money. |

Not redacted, on purpose: speech-to-text audio (a recording can't be redacted) and Sarvam Translate's customer texts (they must arrive whole).

| Measured (`python -m scripts.note_eval`) | Result |
|---|---|
| Misleading notes refused before any AI reads them | **23 of 23** |
| Honest notes wrongly refused | **0 of 86** |
| 33 fresh notes, keyword rules alone (note reader) | 25 of 33 |

The fresh notes were written by us, separately from the keyword rules, not by an outside technician. The AI's score on them needs a key: run the script with one set. Full tables: [`scripts/note_eval_results.md`](backend/scripts/note_eval_results.md).

### Edge cases, handled

<details>
<summary><b>57 edge cases, each with what the app does</b> (click to open)</summary>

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
| The sister store keeps its last unit | The next usable source is chosen and the request says why: "Store B kept its last water pump, so the plan now uses Supplier A" |
| A manager picks another store's last unit by hand | Not taken, from the inbox or the Found page: that store's manager is asked first and the approval waits (or the pick is refused if they already declined). An approval never falls back onto another store's last unit |
| Another part reported while a manager decides | The open request is withdrawn and one new request covers every part, so nothing is left unsourced |
| The job moved on before someone answered | The request closes with the reason; nothing is ordered or sent |
| A discount after the customer paid | The bill shows the refund due, to the manager and the customer |
| A part said by voice is on the shelf, unknown or doesn't fit | On the shelf: set aside, and the technician is told. Unknown or not fitting: flagged in the list and never logged |
| A bay sits free but the job waits for a busier one | The plan says why: "with Ravi, the only technician who does alternators" |
| The agent could approve alone, but it's new work | It still asks, unless the customer already tapped **Approve** in the app. Parts for the booked job (pads for a brake job) don't count as new |
| Another customer's pickup moves but stays on time | Not a reason to ask a person; it's only a reason if they'd be later than promised or than they were told |
| A re-plan makes a car ready sooner (or later) because of another car | No automatic text: the manager gets an alert with a **Text** button and decides. The texts that go out by themselves are "your car is ready" (the technician presses Done with every part fitted) and the answer to a customer who just declined a repair |
| A technician can't carry on with a job | They hand it over with a reason; the day is re-planned to the best free technician with the skill, who gets the job's whole history. Never handed back to them that day. Nobody free with the skill: left unassigned and flagged to the manager |
| A technician leaves for the day | **Hand over all** makes them inactive: no new jobs until they tap **I'm back** |
| A re-plan moves a technician's job | They get old → new bay and time and press **Got it**; the manager sees who hasn't. A move that undoes itself before they look leaves no notice |
| Borrowing would leave the sister store short | Its risk of running short before its next delivery is forecast; at 20% or more it is *unsafe to lend* and ranked below safe sources, and its manager sees the risk when asked for a last unit |
| A source has no delivery time | Its day isn't guessed: *Why not* says it can't be worked out until someone calls |
| The customer's connection drops | The page shows the last confirmed update time; what she does is queued and replayed in order on reconnect |
| A translation drops or changes a time | It's thrown away and the hand-written template is used |
| The customer doesn't answer | Reminder at 15 minutes, call task at 30. The reminder keeps the pickup time they were already told, so no false "hasn't been told" alert |
| A part arrives wrong or damaged | The unit is returned or written off and its stock fixed; that store or supplier is never offered again for this car |
| A part is checked in twice | The second check-in is refused |
| No store or supplier has the part at all | Never an empty list or a silent stall: a "No source found" card with five choices, each with a follow-up deadline and a reminder if it passes, then raised again every day with this store and every sister store. "Send home" is offered only when the car is safe to drive without the part (not for brakes, steering, struts, tyres or airbags) |
| A part the customer declined is reported damaged | Refused: it was released, so nothing is on its way |
| Two backends share one Redis | Each database has its own event streams, so a test copy never makes the real one re-plan; tests never touch a real Redis |
| New work approved by the manager | Held, not shipped or ordered, until the customer approves; marked tentative on the Today timeline. Marking a held part as arrived is refused: it hasn't been sent |
| The customer never answers about new work | The hold is released after 45 minutes (`APPROVAL_RELEASE_MINUTES`), the plan and bill go back to the booked job, and she gets a text saying she can still ask for it |
| The customer declines the found repair | Released (a sister store's unit back on its shelf, a supplier order cancelled, a part already here put on our shelf), removed from the plan and the bill, re-planned, and remembered on the car with a reminder. Declining after approving isn't allowed in the app: she is asked to call |
| The manager rejects the fix | Never a silent stall: **Not today** takes safe found work off the job, plan and bill (the customer can still leave the car until it's fitted), and for the booked job's own part or an unsafe one sends the car out to wait for it; **I'll get the part myself** gives the manager a follow-up deadline, the car keeps its bay for up to a day, and the technician gets an **It's here** button |
| A car waits while a bay is free | It waits in the bay, not outside: the floor never shows a waiting car next to an empty bay |
| A car needs a bay and none is free | The waiting car least likely to be worked on today goes out (no source before no delivery time before a pending decision before work that doesn't fit today before planned work); its technician gets a move card with the reason, the manager sees it |
| "I'll get the part myself" and it doesn't come | The car keeps its bay for a day (`BAY_HOLD_HOURS`), then its technician and the manager are told to move it out |
| "Not today" on a part the car is unsafe without | No choice for the customer: the car stays in the waiting area until the part is fitted, and she hears every day |
| "Not today" on a part the car is safe without | She chooses in the app: **Take it home** (booked back in when the part is here) or **Leave it here** (it waits outside; the part becomes the manager's task, reminded every day) |
| The part arrives while the technician is busy | The job goes to the technician who is free, as a hand-over with the car's story so far; the first technician is told who took it |
| A found fault isn't fixed today | The customer is still told: a text with what was found and the risk (e.g. "a leaking water pump can make the engine overheat") opens for the manager to check and send, and it's saved on the car as recommended work with a reminder |
| Another store agreed to send its last unit, then it isn't needed | The unit is released: their manager sees "No longer needed", and the release is logged at both stores |
| New work whose part is already on our shelf | Still asks: an "Ask the customer" card, the job is tentative on the plan, the technician is told not to fit it yet, and the bill doesn't change until the customer approves |
| Two repairs found on one visit | A yes or "Not now" is per repair: approving the pump doesn't approve a later alternator |
| A sister store's part is checked in | Its stock leaves that store's shelf, so the count is right everywhere |
| An event on one car | Other cars keep the bay and technician the last plan gave them, unless moving gets them done hours sooner. The first plan shown is saved, so the next re-plan stays close to what everyone saw |
| The part arrives for a car that went home | Not planned as if the car were in a bay: she's offered the next free times and books one in the app |
| A booking time is taken before she taps it | Refused with "That time was just taken: pick another", and the card shows fresh times |
| Nobody picks a time | A call task for the manager after 4 hours, then one reminder text a day |
| A part waits for a customer who doesn't come back | 5 days before the supplier's return window closes, the manager is asked: return it or put it on the shelf |
| A shelved part is used before she books | Her booking still goes ahead; getting another part becomes the manager's follow-up task |
| A supplier keeps arriving late, or sends damaged parts | Its lateness is added to its quoted time and its damaged share to its total; too short a record (under 3 deliveries) isn't held against it |
| A rush fee is offered for a part | Listed only if the idle bay it saves is worth more than the fee; its own order key, so it's never ordered twice |
| A demo reset while screens are open | Requests wait for the reset and get the fresh day; a customer's saved link is kept |
| The first AI call of the day is slow | The AI is warmed up when the backend starts, and the "why" line waits a little longer before falling back to the template |

</details>

---

## How it would plug into Tekion

Missing Piece is a prototype. It runs on its own data, but it is built around the same records a dealer system already keeps, so it could be added to Tekion ARC rather than replace anything. It would connect through **APC (Automotive Partner Cloud)** APIs and webhooks. It is not an official integration.

| Direction | What it would use |
|---|---|
| **Reads** | Repair orders, technician notes, parts stock at every store, appointments |
| **Writes back** | Approvals, part transfers and orders, customer messages |

**What carries over:** the agent itself: spotting a stuck job, ranking every source by the cost of delay, re-planning the bays, and asking a person when someone's time or money is at stake. It already takes a technician's note (`POST /notes`) and floor events such as a no-show, a walk-in or a late part (`POST /events`) from outside.

**What a real integration would add:** a connector to APC in place of the demo data, mapping Tekion's IDs to ours, sign-in for the incoming calls, and writing approvals, orders and messages back to Tekion. The manager's and technician's screens would then sit inside ARC rather than beside it.

## Quick start

**You need:** Python 3.11+, Node.js 18+, PostgreSQL 16 (local or Docker). For a quick look without PostgreSQL, SQLite works too.

**1. Database**

```powershell
# Windows (PowerShell)
Copy-Item .env.example .env      # set POSTGRES_PASSWORD
docker compose up -d postgres
```

```bash
# macOS / Linux
cp .env.example .env             # set POSTGRES_PASSWORD
docker compose up -d postgres
```

Or use a local PostgreSQL with a database called `missing_piece`, or set `DATABASE_URL=sqlite:///./missing_piece.db` in `backend/.env`.

**2. Backend**

```powershell
# Windows (PowerShell)
cd backend
pip install -r requirements.txt
Copy-Item .env.example .env      # set DATABASE_URL; add GEMINI_API_KEY or OPENAI_API_KEY for AI note reading
python seed.py                   # load the demo dealer group
uvicorn main:app --reload --port 8000
```

```bash
# macOS / Linux
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env             # set DATABASE_URL; add GEMINI_API_KEY or OPENAI_API_KEY for AI note reading
python seed.py                   # load the demo dealer group
uvicorn main:app --reload --port 8000
```

API docs at http://localhost:8000/docs. Without an LLM key the agent reads notes with keyword rules. Sarvam (voice and translation) and Razorpay (test payments) keys are optional; see `backend/.env.example`.

**Sarvam answers are saved** in `backend/.cache/sarvam.json` (not committed) and reused whenever the same input comes again: the same voice clip, sentence or name, with the same language, model and endpoint. Repeat walkthroughs spend no Sarvam credits. `GET /demo/sarvam-usage` shows saved answers reused against real calls since the backend started.

**For phones**, customers' links must open from outside this computer: set `APP_URL` in `backend/.env` to a public HTTPS address (for example `cloudflared tunnel --url http://localhost:5173`, or the hosted app) and restart the backend. A quick tunnel gets a new address every time it starts.

**3. Frontend**

```powershell
cd frontend
npm install
npm run dev
```

Open **http://localhost:5173** for the landing page.

### Deploy it for free

The web app runs on **Vercel** (Hobby, free) and the API on **Azure App Service** (Linux, Basic B1, Central India, SQLite), paid from the Azure for Students credit, so it costs us ₹0. [docs/11-deployment.md](docs/11-deployment.md) has the steps, the costs and how to keep them from growing.

**Why not a free backend host?** We tried Render's free plan first ([`render.yaml`](render.yaml) still works). Its 0.1 CPU can't keep up: the planner, the AI calls and the background jobs every 5–15 seconds share a tenth of a core, and during a live demo a background job got stuck and every request waited behind it. Hugging Face Spaces now charge for Docker. Azure B1 gives 10 times the CPU and never sleeps: reads answer in about 0.3–0.6 seconds.

| Where | Variable | Value |
|---|---|---|
| Vercel | `VITE_API_URL` | the Azure address, `https://<app>.centralindia-01.azurewebsites.net` (read at build time) |
| Azure | `APP_URL`, `CORS_ORIGINS` | the Vercel URL |
| Azure | `DATABASE_URL` | `sqlite:///./missing_piece.db` |
| Azure | `DEMO_ADMIN_TOKEN` | a long random string; open the app once with `?presenter=<token>` to get the demo controls |
| Azure | `DEMO_AUTO_RESET_MINUTES` | `30` (back to a clean morning when nobody is using it) |
| Azure | `SCM_DO_BUILD_DURING_DEPLOYMENT`, `WEBSITES_PORT` | `true`, `8000` |

Several judges share one demo day, so while the walkthrough runs everyone else can watch but not change it (*A presentation is running*), and only the presenter's browser can reset the demo or move the clock.

## Try it

> **The fastest way to check everything:** open **How to use** (`#/how`). It has 25 step-by-step walkthroughs, one per flow and edge case, each with links that open the right screen. The paths below are the highlights.

<details open>
<summary><b>1. The hero case: Sarah's water pump, all three roles</b></summary>

Open **Live demo** (`#/live`).

1. **Ravi** (left): on Sarah's brake job tap the **mic** and say "the water pump is leaking" (any of the four languages), then **Approve**. Or tap **Report a missing part** and pick **Water pump**. The part shows "Finding it…", then "Waiting for approval".
2. Store B has only one water pump left, so switch the middle pane to **Arjun · Store B**: he sees his lending risk. Tap **Send it**. (Or **Keep it here**, and watch the plan switch to the next source.)
3. Sarah's car would now be late, so switch back to **Neha · Store A**: the request says why, with *Why not* under each source. Tick the goodwill discount, **Approve & ask Sarah**, then check the text and **Send text**.
4. **Sarah** (right) sees the new ready time, the text and the discount. Tap **Approve**. In **Chat**, ask "Why is it late?", then write that you want the manager.
5. **Neha → Customers**: reply, log the call, change the bill, **Mark as sorted**.
6. **Bill → Pay** opens the Razorpay test checkout once the test keys are in `backend/.env`. Any test method works; netbanking is the most reliable. If the checkout says a payment failed, the backend asks Razorpay before believing it, so a payment that went through still shows as paid.

</details>

<details>
<summary><b>2. What the agent does on its own</b></summary>

1. **Reset demo**, then open `#/live`.
2. **Auto-approve:** in Ravi's app, report **Brake pads** on Noah's job. No approval appears for Neha. The audit log says *Auto-approved*, and Noah has an automatic text: still on time.
3. **Part arrives:** **Director** → **Part arrived** → Noah's brake pads. Ravi's phone shows a banner, *"Brake Pads delivered to Bay 1"*, and on Neha's Service floor a piece snaps onto Noah's car with *Ready to fit*.
4. **Bad part:** on Ravi's job, under the green banner, tap **Damaged**. He gets the red warning, and the agent picks another store and texts Noah the new time.
5. **Reminders:** run Sarah's water pump to the point where Neha sends the text. Press **+15 min** on the Director bar: Sarah gets a reminder. Again: a call task appears in **Customers**. Tap **Approve** in Sarah's app and it closes.
6. **Tamil:** switch Ravi's or Sarah's app to **தமிழ்**. Everything, including names, switches.

</details>

<details>
<summary><b>3. Why not, lending risk, plan changes, ROI</b></summary>

1. **Why not:** in `#/story`, tap **Ravi's note**, **Send note**, then **Found**. Under each source: the pickup time it would give, the promises it would miss, and *Why not*. Store B carries its *Lending risk* chip.
2. **Unsafe to lend:** open Carlos (`#/tech/103`), on Liam's 2020 Ford F-150 tap **Report a missing part** → **Brake Rotors** → **Send**. Neha's request card lists Store C (₹10,719) below Supplier A (₹12,188) and its rush delivery (₹8,500), flagged *unsafe to lend* at 30%.
3. **Plan changes:** on the Live view, **Director** → **No-show** → David. On Neha's Service floor the cars move one at a time, a faded outline stays at each old place for two seconds, and a line says what changed. Open `#/tech/101/full` (Ravi): *Your plan changed*, old and new bay and time. Neha's *Plan changes not seen yet* lists who hasn't pressed **Got it**.
4. **ROI:** Neha → **Reports** → *What it's worth a month*. Change any number; each result shows its sum. **Reset** goes back to the store's own figures.
5. **The model card:** `GET http://localhost:8000/lend-risk`, or `python -m lend_risk.make_data` from `backend/` to regenerate the dataset.

</details>

<details>
<summary><b>4. Hand over, install, go offline</b></summary>

1. **Hand over:** open `#/tech/101` (Ravi). On Sarah's brake job tap **Hand over**, pick **Pulled onto other urgent work**, add a note, **Hand over**. The toast names who took it. Open that technician (e.g. `#/tech/103` for Carlos): the job has the *Handed over by Ravi* banner; tap it for the history. Neha's **Today** lists it, and **Reports** counts it by reason.
2. **Go inactive:** tap **Hand over all & go inactive**, pick a reason. The list empties and shows **I'm back**.
3. **Tablet:** in the phone frame tap **Tablet view**, or open the app on a tablet.
4. **Install and notify:** on a phone (through an HTTPS tunnel) or in desktop Chrome at `localhost`, tap **Install app**, then **Turn on notifications**. Close the app and send Sarah a text from Neha: it appears in the notification bar.
5. **Offline:** open Sarah's link, then turn off the network (DevTools → Network → Offline). The yellow bar shows the last confirmed update time. Send a chat message and tap **Call me**: both are queued. Turn the network back on: the bar turns green and says 2 actions were sent.
6. **Moved pickups:** report a no-show and a walk-in. Each car whose pickup moved shows an alert with a **Text** button for the manager; nothing is texted by itself.

</details>

<details>
<summary><b>5. The guided story and the AI switch</b></summary>

1. In `#/story`, under **Technician note**, tap **Ravi's note**, then **Post note**. Bay 3 turns red: the water pump is "0 in stock", and the brake pads and rotors are "In stock · held".
2. Switch the AI off in the sidebar and post the **Misspelt** note. The keyword rules still find the water pump.
3. Post **No part named**. The stall asks for a person to check.
4. Under **Night-before check**, tap **Run check now** to see tomorrow's bookings that are missing parts.
5. **Reset demo data** in the sidebar starts again from a clean state.

</details>

**Optional: the event queue.** With Redis running (`docker compose up -d redis`) and `REDIS_URL=redis://localhost:6379/0` in `backend/.env`, start one worker per store with `python -m trust.worker --store 1` from `backend/`. Without Redis the app works the same; every step runs directly.

## Tests and proof

### Tests

```powershell
# Windows (PowerShell)
cd backend
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = "1"
python -m pytest -q
```

```bash
# macOS / Linux
cd backend
export PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
python -m pytest -q
```

Tests use their own SQLite file and switch the AI off, so they need no network or keys, and never read or write the saved Sarvam answers. The suite has **382 tests (377 run without PostgreSQL)**; the other 5 need PostgreSQL: set `TEST_POSTGRES_URL` and takes about 3 minutes. `PYTEST_DISABLE_PLUGIN_AUTOLOAD` keeps unrelated pytest plugins installed on your machine from loading.

**On every push and pull request**, [GitHub Actions](.github/workflows/checks.yml) runs three jobs: the full test suite on SQLite, the 5 row-lock and order-key tests against a real PostgreSQL 16, and a production build of the web app.

### The 30-step walkthrough, end to end

`e2e/presenter_walkthrough.py` plays **Watch the automation** in a real browser from a clean reset, taking the usual answer at every live choice, and reports pass or fail per step. A step fails if the walkthrough stops, a step takes over 4 minutes, or a caption line wouldn't fit on one line on a 1280 px wide screen.

```bash
pip install playwright && python -m playwright install chromium   # once (or it uses Google Chrome)
python e2e/presenter_walkthrough.py --url http://localhost:5173 --runs 3 --shots e2e/shots
```

Screenshots of steps 14, 20, 27 and 30 (and a live choice when one is waiting) and of the end card go to `--shots` (`--shot-steps` picks others). Run it against a test backend, not the one you present from: it resets the demo.

### How we prove it works

We replay **200 made-up stalls** (50 for each of 4 seeds) with **five methods**, from the usual way up to the strongest simple rule we could think of: always order the fastest part *and* re-plan the day with the same CP-SAT solver. Every method's plan is checked for double-booking, skills and part arrival. Fixed seeds and fixed solver work make every run give the same numbers.

| 200 stalls, 3,170 jobs | Usual way | Fastest source, no re-plan | Cheapest source + re-plan | Fastest source + re-plan | **Missing Piece** |
|---|---:|---:|---:|---:|---:|
| Idle bay hours, total | 941.8 h | 400.0 h | 267.0 h | **52.0 h** | 59.5 h |
| Promises kept | 65.0% | 64.5% | 93.6% | 93.4% | **93.7%** |
| Late minutes per stall | 1,337 | 672 | 337 | **183** | 189 |
| Cost per fix | ₹20,774 | ₹13,068 | ₹9,741 | **₹7,630** | ₹7,721 |
| Time to a ready plan | phone calls | phone calls | 1.2 s | 1.0 s | 3.5 s (compares every source's day) |

**How to read it, honestly:**
- **The big win is re-planning the day.** Ordering the fastest part but leaving the car frozen still wastes 400 idle bay hours; re-planning around it cuts that to about 52–60. Against the usual way, Missing Piece cuts idle bay hours by 94% and keeps 29 points more promises.
- **Against the strongest rule the gain is small, and it is a trade.** Missing Piece picks the same source as "fastest + re-plan" in 193 of 200 stalls. In the other 7, comparing the real days leads it to a source that keeps a promise, so it keeps **the most promises of any method**, at the cost of 14% more idle bay hours and about 1% more money in total.
- A shop that already orders the fastest part and re-plans by hand would see a small gain. A shop that phones the first supplier would see a large one.

```bash
cd backend
python -m scripts.scenarios   # about 15 minutes; writes scripts/scenario_results.md and .json
python -m scripts.scale       # solve time as the shop grows; writes scripts/scale_results.md
python -m scripts.note_eval   # notes read, misleading notes refused; writes scripts/note_eval_results.md
```

Full tables, per seed: [`scenario_results.md`](backend/scripts/scenario_results.md). The Proof tab in the guided story shows the saved run; it no longer re-runs it from the browser (a full run takes about 15 minutes).

**Scale.** The same solver on bigger generated days, with the app's 5-second limit ([`scale_results.md`](backend/scripts/scale_results.md)):

| Bays | Jobs a day | Median solve | Proven optimal | No plan found |
|---:|---:|---:|---:|---:|
| 4 | 16 | 3.6 s | 6 of 10 | 0 |
| 12 | 56 | 5.1 s (at the limit) | 0 of 10 | 0 |
| 20 | 95 | 5.1 s (at the limit) | 0 of 10 | 0 |
| 40 | 201 | 5.4 s | 0 of 10 | **10 of 10** |
| 60 | 305 | 5.9 s | 0 of 10 | **10 of 10** |

The demo day's re-plans are proven optimal (a test checks it after a no-show and a walk-in). Up to 20 bays it always returns a plan within 5 seconds: the best it found, not proven optimal; at 12 and 20 bays a few jobs were left for another day ([`scale_results.md`](backend/scripts/scale_results.md)). The busier generated days are harder: in the 200-stall run, 110 of Missing Piece's 200 plans were proven optimal. At 40 bays and above, 5 seconds isn't enough to find any plan; with 30 seconds 40 bays works and 60 bays still doesn't. A dealership that size would need a warm start from the last plan, or one plan per group of bays. See [Limits](#limits).

The lending-risk model is scored separately on 90 held-out days ([results](#lending-risk-for-sister-stores)).

## What it's worth

### The ROI calculator

Manager → **Reports** → *What it's worth a month*. Every assumption can be edited, and each one says where it came from:

| Assumption | Default |
|---|---|
| Stuck jobs a month | **from the store's last 7, 30 or 90 days** |
| Idle bay hours saved per stuck job | **from the 200-stall simulation** |
| What an hour of a bay earns · loaner car cost | **from the store's settings** |
| Cars late with Missing Piece | **from the store's promises kept** |
| Minutes of calls saved, advisor cost, cars late without it, late customers who don't come back, what a customer spends in future, running cost | assumptions, marked *change it* |

Each result shows its sum with the numbers in it, for example `74 × 4.5 h × ₹3,125` for bay time back. The results are bay time back, staff time back, loaner cars not needed and customers who come back. Together they give net value a month, how many times it covers its cost, and the days to pay for itself. Lent parts, overtime and better bay use aren't counted, so it errs low. Edits stay in that browser.

### Expected impact

Illustrative estimate for three stores, each with 2 stalled repairs a day wasting about 3 bay-hours each. We assume Missing Piece wins back 60% of that time. That is a cautious figure: in the [200-stall run](#how-we-prove-it-works) it cut idle bay hours by 94% against the usual way.

```
3.6 h a day × ₹3,125 × 26 days × 3 stores = ₹8,77,500 a month
```

| Who | What they get |
|-----|---------------|
| Dealer | ₹8,77,500 more service revenue a month, or ₹4,38,750 even at half the stalls |
| Technicians | About 280 hours a month of real work instead of waiting |
| Customers | Their car back the same day, with an honest text if plans change |

## Demo data

A made-up dealer group: **3 stores, 12 bays, 7 technicians** with skills and shifts, **31 parts**, **3 suppliers** and **21 repair orders**, plus two years of synthetic parts demand for the lending-risk model.

| Person | Role | Open as |
|---|---|---|
| Ravi | Technician, Store A (Sarah's and Noah's jobs) | `#/tech/101` |
| Carlos | Technician, Store A (Liam's F-150) | `#/tech/103` |
| Neha | Service manager, Store A | `#/manager/201` |
| Arjun | Service manager, Store B (asked about his last units) | `#/manager/202` |
| Sarah, David, Liam, Emma, Noah, Olivia, Grace | Customers | their private link, from `#/signin` |

The hero case is **RO #4521**: Sarah's 2021 Toyota RAV4 2.5L in Bay 3 for a brake job, promised at 1:00 PM. Store A has no water pump for it; Store B has one, its last. Store A's four bays are all busy in the morning, so while the pump is on its way, Bay 3 is the only bay that can take waiting work.

## API

<details>
<summary><b>All endpoints</b> (click to open)</summary>

| Method | Path | What it does |
|--------|------|--------------|
| `POST` | `/notes` | Read a tech note for an RO and return a Stall |
| `GET` | `/stalls` | Open stalls and night-before warnings |
| `POST` | `/checks/night` | Check tomorrow's bookings against stock |
| `GET` | `/board` | Today's bay board for a store |
| `GET` | `/repair-orders` | Open repair orders |
| `POST` | `/system/llm` | Switch the AI on or off |
| `GET` | `/stalls/{id}/options` | Ranked options *(Source)* |
| `GET` | `/plans/{id}/why-not` | Every source's re-planned day (pickup time, promises missed, hours late) and one sentence on why each one below #1 lost; reuses the days worked out when the options were ranked (`solved` = new solves), nothing is saved |
| `GET` | `/lend-risk` | The lending-risk model card: the history it learned from, weekday and burstiness, and its score on 90 held-out days |
| `POST` | `/plans/{id}/preview` | Before the tap: the new pickup time and who else it moves; nothing is saved *(Trust)* |
| `POST` | `/plans/{id}/approve` | The approval gate *(Trust)* |
| `GET` | `/schedule` | The store's live plan: every bay, what changed, pickup times, alerts, `spots` (where each car stands: in a bay or the waiting area), and `checked` / `violations` from the independent plan checker *(Re-plan)* |
| `GET` | `/bays/{id}/schedule` | A bay's re-planned day *(Re-plan)* |
| `POST` | `/events` | `no_show`, `walk_in`, `part_late` (`delay_hours`), `part_arrived` or `part_wrong` (`problem`: `wrong` or `damaged`) *(Re-plan)* |
| `POST` | `/repair-orders/{id}/not-today` | The manager's choice for a car that doesn't fit today: `overtime` or `tomorrow` *(Trust)* |
| `POST` | `/tech/voice` | A voice clip (base64) or typed text → the parts it names, with the transcript and its English translation; `guard` says why a note wasn't sent to the AI |
| `POST` | `/tech/report` | Log parts (and a note) for a job; the agent's pipeline runs |
| `POST` | `/tech/part-problem` | The technician reports the delivered part as `wrong` or `damaged` |
| `POST` | `/tech/part-here` | The part the manager got another way has reached the bay; the job goes on |
| `POST` | `/tech/fitted` | Tick a part as fitted (or untick a mistake); only a part at the bay can be fitted. The customer's tracker shows *Fitted* |
| `POST` | `/tech/done` | The technician's piece of a car's work is finished (or not, after all). The day is re-planned so the next piece on the car can start; after the last piece the car is ready for pickup, leaves its bay, and the customer is texted automatically |
| `GET` | `/tech/notices?seen=1` | Plan changes for the technician, with today's confirmed ones too (so a job that went to someone else stays in their day) |
| `POST` | `/tech/drop` | Hand over jobs: `ro_ids` (or `all: true`), `reason` (`other_job`, `skill`, `unwell`, `shift_end`, `other`), `note`, `go_inactive`. Re-plans the day; returns who took each job |
| `POST` | `/tech/availability` | `{"available": true}`: the technician is back and can take jobs again |
| `GET` | `/tech/jobs/{id}/history` | Everything on a job so far, newest first (marks a hand-over as seen) |
| `GET` | `/tech/notices` · `POST /tech/notices/ack` | A technician's open plan-change notices, and **Got it** (`ids`, or all) |
| `GET` | `/manager/inbox` · `POST /manager/approvals/{id}/decide` | What the agent may not do alone, and the manager's decision |
| `GET` | `/manager/reports?days=&store_id=` | 7, 30 or 90 days at any store against the period before |
| `GET` | `/manager/customers` · `/manager/ro/{id}` | Today's customers; one car's messages, approvals, parts and bill |
| `GET` | `/manager/handovers?days=` | Hand-overs with reasons, counted by reason and by technician, and who is inactive |
| `GET` | `/insights/stocking?store_id=&top=` · `POST /insights/restock` | Parts to keep on the shelf, with the formula; order the extra units |
| `POST` | `/stalls/{id}/no-source` | Nobody has the part: send home, loaner, call the supplier or escalate (follow-up task, text drafted) |
| `POST` | `/messages/preview` | The text in the customer's language, before the manager sends it |
| `POST` | `/me/approve-repair` · `/me/decline-repair` · `/me/call-me` | The customer approves, says "Not now", or asks for a call first |
| `POST` | `/me/chat` | The customer's assistant; `lang` = `en`, `hi`, `kn` or `ta` |
| `POST` | `/translate` · `GET /names` | English lines and people's names in the app language |
| `GET` | `/push/key` · `POST /push/subscribe` · `POST /push/unsubscribe` | Web Push: the server's public key, and this phone's subscription |
| `POST` | `/demo/advance` | Move the demo shop clock ahead and run any reminders that are due |
| `GET` | `/health` | Cheap liveness check for keep-alive pings (no database work) |
| `GET` | `/stream` | Server-Sent Events: a version number each time something is saved, so open screens refresh at once (polling stays as the backup) |
| `GET` | `/tech/car-moves` | Cars this technician has to move (out of a bay, into one, or to another), with the reason |
| `POST` | `/tech/car-moves/done` | The car is moved |
| `GET` | `/manager/awaited-parts` | Every part the store waits for, where each car is meanwhile, parts nobody has, what other stores still need, and moves not done |
| `POST` | `/me/wait-choice` | After "Not today" on a part the car is safe without: `home` or `leave` |
| `POST` | `/me/rebook` | Her part is here and her car is at home: `{start}`, one of the times in `GET /me/car` → `rebook.slots` |
| `POST` | `/manager/part-here` | A part nobody had came another way: the job goes on (car in the shop) or its customer is asked to pick a time (car at home) |
| `POST` | `/manager/unclaimed/{ro_id}` | A part nobody came back for: `return` (to the supplier) or `shelf` |
| `GET` | `/manager/suppliers` | Each supplier's delivery record: on time, the buffer added to its quoted times, damaged or wrong deliveries |
| `POST` | `/demo/reset` | Start the demo day again from the seed: 10:15 AM, the clock running. Returns 423 while someone else's walkthrough runs, and 401 without `X-Demo-Token` when `DEMO_ADMIN_TOKEN` is set (the same for the clock, Director and AI-switch endpoints) |
| `GET` | `/demo/preflight` | What would stop a walkthrough: `APP_URL` empty, on localhost or not answering, or the AI switched off |
| `POST` | `/demo/booked-check?ro_id=` | Skip the clock to a booked job's parts check (its start minus the lead time) and run it now |
| `POST` | `/demo/clock/pause` · `/demo/clock/resume` | Hold the shop clock (also the walkthrough's heartbeat), and let it run again |
| `GET` | `/demo/sarvam-usage?reset=` | Sarvam requests since start-up: saved answers reused, and real calls, by kind |
| `POST` | `/payments/order` · `/payments/verify` · `/payments/failed` | Razorpay test checkout: open an order, check the signature, and report a failure (checked with Razorpay first) |

The full contracts, including the Stall and Option objects, are in [docs/04-api-contracts.md](docs/04-api-contracts.md).

</details>

## Technology

| Component | Technology |
|-----------|------------|
| Backend | Python, FastAPI, SQLAlchemy |
| Database | PostgreSQL (SQLite for tests and quick looks) |
| AI | LLM with tool calling (Gemini via `google-generativeai`, or OpenAI), keyword fallback, and a guard on every prompt and answer |
| Indian languages | Sarvam: speech-to-text (`saaras`), translation (`mayura`), transliteration of names |
| Optimisation | Google OR-Tools CP-SAT |
| Forecasting | Negative-binomial demand model in plain Python, no extra packages |
| Events | Redis Streams |
| Scheduling | APScheduler (night-before check at 7 PM, booked-job parts an hour before each start, checks for due reminders every 30 seconds); jobs pause while a demo reset runs |
| Payments | Razorpay (test mode) |
| Vehicle data | NHTSA VIN decoder |
| Frontend | React, Vite (each app loaded on demand, so the landing page is a 62 kB gzip download), installable PWA with Web Push; Motion for the service floor's moves, the banners and the drawer |
| Hosting and CI | Vercel (web app), Azure App Service B1 (API), GitHub Actions |

## Repository layout

```
missing-piece/
├── backend/
│   ├── main.py            FastAPI app, start-up seeding, 7 PM night check
│   ├── models.py          database tables
│   ├── schemas.py         API contracts (Stall, Option, …)
│   ├── seed.py            demo dealer group
│   ├── spot/              note reader, VIN fitment, stock check, night check
│   ├── source/            options, cost scoring, day-first choice, stock locks, why not the others,
│   │                      supplier reliability and rush, no-source choices, booking a car back in
│   ├── lend_risk/         synthetic demand history, its generator, the lending-risk model
│   ├── replan/            OR-Tools scheduler, independent plan checker, events, what changed and why,
│   │                      where each waiting car stands (spots)
│   ├── trust/             approval gate, audit, texts, translation, reminders, queue
│   ├── workflow/          role apps' API, agent pipeline, voice, chat, hand-over, notices, push
│   ├── customer/          customer texts and their translations
│   ├── sarvam_cache.py    saved Sarvam answers, reused for the same input
│   ├── ai_guard.py        refuses misleading notes, removes personal data, checks AI answers
│   ├── demo_guard.py      presenter lock, presenter token and auto reset for a shared demo
│   ├── scripts/           evidence: scenarios (5 methods, 200 stalls), scale, note evaluation
│   └── tests/             382 tests (377 run without PostgreSQL); tests/data has the misleading and fresh note sets
├── frontend/
│   ├── public/            app manifests, icons, service worker
│   └── src/
│       ├── components/    icons, car and puzzle-piece drawings, phone status bar and banners, chimes
│       ├── screens/       the guided story (Stuck, Found, Moving, Trust) and the service floor
│       └── roles/         landing page, How to Use, sign-in, live view and its Director bar,
│                          technician, manager (rail, bell, toasts), customer (tracker, receipt),
│                          reports, ROI, translations
├── e2e/                   the 30-step walkthrough played in a real browser
├── docs/                  full project documentation (11-deployment.md: hosting; screenshots/: the README gallery)
├── .github/workflows/     CI: tests, PostgreSQL tests and the web app build on every push
├── render.yaml            the API as a Render free web service (too little CPU for a live demo)
└── docker-compose.yml     PostgreSQL and Redis for local development
```

## What's built

| Stage | State |
|-------|-------|
| Foundation: repo, database schema, seed data, app shell, API contracts | Done |
| **Spot**: note reading, VIN fitment, stock check, night-before check, Stuck screen | Done, 11 tests |
| **Source**: options, scoring, stock locks, order keys, AI explanation, Found screen | Done, 33 tests (5 need PostgreSQL) |
| **Re-plan**: OR-Tools scheduler, one job per skill, pinned jobs, approval re-plan, no-shows, walk-ins, late parts, Moving screen | Done, 41 tests |
| **Follow-through**: impact-based auto-approve, automatic texts, translated texts and apps, approve in the app, reminders and call tasks, part delivered to the bay, wrong or damaged parts | Done |
| **Trust**: approval gate (all-or-nothing), knock-on preview, audit log, overtime-or-tomorrow choice, Redis Streams queue, fail-safe AI, stocking tips, scenario test | Done, 22 tests |
| **Proof and safety**: day-first choice of the winning source, independent plan checker, AI guard (misleading notes refused, personal data removed), 200-stall scenarios against four baselines, scale benchmark | Done, 112 tests |
| **Hosting**: GitHub Actions CI, deployment plan (Vercel + Azure App Service), shared-demo guards, code-split web app | Done, 13 tests |
| **People and phones**: hand-over with reasons and a report, inactive technicians, installable apps with Web Push, tablet layout, pickup-text debounce, offline customer page | Done |
| **Showing its working**: why not the other sources, lending risk from a demand model, plan-change notices, ROI calculator | Done |
| **Front door**: animated landing page, How to Use with 27 walkthroughs | Done |
| **Where cars stand**: bay holds and roll-outs, "Not today", awaited parts, daily reminders to every store | Done, 12 tests |
| **After the part is found**: booking a car at home back in, parts nobody comes back for, supplier reliability, rush delivery | Done, 15 tests |
| **Presenting**: 30-step walkthrough in four acts with live choices, held shop clock, preflight, end card from the event log, saved Sarvam answers, end-to-end browser test | Done, passes 3 runs in a row |

## Limits

What Missing Piece does not prove yet, so the numbers above are read the right way.

**The data**
- **The dealer group is made up.** 3 stores, 12 bays, 7 technicians, 31 parts, 3 suppliers and 21 repair orders. No public dataset of dealer repair orders, bays or multi-store stock exists. The numbers compare methods; they don't predict a dealer's savings.
- **Parts demand is synthetic too.** The lending-risk model is scored on held-out days of data we generated ourselves, with patterns we put in. So the Brier score shows the model learns those patterns, not that it would be right on a real store. It reads a standard DMS parts-sales export, so this is the first thing to swap.
- **The supplier delivery record is seeded too.** Supplier C's late and damaged deliveries are made up so the reliability rules have something to show; in a real shop they'd come from the DMS receiving history. Return windows (30 days, 14 for Supplier C) and rush fees are illustrative.
- **Booking back in looks at bookings, not the solver.** The offered times come from free technician and bay time (today's plan, and the bookings on later days), not from a full re-plan of each future day; today's booking is re-planned straight away, a later day's when that day comes.
- **Prices, distances, delivery times and the ₹3,125 idle-bay hour are illustrative.** Delivery times are single values, not ranges. Real shuttles and vendor runs leave at set times.

**The 200-stall test**
- **Against the strongest simple rule (fastest part + re-plan) the gain is small, and it is a trade:** 0.3 points more promises kept (93.7% against 93.4%), for 14% more idle bay hours and about 1% more cost. Most of the gain over the usual way comes from re-planning the day, which a shop could also do by hand.
- **One generator:** 4 bays, one stall a day, parts that arrive exactly when quoted, no second stall and no customer changes.
- **The 20 labelled notes and 33 fresh notes were written by us,** not by an outside technician. The AI's 20/20 on the labelled notes was measured on 5 Dec 2026. On 7 Dec Gemini replied too slowly for the 3-second limit on about half the notes, so the keyword rules read them; that is the fail-safe working, but the AI's own score depends on the provider's speed that day.

**The planner**
- **It doesn't scale to big dealerships yet.** With the app's 5-second limit it finds a plan for up to 20 bays (not proven optimal from 12 bays up) and none at 40 or 60 bays. Warm-starting from the last plan, or planning groups of bays separately, are the next steps.
- **It plans one day at a time,** in 15-minute slots. Work that doesn't fit today is flagged, not planned into tomorrow.
- **Several missing parts at once** are chosen one part at a time, with the others held at their best, until the choice stops changing. That is a good answer, not a search over every combination.
- **Choosing by the day makes the first options load slower** (about 100 to 180 ms on a laptop, much more on a free 0.1-CPU server), because every source's day is solved before #1 is picked.

**The AI guard**
- **The instruction patterns are rules, not a model.** A reworded attack could get past them; the answer checks, VIN fitment and the manager's approval are still there behind them. A refused note still goes to the keyword rules, so a misleading note that names a real part can still produce that part for a person to approve.
- **Speech audio and Sarvam Translate's customer texts aren't redacted,** because audio can't be and the texts must arrive whole.

**The demo, not a product**
- **There's no real sign-in.** `#/signin` picks a person with no password. Customer links are random codes, but anyone can open any staff screen.
- **One shared demo day for every visitor.** The presenter lock and token stop judges resetting each other, but they see each other's changes.
- **There's no live link to a dealer system or supplier.** Stock, orders and deliveries come from the seed and from what people tap. A part is "arrived" only when someone checks it in.
- **The hosted demo forgets on a redeploy.** The API keeps its data in SQLite on the Azure app, and a new deploy or a settings change restarts it on the seeded morning (see [the deployment plan](docs/11-deployment.md)). It runs on student credit (about ₹1,093 a month of a $100 allowance), so it isn't meant to stay up for good.
- **Texts go to the in-app customer page and Web Push, not real SMS.** Payments run in Razorpay test mode only.
- **The AI uses outside services** (Gemini or OpenAI for notes and wording, Sarvam for voice and translation). Without keys, keyword rules and hand-written templates take over, which covers fewer phrasings and fewer languages. Gemini is called through `google-generativeai`, which Google has deprecated; moving to `google-genai` needs newer `pydantic` and `httpx` first.

**Testing**
- **The 382 backend tests (377 run without PostgreSQL) and the web app build run on every push.** The 30-step browser walkthrough doesn't: it needs a running backend, the AI switched on and a public `APP_URL`, so it is run by hand.

## Future scope

- Live integration with the dealer management system and supplier inventories
- Dealers outside the group as a source, when no sister store or supplier has the part
- A payment-type rule: aftermarket parts only on customer-paid jobs, never on warranty or insurance work
- Training the lending-risk model on a real DMS parts-sales export, with each store's actual delivery days
- Moving idle stock between stores before it is needed
- A deposit or pre-authorisation for expensive special-order parts, taken in the customer app
- Hand-over with shift rosters: suggest who to call in when nobody free has the skill
- Offline for the technician too: queue voice reports in the bay when the Wi-Fi drops

## Documentation

Everything else is in [`docs/`](docs/README.md): architecture and data diagrams, the API contracts, the technical design specification, the UI guide, the setup runbook, the test plan, the demo script and the decision log.

---

<div align="center">

**Maths decides. AI explains. People approve what matters.**

*Missing Piece: making every service bay count.*

</div>
