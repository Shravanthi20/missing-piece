import React, { useEffect, useState } from "react";
import { Icon } from "../components/Icons.jsx";
import { useT } from "./i18n.jsx";
import "./welcome.css";

/**
 * #/how: step-by-step walkthroughs that exercise every flow and edge case in the demo. Each one
 * says where to go, what to tap, and what you should see, so anyone can check the app end to end.
 */

/** The small "How to use" button used on the landing and sign-in pages. */
export function HowToUseButton({ className = "btn btn-ghost" }) {
  const { t } = useT();
  return (
    <a className={className} href="#/how">
      <Icon.Search width={15} height={15} /> {t("How to use")}
    </a>
  );
}

// Who is acting in a step. Live demo shows all three: technician left, manager middle, customer right.
const WHO = {
  any: { label: "Any page", cls: "any" },
  ravi: { label: "Ravi · technician", cls: "tech" },
  carlos: { label: "Carlos · technician", cls: "tech" },
  neha: { label: "Neha · manager, Store A", cls: "mgr" },
  arjun: { label: "Arjun · manager, Store B", cls: "mgr2" },
  sarah: { label: "Sarah · customer", cls: "cust" },
  olivia: { label: "Olivia · customer", cls: "cust" },
  story: { label: "Guided story", cls: "story" },
  api: { label: "API", cls: "any" },
};

const RESET = ["any", "Start clean: **Reset demo data** (bottom of the sign-in page, or Guided story → **Demo** → **Reset demo data**)."];
const LIVE = ["any", "Open **Live demo** (`#/live`): Ravi on the left, the manager in the middle (pick Neha or Arjun at the top of that pane), Sarah on the right."];
const PUMP = ["ravi", "On Sarah's **Brake job** (Bay 3) tap **Report a missing part** → **Water Pump** → **Send to Missing Piece**. The part shows *Finding it…*."];

