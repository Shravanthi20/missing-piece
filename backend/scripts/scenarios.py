"""
The 50-scenario test: the usual way against Missing Piece, on the same 50 made-up stalls.

    cd backend && python -m scripts.scenarios            # prints the table, writes scripts/scenario_results.md

Each scenario is one store day (4 bays, 4 technicians, 8:00 to 18:00 in 15-minute slots) where,
at 10:00, a technician finds a repair whose part is not on the shelf. A fixed random seed makes
every run give the same numbers.

The usual way (as the build plan defines it)
  - phone the first supplier on the list and order from them, whatever their price or delivery time
  - the car stays on the lift: its bay is frozen until the part arrives, then the job finishes there
  - nobody re-plans: every other job keeps its booked bay and technician and starts at its booked
    time, or later if its bay or technician is still busy; technicians carry on with their other
    bookings while the part is on its way
  - cars are dropped off at opening (as at most dealerships), so a re-plan may start a job early

With Missing Piece
  - every sister store and supplier is scored by total cost (part + delivery + idle bay hours x ₹3,125
    + a ₹1,250 loaner if the car misses its promise); a supplier with no delivery time ranks last
  - the CP-SAT scheduler re-plans the day: waiting work moves into the frozen bay and the stuck job
    restarts once its part arrives

What is measured
  - idle bay hours: time the stuck car's bay holds no work between the stall and the restart
  - promises kept: share of the day's jobs finished by their promised time
  - cost per fix: part + delivery + idle bay hours x ₹3,125 + loaner, for the stuck job
  - time to a ready plan: wall-clock seconds for scoring + scheduling (the usual way is phone calls,
    which this simulation does not time)
  - notes read correctly: 20 labelled technician notes through the real note reader
  - unknown delivery times: how often the chosen source had no confirmed delivery time
"""
import json
import math
import random
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple

from config import settings
from replan.scheduler import Job, Tech, solve
from source.options import rank, score
from money import inr

RUPEES = 25  # the scenario prices are drawn in the same order as before, then shown in rupees

SLOT = 15
DAY_SLOTS = 40  # 8:00-18:00
STALL = 8  # 10:00
BAYS = [1, 2, 3, 4]
JOB_TYPES = ["brake job", "oil change", "battery replacement", "alternator replacement", "water pump replacement"]
FOUND = [  # part found during a job -> (job type that installs it, extra labour slots)
    ("water pump", "water pump replacement", 7),
    ("alternator", "alternator replacement", 6),
    ("brake rotors", "brake job", 2),
    ("battery", "battery replacement", 2),
]
DAY = datetime(2026, 12, 7, 8, 0)
# Per scenario the solver gets a fixed amount of work (deterministic time), not seconds, so
# every run gives exactly the same numbers on any machine. The wall-clock cap is only a guard.
SOLVER_WORK = 0.5
SOLVER_SECONDS = 30.0
RESULTS_JSON = Path(__file__).with_name("scenario_results.json")

# Written the way technicians write (abbreviations, other words for a part, misspellings), not to
# match the keyword rules. A note that names no part should be sent to a person (None).
AI_PACE_SECONDS = 4.5  # 20 notes take about 90 seconds with the AI on

LABELLED_NOTES = [
    ("Water pump leaking, needs replacing.", "water pump"),
    ("watr pump leakng", "water pump"),
    ("Coolant weeping from the pump weep hole", "water pump"),
    ("Overheating, found WP bearing play", "water pump"),
    ("Replace thermostat and water pump together", "water pump"),
    ("Front pads down to 2mm", "brake pads"),
    ("Brakes grinding metal on metal, front axle", "brake pads"),
    ("pads squeal on light braking", "brake pads"),
    ("Rotors scored and warped, pulsation under braking", "brake rotors"),
    ("Brake disc lip excessive, needs new discs", "brake rotors"),
    ("Batt failed load test", "battery"),
    ("No crank, battery at 9.8V", "battery"),
    ("Alt not charging, 12.1V running", "alternator"),
    ("Charging warning light on, alternator whine", "alternator"),
    ("Oil filter gasket weeping", "oil filter"),
    ("Engine oil black and low, due a service", "engine oil"),
    ("Front strut leaking, bouncy ride", "strut assembly"),
    ("Clunk over bumps from the front left shock mount", "strut assembly"),
    ("Customer reports a rattle near the glovebox", None),
    ("Multi-point inspection done, all good", None),
]


def at(slot: float) -> datetime:
    return DAY + timedelta(minutes=slot * SLOT)


def ceil_slot(dt: datetime) -> int:
    return math.ceil((dt - DAY).total_seconds() / 60 / SLOT)


# ---------------------------------------------------------------- scenario generation