const GROUPS = [
  {
    id: "start",
    title: "Getting around",
    items: [
      {
        title: "The pages and the demo controls",
        proves: "Where everything is.",
        steps: [
          ["any", "`#/` is this landing page, `#/signin` signs in as one person (no password), `#/live` shows all three roles side by side, `#/story` is the guided single-screen walkthrough."],
          ["any", "On a computer, the technician and customer apps open inside a phone frame. **Tablet view** (or `#/tech/101/full`) shows the two-column bay tablet."],
          ["neha", "The clock in the manager's header is the **demo time**. On the Live demo, the **Director** bar under the page header makes things happen at Store A: a part runs late, arrives or turns out wrong or damaged, a walk-in, a no-show, **+15 min** on the shop clock (to fire reminders that would normally take a quarter of an hour), and sample technician notes. The manager's own screen has none of these, as in the real product."],
          ["neha", "**Today** opens on **Dispatch**: one row per technician across the shift, each job a block (RO · op code · hours), with their booked hours against the shift. A job the last re-plan moved keeps a dashed outline where it was. Tap a block for the customer. **Floor** shows each car where it is, coloured by status; **Day plan** is the bay timeline."],
          RESET,
        ],
        see: ["Sarah's car back in Bay 3, nothing ordered, every walkthrough below starts from the same place."],
        links: [["Live demo", "#/live"], ["Sign in", "#/signin"], ["Guided story", "#/story"]],
      },
    ],
  },
  {
    id: "lending",
    title: "Lending between stores and approvals",
    items: [
      {
        title: "Store B's last unit: Store B agrees, the plan continues",
        proves: "Another store's last unit is never taken without its manager. Each manager sees what's at stake for them.",
        steps: [
          RESET,
          LIVE,
          PUMP,
          ["any", "Store B is the cheapest source, but it has only **one** water pump left, so the agent asks Store B first. Nothing is ordered."],
          ["arjun", "The middle pane switches to Arjun. **Needs you** shows *Send your last water pump to Store A?* with his own risk: *If you send it: model 5% chance you run short before your next delivery in 3 days. Last year: 31 of 365 spells ran short.* The figures move a little with the season and weekday."],
          ["arjun", "Tap **Send it**."],
          ["neha", "Switch the middle pane to Neha. Her request *Sarah · Water Pump: Store B* says why it needs her: Sarah would be late, and it's new work Sarah hasn't agreed to. *This also moves…* lists anyone else whose pickup changes."],
          ["neha", "Under *every way to get it*, each source shows its pickup time, its **Lending risk**, and for the losers a **Why not** line (Supplier A: customers would wait longer and it costs ₹9,875 more)."],
          ["neha", "Tap **Approve & ask Sarah**. The text opens: read it (Sarah's language is shown too) and tap **Send text**."],
          ["sarah", "Her page shows the water pump with **Approve**, **Not now** and **Call me**. Tap **Approve**."],
        ],
        see: [
          "Before Sarah answers: the pump is **held** at Store B, not shipped. Ravi's phone says *Waiting for Sarah to approve the water pump. Carry on with the brake job*. On the manager's Today, the pump work is drawn dashed.",
          "After Sarah approves: the transfer ships, Ravi's part row becomes *On the way*, and the Activity log says *Sarah approved: transfer from Store B sent*.",
        ],
        links: [["Open Live demo", "#/live"]],
      },
      {
        title: "Store B keeps its last unit: the plan picks the next source",
        proves: "A refusal never stalls the job. The agent moves to the next source and says why.",
        steps: [
          RESET,
          LIVE,
          PUMP,
          ["arjun", "On *Send your last water pump to Store A?* add a note if you like and tap **Keep it here**."],
          ["neha", "Switch to Neha. The request now starts with *Store B - Sister Store kept its last water pump, so the plan now uses Supplier A (₹18,250, arrives …)*. Store C has none, so Supplier A is next."],
          ["neha", "Approve as usual (**Approve & ask Sarah**). Store B is not asked again for this car."],
        ],
        see: ["The switch is in the Activity log (*source switched*) with the reason.", "Sarah's later text gives Supplier A's honest ready time."],
        links: [["Open Live demo", "#/live"]],
      },
      {
        title: "A manager picks another store's last unit by hand",
        proves: "The rule holds from every screen, not only the agent's.",
        steps: [
          RESET,
          ["story", "**Stuck** → **Ravi's note** → **Send note**, then open **Found**."],
          ["story", "Store B is selected as best. Tap **Approve**."],
          ["story", "You get *Store B has only one water pump left, so Arjun Mehta has been asked first. Approve again once they agree, or pick another source.* Tap **Approve** again before Arjun answers: *Still waiting for Arjun Mehta to agree…*"],
          ["arjun", "Sign in as Arjun (`#/manager/202`) and tap **Send it** or **Keep it here**."],
          ["story", "Back on Found: after **Send it**, **Approve** goes through. After **Keep it here**: *Arjun kept Store B's last water pump. Pick another source.*"],
        ],
        see: ["An approval never falls back onto another store's last unit by itself."],
        links: [["Guided story", "#/story"], ["Arjun", "#/manager/202"]],
      },
      {
        title: "Unsafe to lend: a store that would run short itself",
        proves: "Lending risk comes from a demand model, and a risky lender is ranked below safe sources.",
        steps: [
          RESET,
          ["carlos", "Open Carlos (`#/tech/103`). On Liam's **Battery Replacement** (2020 Ford F-150) tap **Report a missing part** → **Brake Rotors** → **Send to Missing Piece**."],
          ["neha", "Open Neha (`#/manager/201`). The request lists Store B first, then **Supplier A (rush) ₹8,500** (the ₹1,000 rush fee pays for itself), then **Supplier A ₹12,188**, then **Store C ₹10,719**. Store C is cheaper than Supplier A's standard delivery but ranked last."],
          ["neha", "Store C carries **Lending risk 30%** in red and *Why not: Unsafe to lend: model 30% chance Store C runs short itself before its next delivery. Last year: 157 of 365 spells ran short.*. A Ford taxi fleet services at Store C and eats brake parts."],
        ],
        see: ["Store B's chip shows a near-zero risk: it has three and sells few.", "`GET /lend-risk` shows the model's check on 90 held-out days."],
        links: [["Carlos", "#/tech/103"], ["Neha", "#/manager/201"]],
      },
      {
        title: "Why not the other sources",
        proves: "Every loser is judged on a real re-plan of the day, not just its price.",
        steps: [
          RESET,
          ["story", "**Stuck** → **Ravi's note** → **Send note** → **Found**."],
          ["story", "Under each source: *Car ready <time>* and how many promised pickups it misses. Under Supplier A: *Why not: Customers would wait 2 hours longer past their promised times, and it costs ₹9,875 more.*"],
          ["story", "Supplier B has no delivery time: *its effect on the day can't be worked out until someone calls the supplier* (never guessed)."],
        ],
        see: ["If a lower-ranked source would keep more promises, it's marked **Worth a look** instead."],
        links: [["Guided story", "#/story"]],
      },
      {
        title: "The agent approves on its own (and only then)",
        proves: "It acts alone only when nothing changes for anyone.",
        steps: [
          RESET,
          ["ravi", "On Noah's **Brake job** (Bay 1), report **Brake Pads**."],
          ["neha", "Nothing appears in Neha's Needs you: the pads are for the job Noah booked, a sister store has them, the car stays on time, and nobody else moves."],
        ],
        see: ["Activity log: *Auto-approved* with the reason.", "Noah gets an automatic text in his language: still on time.", "Compare Sarah's water pump: new work and late, so it always goes to Neha."],
        links: [["Live demo", "#/live"]],
      },
    ],
  },
  {
    id: "customer-yes",
    title: "The customer's yes",
    items: [
      {
        title: "The customer says Not now",
        proves: "Declined work is released and remembered. The car is usually ready sooner, and the customer is told.",
        steps: [
          ["any", "Run *Store B agrees* above up to **Send text**."],
          ["sarah", "Tap **Not now**. A warning explains what can happen without the repair; confirm with **Yes, not now**."],
        ],
        see: [
          "Store B's pump goes back on its shelf (Arjun sees *No longer needed*). The pump comes off the plan and the bill.",
          "The day is re-planned. Sarah gets a plain text with her earlier time (*Thanks for letting us know…*).",
          "It's saved on her car as deferred work, with a reminder.",
        ],
        links: [["Live demo", "#/live"]],
      },
      {
        title: "The customer doesn't answer",
        proves: "Nothing waits forever: reminder, call task, then the hold is released.",
        steps: [
          ["any", "Run *Store B agrees* up to **Send text**, and don't answer as Sarah."],
          ["any", "On the Live demo's **Director** bar tap **+15 min**: Sarah gets a reminder in her language."],
          ["any", "**+15 min** again (30 min): a *Call Sarah* task appears in Neha's **Customers**."],
          ["any", "**+15 min** again (45 min): the held pump is released, only the brake job goes ahead, and Sarah is told she can still ask for it."],
        ],
        see: ["If Sarah taps **Approve** at any point, the reminder and call task close by themselves."],
        links: [["Live demo", "#/live"]],
      },
      {
        title: "New work whose part is on our own shelf",
        proves: "Even with the part in stock, nothing is fitted or billed before the customer agrees.",
        steps: [
          RESET,
          ["ravi", "On Sarah's brake job, report **Alternator** (Store A has it)."],
        ],
        see: ["Ravi is told it's on the shelf and set aside, and not to fit it yet.", "Neha gets an *Ask the customer* card. Sarah's page asks her, and the bill changes only when she taps **Approve**."],
        links: [["Live demo", "#/live"]],
      },
    ],
  },
  {
    id: "wrong",
    title: "When things go wrong",
    items: [
      {
        title: "The manager rejects the fix",
        proves: "A rejection is never a silent stall: the manager chooses what happens instead.",
        steps: [
          ["any", "Run *Store B agrees* until Neha's request appears."],
          ["neha", "Tap **Reject**, then **Not today** or **I'll get the part myself** (a follow-up deadline for Neha, reminded every day)."],
          ["sarah", "After *Not today*: Sarah's page asks **Take it home** or **Leave it here** (a part the car is unsafe without: it stays, no choice)."],
        ],
        see: [
          "After *Not today*: Ravi is told not to fit it; the water pump is saved as recommended work, or waits for the part if Sarah leaves the car.",
          "After *I'll get the part myself*: the car keeps its bay for up to a day (unless another car needs it), and Ravi gets an **It's here** button.",
          "Neha's **Awaited parts** panel lists every part on its way, every part nobody has, and which cars someone still has to move.",
        ],
        links: [["Live demo", "#/live"]],
      },
      {
        title: "The part arrives",
        proves: "The loop closes on the bay floor.",
        steps: [
          ["any", "Get a part on its way (*Store B agrees* through Sarah's **Approve**, or Noah's brake pads)."],
          ["any", "Live demo → **Director** → **Part arrived** → pick the part."],
        ],
        see: ["Ravi's phone: a banner slides down, *Water pump delivered to Bay 3*. Sarah's tracker moves to *Being fitted*.", "On Neha's Service floor a puzzle piece snaps onto the car and it shows *Ready to fit*.", "Checking the same part in twice is refused."],
        links: [["Live demo", "#/live"], ["Neha", "#/manager/201"]],
      },
      {
        title: "A wrong or damaged part",
        proves: "A bad part is returned or written off, that source is never offered again for this car, and a new one is found.",
        steps: [
          ["any", "Get a part delivered to the bay (above)."],
          ["ravi", "On the job, under the green banner, *Something wrong with it?* → **Wrong part** or **Damaged**. (Or Live demo → **Director** → **Wrong / damaged**.)"],
        ],
        see: ["Ravi gets a red *Don't fit it* warning.", "The agent picks another source under the usual approval rules and the customer gets the new time.", "Stock is corrected: a wrong part goes back, a damaged one is written off."],
        links: [["Live demo", "#/live"]],
      },
      {
        title: "A part is running late, and the car can't be finished today",
        proves: "Nobody is texted a bad time: the manager chooses first.",
        steps: [
          ["any", "Get a part on its way (*Store B agrees* through Sarah's **Approve**)."],
          ["any", "Live demo → **Director** → **Part late** → pick the part (2 hours late)."],
          ["neha", "If the rest of the job no longer fits today, Today asks: **Stay late (up to 2 h overtime)** or **Finish tomorrow**."],
        ],
        see: ["No text is sent until Neha chooses. Then the text opens with the real time (*ready tomorrow at …*) for her to check and send.", "If it still fits today, the day is simply re-planned and the new time is shown."],
        links: [["Live demo", "#/live"], ["Neha", "#/manager/201"]],
      },
      {
        title: "Nobody has the part",
        proves: "Never an empty list: five choices, each with a follow-up deadline.",
        steps: [
          RESET,
          ["carlos", "Open Carlos (`#/tech/103`). On Olivia's **Brake Job** (2021 Subaru Outback) tap **Report a missing part** → **Water Pump** → **Send to Missing Piece**. No store has the Outback's water pump and no supplier lists it."],
          ["neha", "Neha gets a **No source found** card (also on Found) with: send home and rebook (only if the car is safe to drive), keep the car with a loaner, call the supplier, escalate to the manufacturer, or Not today."],
        ],
        see: ["Each choice creates a follow-up task with a deadline, and Neha is reminded if it passes.", "Olivia is promised when she'll hear next, never a made-up arrival date.", "Walkthrough steps 19 to 22 play this live."],
        links: [["Carlos", "#/tech/103"], ["Neha", "#/manager/201"]],
      },
      {
        title: "The part arrives for a car at home",
        proves: "A car at home isn't planned into a bay: its customer picks a time, and a part nobody comes back for goes back in time.",
        steps: [
          ["neha", "From the case above, choose **Send home and rebook when it arrives**, and send the text. Finish Olivia's brake job on Carlos's phone and mark her car handed over: Awaited parts keeps the pump."],
          ["neha", "When the pump turns up, tap **Part is here** on its row in **Awaited parts**."],
          ["olivia", "Her page shows **Your water pump is here** with three free times. One tap books the car in."],
          ["neha", "If she doesn't pick, a **Call Olivia** task appears after 4 hours. Close to the supplier's return window, the row offers **Return it** or **Put it on the shelf**."],
        ],
        see: ["Awaited parts shows the part as *Here*, then *Booked* with the time and bay.", "Today's booking is re-planned straight away; nothing is planned while the car is at home.", "Walkthrough steps 26 and 27 play this live; `tests/test_rebook.py` covers every branch."],
        links: [["Carlos", "#/tech/103"], ["Neha", "#/manager/201"]],
      },
      {
        title: "Late suppliers and rush delivery",
        proves: "A supplier is trusted as far as its own deliveries go, and rush is paid for only when it saves more than it costs.",
        steps: [
          ["neha", "Open **Parts** → **Supplier record**: Supplier C was late 3 times in 6 and sent a damaged alternator, so 1 hour is added to its quoted times. Supplier A is on time 9 times in 10 and used as quoted."],
          ["any", "Report the Ford's brake rotors (or the Honda's alternator): the options include **Supplier A (rush)** with *Rush costs ₹1,000 more and arrives 1.5 hours sooner… so it pays for itself*, and Supplier C's option explains its added hour."],
        ],
        see: ["Every late, damaged or wrong delivery in the demo goes on the record, so the numbers move as the day goes on."],
        links: [["Neha", "#/manager/201"]],
      },
    ],
  },
  {
    id: "floor",
    title: "The technician and the day's plan",
    items: [
      {
        title: "Hand a job over, or go inactive",
        proves: "A technician who can't carry on never strands a job.",
        steps: [
          RESET,
          ["ravi", "Open Ravi (`#/tech/101`). On Sarah's brake job tap **Hand over**, pick *Pulled onto other urgent work*, add a note, **Hand over**. The toast names who took it."],
          ["any", "Open that technician (e.g. `#/tech/103` for Carlos): the job has a *Handed over by Ravi* banner. Tap it to see everything so far."],
          ["neha", "**Today** lists it under *Jobs handed over today*. **Reports** counts it by reason."],
          ["ravi", "**Hand over all & go inactive** empties his list and shows **I'm back**. Tap it to take new jobs again."],
        ],
        see: ["A handed-over job never comes back to Ravi that day.", "If nobody free has the skill, the job is left unassigned and flagged to Neha."],
        links: [["Ravi", "#/tech/101"], ["Carlos", "#/tech/103"]],
      },
      {
        title: "A plan change reaches every technician",
        proves: "The floor knows when the plan moved, and the manager knows who hasn't seen it.",
        steps: [
          RESET,
          ["any", "Live demo → **Director** → **No-show** → pick **David**."],
          ["ravi", "Open `#/tech/101/full`: *Your plan changed*, with old → new bay and time (or *New for you* / *Off your list · now with …*) and the reason."],
          ["neha", "Under *Needs you*, the technicians who haven't seen a plan change show as initials with a count. Open it for each technician, what changed, and since when."],
          ["ravi", "Tap **Got it** (or **Got it, all**). He drops off Neha's list and *seen today* goes up."],
        ],
        see: ["A move that undoes itself before the technician looks leaves no notice.", "A job handed over is announced by the hand-over banner, not twice."],
        links: [["Neha", "#/manager/201"], ["Ravi (tablet)", "#/tech/101/full"]],
      },
      {
        title: "No-shows, walk-ins and earlier pickups",
        proves: "The day re-plans itself, and the manager is told whose pickup moved.",
        steps: [
          ["any", "Live demo → **Director** → **Walk-in** → pick a job and car → **Fit the walk-in in**."],
          ["neha", "Mark a no-show too. Watch the **Service floor**: the cars move one at a time to their new places, a faded outline stays where each one was, and a line says what changed. Jobs already under way stay pinned."],
        ],
        see: [
          "A pickup that moves because of another car, earlier or later, shows as an alert with a **Text** button: the manager sends it.",
        ],
        links: [["Live demo", "#/live"], ["Neha", "#/manager/201"]],
      },
      {
        title: "Speak the missing parts",
        proves: "Voice in four languages, checked before anything is logged.",
        steps: [
          ["ravi", "On a job tap **Speak the missing parts** and say, for example, *वाटर पंप लीक हो रहा है और ब्रेक पैड भी घिस गए हैं*. (Needs `SARVAM_API_KEY`; otherwise type in the box.)"],
          ["ravi", "The **You said** card shows the words as heard and in English, then each part with approve and retry. Use **Approve all** or **Retry all**."],
        ],
        see: ["Parts that don't fit the car, aren't known or were already reported are flagged and never logged."],
        links: [["Ravi", "#/tech/101"]],
      },
    ],
  },
  {
    id: "customer",
    title: "The customer's side",
    items: [
      {
        title: "Tracking page, chat and a person",
        proves: "The customer always knows, and a person is one tap away.",
        steps: [
          ["sarah", "Open Sarah from the sign-in page (her private link, `#/c/<code>`). She sees her ready time, texts and the bill."],
          ["sarah", "In **Chat** ask *Why is it late?*, then tap **Talk to a person**."],
          ["neha", "**Customers** → Sarah: reply, log the call, change the bill, then **Mark as sorted: hand back to the assistant**."],
          ["sarah", "**Bill** → **Pay** opens the Razorpay test checkout once the test keys are in `backend/.env` (no real money moves)."],
        ],
        see: ["A discount after she has paid shows the refund due, on both sides."],
        links: [["Sign in", "#/signin"]],
      },
      {
        title: "The connection drops",
        proves: "The customer page keeps working offline.",
        steps: [
          ["sarah", "Open Sarah's page, then go offline (DevTools → Network → Offline, or airplane mode)."],
          ["sarah", "A yellow bar shows the last confirmed update time. Send a chat message and tap **Call me**: both are queued."],
          ["sarah", "Go back online."],
        ],
        see: ["The bar turns green and says 2 actions were sent, in order. Anything the server no longer accepts is dropped with a message."],
        links: [["Sign in", "#/signin"]],
      },
      {
        title: "Her own language",
        proves: "Every technician and customer screen translates, and times are never mistranslated.",
        steps: [
          ["any", "Switch the language at the top to **தமிழ்** (or हिन्दी, ಕನ್ನಡ). It carries across every open app."],
          ["neha", "Write a text in English: Neha sees both versions before **Send text**."],
          ["sarah", "Sarah reads it in Tamil and can tap **Show English**."],
        ],
        see: ["Names are transliterated (Ravi → ரவி).", "A translation that drops or changes a clock time is thrown away and the hand-written template is used."],
        links: [["Live demo", "#/live"]],
      },
      {
        title: "Install the apps and get notifications",
        proves: "The technician and customer apps behave like phone apps.",
        steps: [
          ["any", "On a phone (through an HTTPS tunnel) or desktop Chrome at `localhost`, tap **Install app**, then **Turn on notifications**."],
          ["neha", "Send Sarah a text, or re-plan Ravi's job."],
        ],
        see: ["The message, or *Your plan changed*, appears in the phone's notification bar with the app closed."],
        links: [],
      },
    ],
  },
  {
    id: "proof",
    title: "AI, numbers and proof",
    items: [
      {
        title: "The AI switched off",
        proves: "The maths still works without the AI.",
        steps: [
          ["story", "**Demo** → **AI switch** off. Under *Technician's note* post **Misspelt** (*watr pump leakng*)."],
          ["story", "Post **No part named**: the stall asks a person to check."],
          ["story", "Tap **Check tomorrow's bookings** to see tomorrow's cars missing a part."],
        ],
        see: ["Keyword rules still find the water pump, and the card says who read the note and why."],
        links: [["Guided story", "#/story"]],
      },
      {
        title: "Reports, the full record and what it's worth",
        proves: "Every number has a source and every step a reason.",
        steps: [
          ["neha", "**Reports**: 7, 30 or 90 days for any store against the period before, with **Table** under every chart."],
          ["neha", "*Full record*: one log filterable by car, who acted and type."],
          ["neha", "*What it's worth a month*: change any assumption, and each result shows its sum. **Reset** returns to the store's own figures."],
        ],
        see: ["Assumptions say where they come from: your last N days, the 50-stall simulation, the store's settings, or *change it*."],
        links: [["Neha", "#/manager/201"]],
      },
    ],
  },
];

/** `code` and **bold** inside step text */
function Rich({ text }) {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*)/g);
  return parts.map((p, i) => {
    if (p.startsWith("**")) return <b key={i}>{p.slice(2, -2)}</b>;
    if (p.startsWith("`")) return <code key={i}>{p.slice(1, -1)}</code>;
    if (p.startsWith("*") && p.length > 2) return <em key={i}>{p.slice(1, -1)}</em>;
    return <React.Fragment key={i}>{p}</React.Fragment>;
  });
}

function Walkthrough({ w, n, open, onToggle }) {
  return (
    <article className={`how-item ${open ? "open" : ""}`} id={`w${n}`}>
      <button className="how-item-head" onClick={onToggle} aria-expanded={open}>
        <span className="how-n">{n}</span>
        <span className="how-item-title">
          <strong>{w.title}</strong>
          <small>{w.proves}</small>
        </span>
        <Icon.Chevron width={18} height={18} />
      </button>
      {open && (
        <div className="how-body">
          <ol className="how-steps">
            {w.steps.map(([who, text], i) => (
              <li key={i}>
                <span className={`how-who how-who-${WHO[who].cls}`}>{WHO[who].label}</span>
                <span>
                  <Rich text={text} />
                </span>
              </li>
            ))}
          </ol>
          <div className="how-see">
            <strong>
              <Icon.Check width={15} height={15} /> You should see
            </strong>
            <ul>
              {w.see.map((s, i) => (
                <li key={i}>
                  <Rich text={s} />
                </li>
              ))}
            </ul>
          </div>
          {w.links.length > 0 && (
            <div className="how-links">
              {w.links.map(([label, href]) => (
                <a key={href} className="wl-btn ghost sm" href={href}>
                  {label} <Icon.Arrow width={13} height={13} />
                </a>
              ))}
            </div>
          )}
        </div>
      )}
    </article>
  );
}