def make_scenario(rng: random.Random, n: int) -> Dict[str, Any]:
    techs = []
    for tid in range(1, 5):
        skills = set(rng.sample(JOB_TYPES, rng.randint(2, 3)))
        techs.append({"id": tid, "skills": skills})
    for jt in JOB_TYPES:  # every job type has at least one technician
        if not any(jt in t["skills"] for t in techs):
            rng.choice(techs)["skills"].add(jt)

    # Book each bay from 8:00 with back-to-back jobs; give each job a free, skilled technician.
    jobs, tech_busy = [], {t["id"]: [] for t in techs}
    key = 1
    for bay in BAYS:
        slot = rng.choice([0, 0, 1, 2])
        while slot < DAY_SLOTS - 3:
            dur = rng.choice([3, 4, 4, 6, 8])
            if slot + dur > DAY_SLOTS:
                break
            jt = rng.choice(JOB_TYPES)
            free = [t for t in techs if jt in t["skills"] and all(e <= slot or s >= slot + dur for s, e in tech_busy[t["id"]])]
            if free:
                t = rng.choice(free)
                tech_busy[t["id"]].append((slot, slot + dur))
                jobs.append({"key": key, "bay": bay, "tech": t["id"], "type": jt, "start": slot, "end": slot + dur, "promised": slot + dur})
                key += 1
            slot += dur + rng.choice([0, 1, 2, 4, 6])

    # The stuck job: one under way at 10:00. Its technician finds a repair needing a missing part.
    running = [j for j in jobs if j["start"] < STALL < j["end"]]
    if not running:  # make one: extend a job across 10:00
        j = min(jobs, key=lambda x: abs(x["start"] - (STALL - 2)))
        j["start"], j["end"] = STALL - 2, max(j["end"], STALL + 3)
        j["promised"] = j["end"]
        running = [j]
    stuck = rng.choice(running)
    found, skill, extra = rng.choice(FOUND)
    stuck_tech = next(t for t in techs if t["id"] == stuck["tech"])
    stuck_tech["skills"].add(skill)
    stuck.update(found=found, skill=skill, extra=extra)

    # Ways to get the part. Suppliers are listed in the order the usual way would phone them.
    sisters = [
        {"source": f"Sister store {chr(66 + i)}", "kind": "sister", "part_cost": rng.randint(170, 240) * RUPEES, "delivery_cost": 30.0 * RUPEES,
         "eta": rng.choice([0.75, 1.0, 1.25, 1.5, 2.0])}
        for i in range(rng.choice([0, 1, 1, 2]))
    ]
    suppliers = []
    for i in range(rng.randint(1, 3)):
        true_eta = rng.choice([2.0, 3.0, 4.0, 5.0, 6.0, 8.0])
        suppliers.append(
            {"source": f"Supplier {chr(65 + i)}", "kind": "supplier", "part_cost": float(rng.randint(110, 220) * RUPEES),
             "delivery_cost": float(rng.randint(10, 40) * RUPEES), "eta": None if rng.random() < 0.2 else true_eta, "true_eta": true_eta}
        )
    return {"n": n, "techs": techs, "jobs": jobs, "stuck": stuck, "sisters": sisters, "suppliers": suppliers}


# ---------------------------------------------------------------- the two ways


def _true_eta(opt: Dict[str, Any]) -> float:
    return opt.get("true_eta", opt["eta"]) if opt.get("eta") is None else opt["eta"]


def usual_way(sc: Dict[str, Any]) -> Dict[str, Any]:
    stuck = sc["stuck"]
    choice = sc["suppliers"][0]
    arrival = ceil_slot(at(STALL) + timedelta(hours=_true_eta(choice)))
    remaining = (stuck["end"] - STALL) + stuck["extra"]

    # Nobody re-plans. Each job starts at its booked time, or later if its bay or technician is
    # still busy. Technicians carry on with their other bookings while waiting for the part; only
    # the stuck car's bay is frozen until the part arrives and the job is finished there.
    bay_free = {b: 0 for b in BAYS}
    tech_free = {t["id"]: 0 for t in sc["techs"]}
    ends = {}
    for j in sc["jobs"]:
        if j is not stuck and j["start"] < STALL:  # already under way, unaffected
            ends[j["key"]] = j["end"]
            bay_free[j["bay"]] = max(bay_free[j["bay"]], j["end"])
            tech_free[j["tech"]] = max(tech_free[j["tech"]], j["end"])
    pending = [(arrival, 0, stuck)] + [
        (max(j["start"], arrival) if j["bay"] == stuck["bay"] else j["start"], 1, j)
        for j in sc["jobs"]
        if j is not stuck and j["start"] >= STALL
    ]
    restart = None
    for ready, _, j in sorted(pending, key=lambda x: (x[0], x[1], x[2]["key"])):
        dur = remaining if j is stuck else j["end"] - j["start"]
        s = max(ready, bay_free[j["bay"]], tech_free[j["tech"]])
        if j is stuck:
            restart = s
        ends[j["key"]] = s + dur
        bay_free[j["bay"]] = s + dur
        tech_free[j["tech"]] = s + dur
    idle_h = (restart - STALL) * SLOT / 60
    late = ends[stuck["key"]] > stuck["promised"]
    cost = choice["part_cost"] + choice["delivery_cost"] + idle_h * settings.IDLE_BAY_COST_PER_HOUR + (settings.LOANER_CAR_COST if late else 0)
    kept = sum(1 for j in sc["jobs"] if ends[j["key"]] <= j["promised"])
    return {"source": choice["source"], "unknown_eta": choice["eta"] is None, "idle_hours": idle_h, "cost": cost,
            "kept": kept, "jobs": len(sc["jobs"]), "plan_seconds": None}


def missing_piece(sc: Dict[str, Any]) -> Dict[str, Any]:
    t0 = time.perf_counter()
    stuck = sc["stuck"]
    ro = SimpleNamespace(promised_at=at(stuck["promised"]))
    options = [
        {"source": o["source"], "part_cost": float(o["part_cost"]), "delivery_cost": float(o["delivery_cost"]),
         "eta_hours": o["eta"], "is_alternative": False, "raw": o}
        for o in sc["sisters"] + sc["suppliers"]
    ]
    ranked = rank([score(o, ro, at(STALL)) for o in options])
    top = ranked[0]["raw"]
    arrival = ceil_slot(at(STALL) + timedelta(hours=_true_eta(top)))  # unknown time: found out by calling
    remaining = (stuck["end"] - STALL) + stuck["extra"]

    jobs = []
    for j in sc["jobs"]:
        if j is stuck:
            jobs.append(Job(key=j["key"], duration=remaining, earliest=arrival, skills={j["type"], j["skill"]},
                            promised=j["promised"], booked_bay=j["bay"], booked_tech=j["tech"]))
        elif j["start"] < STALL:
            jobs.append(Job(key=j["key"], duration=j["end"] - j["start"], earliest=j["start"], skills={j["type"]},
                            promised=j["promised"], fixed=(j["bay"], j["tech"], j["start"])))
        else:
            jobs.append(Job(key=j["key"], duration=j["end"] - j["start"], earliest=STALL, skills={j["type"]},
                            promised=j["promised"], booked_bay=j["bay"], booked_tech=j["tech"]))
    techs = [Tech(t["id"], set(t["skills"]), 0, DAY_SLOTS + 16) for t in sc["techs"]]  # overtime allowed, like the usual way
    res = solve(jobs, BAYS, techs, horizon=DAY_SLOTS + 16, crew_bonus=[(stuck["bay"], stuck["tech"])], time_limit=SOLVER_SECONDS, work_limit=SOLVER_WORK)
    seconds = time.perf_counter() - t0

    p = res.placements.get(stuck["key"])
    restart = p.start if p else arrival
    stuck_end = p.end if p else arrival + remaining
    filled = sum(
        max(0, min(pl.end, restart) - max(pl.start, STALL))
        for k, pl in res.placements.items()
        if pl.bay == stuck["bay"] and k != stuck["key"]
    )
    idle_h = max(0, (restart - STALL) - filled) * SLOT / 60
    late = stuck_end > stuck["promised"]
    cost = top["part_cost"] + top["delivery_cost"] + idle_h * settings.IDLE_BAY_COST_PER_HOUR + (settings.LOANER_CAR_COST if late else 0)
    kept = sum(1 for j in sc["jobs"] if j["key"] in res.placements and res.placements[j["key"]].end <= j["promised"])
    return {"source": top["source"], "unknown_eta": top["eta"] is None, "idle_hours": idle_h, "cost": cost,
            "kept": kept, "jobs": len(sc["jobs"]), "plan_seconds": seconds}


# ---------------------------------------------------------------- notes


def notes_accuracy() -> Dict[str, Any]:
    """The same 20 notes read two ways: by the AI (if a key is set up) and by the keyword rules alone."""
    from spot.note_reader import keyword_fallback, llm_provider, read_note

    keyword = sum(int((keyword_fallback(n).get("part_category") or None) == want) for n, want in LABELLED_NOTES)
    ai = None
    if llm_provider():
        import time as _time

        ai = 0
        for i, (n, want) in enumerate(LABELLED_NOTES):
            if i:
                _time.sleep(AI_PACE_SECONDS)  # stay under the AI's rate limit (Gemini free tier: 15 a minute)
            r = read_note(n)
            # The AI answered: it named the part, or it said there is none (not an error or a timeout).
            answered = r.get("read_by") == "AI" or (want is None and r.get("fallback_reason") == "AI less than 60% confident")
            ai += int((r.get("part_category") or None) == want and answered)
    return {"of": len(LABELLED_NOTES), "keyword": keyword, "ai": ai}