/** Smooth-scroll to an element; if the browser doesn't animate (background tab, some webviews), jump there. */
function goTo(id) {
  const el = document.getElementById(id);
  if (!el) return;
  const reducedMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  const y0 = window.scrollY;
  el.scrollIntoView({ behavior: reducedMotion ? "auto" : "smooth", block: "start" });
  setTimeout(() => {
    if (window.scrollY === y0 && Math.abs(el.getBoundingClientRect().top) > 80) el.scrollIntoView({ block: "start" });
  }, 400);
}

export default function HowToUse() {
  let counter = 0;
  const numbered = GROUPS.map((g) => ({ ...g, items: g.items.map((w) => ({ ...w, n: ++counter })) }));
  const [open, setOpen] = useState(() => new Set([2]));
  useEffect(() => {
    window.scrollTo(0, 0);
  }, []);
  const toggle = (n) => setOpen((s) => {
    const x = new Set(s);
    x.has(n) ? x.delete(n) : x.add(n);
    return x;
  });
  const all = open.size === counter;
  const jump = (id) => (e) => {
    e.preventDefault();
    goTo(id);
  };

  return (
    <div className="wl how">
      <div className="wl-bg" aria-hidden="true">
        <span className="wl-orb a" />
        <span className="wl-orb b" />
        <span className="wl-grid" />
      </div>
      <nav className="wl-nav scrolled">
        <a className="wl-brand" href="#/">
          <span className="wl-logo">
            <Icon.Puzzle width={18} height={18} />
          </span>
          Missing Piece
        </a>
        <div className="wl-nav-cta" style={{ marginLeft: "auto" }}>
          <a className="wl-btn ghost sm" href="#/story">Guided story</a>
          <a className="wl-btn ghost sm" href="#/live">Live demo</a>
          <a className="wl-btn sm" href="#/signin">
            Sign in <Icon.Arrow width={14} height={14} />
          </a>
        </div>
      </nav>

      <header className="how-hero">
        <span className="wl-kicker">How to use</span>
        <h1>
          Check every flow, <span className="wl-grad">step by step.</span>
        </h1>
        <p>
          {counter} walkthroughs that cover every feature and edge case. Each says where to go, what to tap, and what you should see. The coloured tag on each step says
          whose screen it happens on. Most start from <b>Reset demo data</b> and are easiest in <b>Live demo</b>, where all three people are on one screen.
        </p>
        <div className="how-legend">
          {["ravi", "neha", "arjun", "sarah", "story"].map((k) => (
            <span key={k} className={`how-who how-who-${WHO[k].cls}`}>
              {WHO[k].label}
            </span>
          ))}
        </div>
      </header>

      <div className="how-layout">
        <aside className="how-toc" aria-label="Sections">
          {numbered.map((g) => (
            <div key={g.id}>
              <a href={`#${g.id}`} onClick={jump(g.id)}>
                {g.title}
              </a>
              <ul>
                {g.items.map((w) => (
                  <li key={w.n}>
                    <a
                      href={`#w${w.n}`}
                      onClick={(e) => {
                        e.preventDefault();
                        setOpen((s) => new Set(s).add(w.n));
                        setTimeout(() => goTo(`w${w.n}`), 30);
                      }}
                    >
                      {w.n}. {w.title}
                    </a>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </aside>
        <main className="how-main">
          <div className="how-tools">
            <button className="wl-btn ghost sm" onClick={() => setOpen(all ? new Set() : new Set(numbered.flatMap((g) => g.items.map((w) => w.n))))}>
              {all ? "Collapse all" : "Expand all"}
            </button>
          </div>
          {numbered.map((g) => (
            <section key={g.id} id={g.id} className="how-group">
              <h2>{g.title}</h2>
              {g.items.map((w) => (
                <Walkthrough key={w.n} w={w} n={w.n} open={open.has(w.n)} onToggle={() => toggle(w.n)} />
              ))}
            </section>
          ))}
        </main>
      </div>
      <footer className="wl-foot">
        <span>
          <b>Missing Piece</b> · every walkthrough starts again with Reset demo data
        </span>
        <a href="#/">Back to the start</a>
      </footer>
    </div>
  );
}