# ---------------------------------------------------------------- run + table


def run(n: int = 50, seed: int = 7, write: bool = True) -> Dict[str, Any]:
    rng = random.Random(seed)
    rows = []
    for i in range(1, n + 1):
        sc = make_scenario(rng, i)
        rows.append({"n": i, "usual": usual_way(sc), "mp": missing_piece(sc), "unknown_offered": any(s["eta"] is None for s in sc["suppliers"])})

    def total(way, k):
        return sum(r[way][k] for r in rows)

    jobs = total("usual", "jobs")
    u_idle, m_idle = total("usual", "idle_hours"), total("mp", "idle_hours")
    u_kept, m_kept = total("usual", "kept") / jobs, total("mp", "kept") / jobs
    u_cost, m_cost = total("usual", "cost") / n, total("mp", "cost") / n
    secs = [r["mp"]["plan_seconds"] for r in rows]
    u_blind = sum(r["usual"]["unknown_eta"] for r in rows)
    m_blind = sum(r["mp"]["unknown_eta"] for r in rows)
    offered = sum(r["unknown_offered"] for r in rows)
    notes = notes_accuracy()

    def pct(a, b):
        return f"{(b - a) / a * 100:+.0f}%" if a else "n/a"

    table = "\n".join(
        [
            f"| Measure ({n} stalls, seed {seed}) | Usual way | Missing Piece | Change |",
            "|---|---:|---:|---:|",
            f"| Idle bay hours, total | {u_idle:.1f} h | {m_idle:.1f} h | {pct(u_idle, m_idle)} |",
            f"| Promises kept ({jobs} jobs) | {u_kept * 100:.0f}% | {m_kept * 100:.0f}% | {(m_kept - u_kept) * 100:+.0f} pts |",
            f"| Average cost per fix | {inr(u_cost)} | {inr(m_cost)} | {pct(u_cost, m_cost)} |",
            f"| Time to a ready plan | phone calls (not timed) | {sum(secs) / n:.2f} s average | |",
            f"| Ordered with no confirmed delivery time | {u_blind} of {n} | {m_blind} of {n} | |",
            f"| Notes read correctly (20 real-style notes) | | "
            + (f"AI {notes['ai']}/{notes['of']} · " if notes["ai"] is not None else "AI not run (no key) · ")
            + f"keyword rules {notes['keyword']}/{notes['of']} | |",
        ]
    )
    result = {
        "scenarios": n,
        "seed": seed,
        "jobs": jobs,
        "usual": {"idle_hours": round(u_idle, 2), "promises_kept": round(u_kept, 4), "avg_cost": round(u_cost, 2), "blind_orders": u_blind},
        "missing_piece": {"idle_hours": round(m_idle, 2), "promises_kept": round(m_kept, 4), "avg_cost": round(m_cost, 2),
                          "blind_orders": m_blind, "avg_plan_seconds": round(sum(secs) / n, 4), "max_plan_seconds": round(max(secs), 4)},
        "unknown_times_offered": offered,
        "notes": notes,
        "table_markdown": table,
        "per_scenario": [
            {"n": r["n"], "usual_source": r["usual"]["source"], "mp_source": r["mp"]["source"],
             "usual_idle_h": r["usual"]["idle_hours"], "mp_idle_h": r["mp"]["idle_hours"],
             "usual_cost": round(r["usual"]["cost"], 2), "mp_cost": round(r["mp"]["cost"], 2)}
            for r in rows
        ],
    }
    if write:
        out = Path(__file__).with_name("scenario_results.md")
        out.write_text(f"# 50-scenario test\n\nGenerated {datetime.now():%Y-%m-%d %H:%M} by `python -m scripts.scenarios` "
                       f"(see the docstring there for the rules of each method).\n\n{table}\n")
        result["written_to"] = str(out)
        result["ran_at"] = datetime.now().isoformat(timespec="seconds")
        RESULTS_JSON.write_text(json.dumps(result, indent=2))
    return result


def latest() -> Optional[Dict[str, Any]]:
    """The last saved 50-scenario run, if any."""
    return json.loads(RESULTS_JSON.read_text()) if RESULTS_JSON.exists() else None


if __name__ == "__main__":
    res = run()
    print(res["table_markdown"])
    print(json.dumps({k: v for k, v in res.items() if k not in ("per_scenario", "table_markdown")}, indent=2))
