"""
The scenario test: the usual way, three stronger baselines and Missing Piece, on the same made-up stalls.

    cd backend && python -m scripts.scenarios                    # 200 stalls (4 seeds x 50), writes scripts/scenario_results.md + .json
    cd backend && python -m scripts.scenarios --count 10 --seeds 7   # a quick run (does not overwrite the saved results)

Each scenario is one store day (4 bays, 4 technicians, 8:00 to 18:00 in 15-minute slots) where,
at 10:00, a technician finds a repair whose part is not on the shelf. A fixed list of random
seeds makes every run give the same numbers (seed 7, scenarios 1-50 are the original 50-stall set).

Every method sees the same stall. They differ in two things only: which source the part comes
from, and whether the rest of the day is re-planned.

Where the part comes from
  - first:    the first supplier on the list, whatever its price or delivery time (the usual way)
  - fastest:  the source (sister store or supplier) with the shortest known delivery time; ties go
              to the cheaper one. If no source gives a time, the first supplier on the list.
  - cheapest: the lowest part + delivery price, whether or not it gives a delivery time
  - Missing Piece: every sister store and supplier is scored by total cost (part + delivery + idle
              bay hours x ₹3,125 + a ₹1,250 loaner if the car misses its promise); a source with no
              delivery time ranks last
  A source with no delivery time still arrives at its true time (found out by calling).

What happens to the day
  - frozen (no re-plan): the car stays on the lift and its bay is frozen until the part arrives,
    then the job finishes there. Every other job keeps its booked bay and technician and starts at
    its booked time, or later if its bay or technician is still busy; technicians carry on with
    their other bookings while the part is on its way.
  - re-plan: the CP-SAT scheduler (replan.scheduler.solve, the same one the app uses) re-plans the
    day: waiting work moves into the frozen bay and the stuck job restarts once its part arrives.
  Cars are dropped off at opening (as at most dealerships), so a re-plan may start a job early.

The methods
  - Usual way:                   first source,    frozen
  - Fastest source, no re-plan:  fastest source,  frozen
  - Cheapest source + re-plan:   cheapest source, re-plan
  - Fastest source + re-plan:    fastest source,  re-plan
  - Missing Piece:               scored source,   re-plan

What is measured
  - idle bay hours: time the stuck car's bay holds no work between the stall and the restart
  - promises kept: share of the day's jobs finished by their promised time
  - late minutes per stall: minutes past the promised time, summed over the day's jobs (a job the
    re-plan cannot fit today counts as late until the end of the planning horizon, 22:00)
  - cost per fix: part + delivery + idle bay hours x ₹3,125 + loaner, for the stuck job
  - time to a ready plan: wall-clock seconds for scoring + scheduling (frozen methods are phone
    calls, which this simulation does not time); and how many plans CP-SAT proved optimal within
    its fixed work budget
  - notes read correctly: 20 labelled technician notes through the real note reader
  - unknown delivery times: how often the chosen source had no confirmed delivery time
"""
import argparse
import json
import math
import random
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Sequence, Tuple

from config import settings
from replan.scheduler import Job, Tech, solve
from source.options import rank, score
from money import inr

RUPEES = 25  # the scenario prices are drawn in the same order as before, then shown in rupees

SLOT = 15
DAY_SLOTS = 40  # 8:00-18:00
HORIZON = DAY_SLOTS + 16  # overtime allowed up to 22:00, like the usual way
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
RESULTS_MD = Path(__file__).with_name("scenario_results.md")

PER_SEED = 50
DEFAULT_SEEDS = (7, 8, 9, 10)  # 4 x 50 = 200 stalls

# (key, label, source rule, what happens to the day)
METHODS: List[Tuple[str, str, str, str]] = [
    ("usual", "Usual way", "first", "frozen"),
    ("fastest_frozen", "Fastest source, no re-plan", "fastest", "frozen"),
    ("cheapest_replan", "Cheapest source + re-plan", "cheapest", "replan"),
    ("fastest_replan", "Fastest source + re-plan", "fastest", "replan"),
    ("mp", "Missing Piece", "mp", "replan"),
]
BASELINES = [m[0] for m in METHODS if m[0] != "mp"]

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


def make_scenario(rng: random.Random, n: int, bays: Sequence[int] = BAYS, n_techs: int = 4) -> Dict[str, Any]:
    """One store day with a stall at 10:00. The defaults (4 bays, 4 technicians) draw the random
    numbers in exactly the original order, so seed 7 still gives the original 50 stalls."""
    techs = []
    for tid in range(1, n_techs + 1):
        skills = set(rng.sample(JOB_TYPES, rng.randint(2, 3)))
        techs.append({"id": tid, "skills": skills})
    for jt in JOB_TYPES:  # every job type has at least one technician
        if not any(jt in t["skills"] for t in techs):
            rng.choice(techs)["skills"].add(jt)

    # Book each bay from 8:00 with back-to-back jobs; give each job a free, skilled technician.
    jobs, tech_busy = [], {t["id"]: [] for t in techs}
    key = 1
    for bay in bays:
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
    return {"n": n, "techs": techs, "jobs": jobs, "stuck": stuck, "sisters": sisters, "suppliers": suppliers, "bays": list(bays)}


# ---------------------------------------------------------------- choosing a source


def _true_eta(opt: Dict[str, Any]) -> float:
    return opt.get("true_eta", opt["eta"]) if opt.get("eta") is None else opt["eta"]


def _price(o: Dict[str, Any]) -> float:
    return float(o["part_cost"]) + float(o["delivery_cost"])


def choose_source(sc: Dict[str, Any], rule: str) -> Dict[str, Any]:
    """The source a method orders from (see the docstring for each rule)."""
    every = sc["sisters"] + sc["suppliers"]
    if rule == "first":
        return sc["suppliers"][0]
    if rule == "fastest":
        known = [(o["eta"], _price(o), i, o) for i, o in enumerate(every) if o["eta"] is not None]
        return min(known, key=lambda x: x[:3])[3] if known else sc["suppliers"][0]
    if rule == "cheapest":
        return min(enumerate(every), key=lambda x: (_price(x[1]), x[1]["eta"] is None, x[0]))[1]
    if rule == "mp":
        return cost_ranked(sc)[0]["raw"]  # the cost order alone; run_methods then ranks by the day (see mp_choice)
    raise ValueError(f"unknown source rule {rule!r}")


def cost_ranked(sc: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Every source scored and ranked by the app's own cost formula (source/options.py)."""
    stuck = sc["stuck"]
    ro = SimpleNamespace(promised_at=at(stuck["promised"]))
    options = [
        {"source": o["source"], "part_cost": float(o["part_cost"]), "delivery_cost": float(o["delivery_cost"]),
         "eta_hours": o["eta"], "is_alternative": False, "raw": o}
        for o in sc["sisters"] + sc["suppliers"]
    ]
    return rank([score(o, ro, at(STALL)) for o in options])


def mp_choice(sc: Dict[str, Any], solved: Dict[int, Dict[str, Any]]) -> Tuple[Dict[str, Any], float]:
    """What the app does (source/why_not.py rank_by_day): every source with a known delivery time gets
    a real re-plan of the day, and #1 has the fewest missed promises, then the fewest jobs not done
    today, then the fewest minutes late, then the lowest total cost (the cost order breaks ties).
    Sources with no delivery time stay below, in the cost order. Returns the choice and the solver
    seconds spent on the days it compared (each distinct arrival once, shared with the other methods)."""
    ranked = cost_ranked(sc)
    known = [o for o in ranked if o["raw"]["eta"] is not None]
    if not known:
        return ranked[0]["raw"], 0.0
    seconds = 0.0
    seen = set()
    best = None
    for pos, o in enumerate(known):
        arrival = arrival_slot(o["raw"])
        if arrival not in solved:
            solved[arrival] = replan_day(sc, arrival)
        if arrival not in seen:
            seen.add(arrival)
            seconds += solved[arrival]["seconds"]
        plan = solved[arrival]["plan"]
        r = outcome(sc, o["raw"], arrival, plan, replanned=True)
        not_today = sum(1 for j in sc["jobs"] if j["key"] not in plan or plan[j["key"]][3] > DAY_SLOTS)
        key = (r["jobs"] - r["kept"], not_today, r["late_minutes"], pos)  # pos = the cost order
        if best is None or key < best[0]:
            best = (key, o["raw"])
    return best[1], seconds


def arrival_slot(choice: Dict[str, Any]) -> int:
    return ceil_slot(at(STALL) + timedelta(hours=_true_eta(choice)))


# ---------------------------------------------------------------- what happens to the day


def frozen_day(sc: Dict[str, Any], arrival: int) -> Dict[int, Tuple[int, int, int, int]]:
    """Nobody re-plans: key -> (bay, tech, start, end). For the stuck job, the restart after the part."""
    stuck = sc["stuck"]
    remaining = (stuck["end"] - STALL) + stuck["extra"]
    bay_free = {b: 0 for b in sc["bays"]}
    tech_free = {t["id"]: 0 for t in sc["techs"]}
    plan: Dict[int, Tuple[int, int, int, int]] = {}
    for j in sc["jobs"]:
        if j is not stuck and j["start"] < STALL:  # already under way, unaffected
            plan[j["key"]] = (j["bay"], j["tech"], j["start"], j["end"])
            bay_free[j["bay"]] = max(bay_free[j["bay"]], j["end"])
            tech_free[j["tech"]] = max(tech_free[j["tech"]], j["end"])
    pending = [(arrival, 0, stuck)] + [
        (max(j["start"], arrival) if j["bay"] == stuck["bay"] else j["start"], 1, j)
        for j in sc["jobs"]
        if j is not stuck and j["start"] >= STALL
    ]
    for ready, _, j in sorted(pending, key=lambda x: (x[0], x[1], x[2]["key"])):
        dur = remaining if j is stuck else j["end"] - j["start"]
        s = max(ready, bay_free[j["bay"]], tech_free[j["tech"]])
        plan[j["key"]] = (j["bay"], j["tech"], s, s + dur)
        bay_free[j["bay"]] = s + dur
        tech_free[j["tech"]] = s + dur
    return plan


def replan_jobs(sc: Dict[str, Any], arrival: int) -> List[Job]:
    stuck = sc["stuck"]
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
    return jobs


def replan_day(sc: Dict[str, Any], arrival: int, time_limit: float = SOLVER_SECONDS,
               work_limit: Optional[float] = SOLVER_WORK) -> Dict[str, Any]:
    """CP-SAT re-plan: plan (key -> (bay, tech, start, end)), unplaced keys, solver status, seconds."""
    stuck = sc["stuck"]
    t0 = time.perf_counter()
    techs = [Tech(t["id"], set(t["skills"]), 0, HORIZON) for t in sc["techs"]]  # overtime allowed, like the usual way
    res = solve(replan_jobs(sc, arrival), sc["bays"], techs, horizon=HORIZON, crew_bonus=[(stuck["bay"], stuck["tech"])],
                time_limit=time_limit, work_limit=work_limit)
    seconds = time.perf_counter() - t0
    plan = {k: (p.bay, p.tech, p.start, p.end) for k, p in res.placements.items()}
    return {"plan": plan, "unplaced": sorted(res.unscheduled), "status": res.status, "seconds": seconds}


def outcome(sc: Dict[str, Any], choice: Dict[str, Any], arrival: int, plan: Dict[int, Tuple[int, int, int, int]],
            replanned: bool) -> Dict[str, Any]:
    """The measures for one method on one stall."""
    stuck = sc["stuck"]
    remaining = (stuck["end"] - STALL) + stuck["extra"]
    p = plan.get(stuck["key"])
    restart = p[2] if p else arrival
    stuck_end = p[3] if p else arrival + remaining
    if replanned:
        filled = sum(max(0, min(e, restart) - max(s, STALL)) for k, (b, _t, s, e) in plan.items()
                     if b == stuck["bay"] and k != stuck["key"])
    else:
        filled = 0  # the bay is frozen
    idle_h = max(0, (restart - STALL) - filled) * SLOT / 60
    late = stuck_end > stuck["promised"]
    cost = _price(choice) + idle_h * settings.IDLE_BAY_COST_PER_HOUR + (settings.LOANER_CAR_COST if late else 0)
    kept, late_slots = 0, 0
    for j in sc["jobs"]:
        end = plan[j["key"]][3] if j["key"] in plan else HORIZON  # not placed today: late until the horizon
        kept += int(j["key"] in plan and end <= j["promised"])
        late_slots += max(0, end - j["promised"])
    return {"source": choice["source"], "unknown_eta": choice["eta"] is None, "idle_hours": idle_h, "cost": cost,
            "kept": kept, "jobs": len(sc["jobs"]), "late_minutes": late_slots * SLOT, "arrival": arrival}


def run_methods(sc: Dict[str, Any], methods: Sequence[Tuple[str, str, str, str]] = METHODS) -> Dict[str, Dict[str, Any]]:
    """Every method on one stall. Re-plans with the same part arrival are the same CP-SAT model (the
    solver is deterministic), so each distinct arrival is solved once and shared."""
    solved: Dict[int, Dict[str, Any]] = {}
    out: Dict[str, Dict[str, Any]] = {}
    for key, _label, rule, day in methods:
        t0 = time.perf_counter()
        if rule == "mp":
            choice, compared = mp_choice(sc, solved)
            pick_seconds = (time.perf_counter() - t0) + compared  # the days it compared, even when shared
        else:
            choice = choose_source(sc, rule)
            pick_seconds = time.perf_counter() - t0
        arrival = arrival_slot(choice)
        if day == "frozen":
            plan = frozen_day(sc, arrival)
            r = outcome(sc, choice, arrival, plan, replanned=False)
            r.update(plan_seconds=None, status=None, unplaced=[])
        else:
            if arrival not in solved:
                solved[arrival] = replan_day(sc, arrival)
            s = solved[arrival]
            plan = s["plan"]
            r = outcome(sc, choice, arrival, plan, replanned=True)
            r.update(plan_seconds=pick_seconds if rule == "mp" else pick_seconds + s["seconds"],
                     status=s["status"], unplaced=s["unplaced"])
        r["plan"] = plan
        out[key] = r
    return out


def check_plan(sc: Dict[str, Any], r: Dict[str, Any]) -> List[str]:
    """What is wrong with one method's plan for one stall (empty when sane): every job placed or
    reported unplaced, bays and technicians never double-booked, skills respected, the stuck job
    restarts only once its part is here and work already under way stays put."""
    problems = []
    plan, stuck = r["plan"], sc["stuck"]
    techs = {t["id"]: t["skills"] for t in sc["techs"]}
    jobs = {j["key"]: j for j in sc["jobs"]}
    missing = set(jobs) - set(plan) - set(r.get("unplaced") or [])
    if missing:
        problems.append(f"jobs neither placed nor reported unplaced: {sorted(missing)}")
    if set(plan) - set(jobs):
        problems.append("plan has jobs that are not in the day")
    remaining = (stuck["end"] - STALL) + stuck["extra"]
    for k, (b, t, s, e) in plan.items():
        j = jobs[k]
        need = {j["type"], j["skill"]} if k == stuck["key"] else {j["type"]}
        if not need <= techs[t]:
            problems.append(f"job {k} given to technician {t} without the skills")
        if b not in sc["bays"]:
            problems.append(f"job {k} in unknown bay {b}")
        if k == stuck["key"]:
            if s < r["arrival"]:
                problems.append(f"stuck job restarts at slot {s} before its part arrives at {r['arrival']}")
            if e - s != remaining:
                problems.append("stuck job has the wrong remaining length")
        elif j["start"] < STALL:
            if (b, t, s, e) != (j["bay"], j["tech"], j["start"], j["end"]):
                problems.append(f"job {k} was under way but moved")
        else:
            if e - s != j["end"] - j["start"]:
                problems.append(f"job {k} has the wrong length")
            if s < STALL:
                problems.append(f"job {k} starts before the stall")
    # The stuck job's first part (booked start to 10:00) holds its bay and technician too.
    segments = [(b, t, s, e, k) for k, (b, t, s, e) in plan.items()]
    segments.append((stuck["bay"], stuck["tech"], stuck["start"], STALL, -stuck["key"]))
    # Work done before 10:00 is the generator's booking, not any method's plan. When no job was
    # running at 10:00 the generator stretches one back to 9:30 (make_scenario), which can overlap
    # an earlier booking (seed 7, stall 1); the same overlap is in every method, so only pairs
    # where at least one side was placed by the method are checked.
    booked = {-stuck["key"]} | {k for k, j in jobs.items() if k != stuck["key"] and j["start"] < STALL}
    for i, (b1, t1, s1, e1, k1) in enumerate(segments):
        for b2, t2, s2, e2, k2 in segments[i + 1:]:
            if k1 in booked and k2 in booked:
                continue
            if s1 < e2 and s2 < e1:
                if b1 == b2:
                    problems.append(f"bay {b1} double-booked by jobs {abs(k1)} and {abs(k2)}")
                if t1 == t2:
                    problems.append(f"technician {t1} double-booked by jobs {abs(k1)} and {abs(k2)}")
    return problems


# ---------------------------------------------------------------- the two original ways (kept for callers)


def _public(r: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in r.items() if k not in ("plan", "arrival", "late_minutes", "status", "unplaced")}


def usual_way(sc: Dict[str, Any]) -> Dict[str, Any]:
    return _public(run_methods(sc, [METHODS[0]])["usual"])


def missing_piece(sc: Dict[str, Any]) -> Dict[str, Any]:
    return _public(run_methods(sc, [METHODS[-1]])["mp"])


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


def _summary(rows: List[Dict[str, Any]], key: str) -> Dict[str, Any]:
    rs = [r[key] for r in rows]
    n, jobs = len(rs), sum(r["jobs"] for r in rs)
    secs = [r["plan_seconds"] for r in rs if r["plan_seconds"] is not None]
    statuses = [r["status"] for r in rs if r["status"]]
    out = {
        "idle_hours": round(sum(r["idle_hours"] for r in rs), 2),
        "promises_kept": round(sum(r["kept"] for r in rs) / jobs, 4),
        "avg_cost": round(sum(r["cost"] for r in rs) / n, 2),
        "blind_orders": sum(r["unknown_eta"] for r in rs),
        "late_minutes_per_stall": round(sum(r["late_minutes"] for r in rs) / n, 1),
        "unplaced_jobs": sum(len(r["unplaced"]) for r in rs),
    }
    if secs:
        out.update(avg_plan_seconds=round(sum(secs) / len(secs), 4), max_plan_seconds=round(max(secs), 4),
                   proven_optimal=sum(s == "OPTIMAL" for s in statuses), plans=len(statuses))
    return out


def _pct(a: float, b: float) -> str:
    return f"{(b - a) / a * 100:+.0f}%" if a else "n/a"


def _reading(s: Dict[str, Dict[str, Any]], rows: List[Dict[str, Any]], n: int) -> str:
    """An honest paragraph on where Missing Piece's gain is large and where it is small."""
    mp, usual = s["mp"], s["usual"]
    labels = {k: lbl for k, lbl, _, _ in METHODS}
    strong_idle = min(BASELINES, key=lambda k: s[k]["idle_hours"])
    strong_kept = max(BASELINES, key=lambda k: s[k]["promises_kept"])
    strong_cost = min(BASELINES, key=lambda k: s[k]["avg_cost"])
    strong_late = min(BASELINES, key=lambda k: s[k]["late_minutes_per_stall"])
    fr = s["fastest_frozen"]
    same_fast = sum(r["mp"]["source"] == r["fastest_replan"]["source"] for r in rows)
    same_cheap = sum(r["mp"]["source"] == r["cheapest_replan"]["source"] for r in rows)
    mp_better_cost = sum(r["mp"]["cost"] < r[strong_cost]["cost"] - 0.5 for r in rows)
    mp_worse_cost = sum(r["mp"]["cost"] > r[strong_cost]["cost"] + 0.5 for r in rows)
    p = []
    p.append(
        f"Against the usual way the gap is large: idle bay hours {usual['idle_hours']:.1f} h → {mp['idle_hours']:.1f} h "
        f"({_pct(usual['idle_hours'], mp['idle_hours'])}), promises kept {usual['promises_kept'] * 100:.0f}% → "
        f"{mp['promises_kept'] * 100:.0f}%, cost per fix {inr(usual['avg_cost'])} → {inr(mp['avg_cost'])}. "
        f"Most of that gap comes from two simple ideas a shop could adopt without the agent: order the quick part, "
        f"and re-plan the day around the stuck car."
    )
    p.append(
        f"Re-planning the day is the big lever: just ordering the fastest part and leaving the car frozen "
        f"({labels['fastest_frozen']}) still leaves {fr['idle_hours']:.1f} h idle and keeps {fr['promises_kept'] * 100:.0f}% of promises, "
        f"while the same fastest part with a CP-SAT re-plan gets to {s['fastest_replan']['idle_hours']:.1f} h and "
        f"{s['fastest_replan']['promises_kept'] * 100:.0f}%."
    )
    p.append(
        f"Against the strongest baselines the gain is small. Idle hours: best baseline is {labels[strong_idle]} at "
        f"{s[strong_idle]['idle_hours']:.1f} h vs Missing Piece {mp['idle_hours']:.1f} h ({_pct(s[strong_idle]['idle_hours'], mp['idle_hours'])}). "
        f"Promises kept: {labels[strong_kept]} {s[strong_kept]['promises_kept'] * 100:.1f}% vs {mp['promises_kept'] * 100:.1f}%. "
        f"Late minutes per stall: {labels[strong_late]} {s[strong_late]['late_minutes_per_stall']:.0f} vs {mp['late_minutes_per_stall']:.0f}. "
        f"Cost per fix: {labels[strong_cost]} {inr(s[strong_cost]['avg_cost'])} vs {inr(mp['avg_cost'])} "
        f"({_pct(s[strong_cost]['avg_cost'], mp['avg_cost'])}); Missing Piece is cheaper in {mp_better_cost} of {n} stalls "
        f"and dearer in {mp_worse_cost}."
    )
    differ = [r for r in rows if r["mp"]["source"] != r["fastest_replan"]["source"]]
    d_saved = sum(r["fastest_replan"]["cost"] - r["mp"]["cost"] for r in differ)
    d_kept = sum(r["mp"]["kept"] - r["fastest_replan"]["kept"] for r in differ)
    d_late = sum(r["mp"]["late_minutes"] - r["fastest_replan"]["late_minutes"] for r in differ)
    mostly = "almost always" if same_fast >= 0.8 * n else "often"
    verdict = ("worth a little money and nothing on time here; the re-plan is what moves idle hours and promises"
               if d_kept <= 0 else "worth some money and a few promises here, but the re-plan is what moves idle hours")
    p.append(
        f"Why: Missing Piece picks the same source as the fastest-source rule in {same_fast} of {n} stalls "
        f"(and the same as the cheapest-source rule in {same_cheap}). Once idle bay time is priced in, the quickest part "
        f"is {mostly} also the cheapest fix, and where both pick the same source the plan is identical. Its whole edge over "
        f"Fastest source + re-plan comes from the other {len(differ)} stalls, where comparing the real days led it to a "
        f"different source: {inr(d_saved)} saved across them, {d_kept:+d} promises kept and {d_late:+d} late minutes in "
        f"total. So choosing the source by its day is {verdict}. The choice also uses only the quoted delivery time, so a source with "
        f"no quoted time is never preferred even when it would have been quick."
    )
    p.append(
        "Limits: these are made-up stalls from one generator (one stall per day, 4 bays, parts always arrive at their "
        "true time, no second stall, no customer changes), and the costs use the app's own ₹3,125 per idle bay hour and "
        "₹1,250 loaner, so a store with different numbers would see different gaps."
    )
    return "\n\n".join(p)


def run(n: int = PER_SEED, seed: Optional[int] = None, write: bool = True, seeds: Optional[Sequence[int]] = None) -> Dict[str, Any]:
    """`n` stalls per seed. One `seed`, a list of `seeds`, or neither for the default 4 seeds (200 stalls)."""
    if seeds is None:
        seeds = [seed] if seed is not None else list(DEFAULT_SEEDS)
    seeds = list(seeds)
    rows = []
    for sd in seeds:
        rng = random.Random(sd)
        for i in range(1, n + 1):
            sc = make_scenario(rng, i)
            res = run_methods(sc)
            rows.append({"n": i, "seed": sd, **res, "unknown_offered": any(s["eta"] is None for s in sc["suppliers"])})

    total = len(rows)
    jobs = sum(r["usual"]["jobs"] for r in rows)
    s = {key: _summary(rows, key) for key, *_ in METHODS}
    offered = sum(r["unknown_offered"] for r in rows)
    notes = notes_accuracy()
    if notes["ai"] is None:  # no AI key here: say what the last run with one found, marked as such
        prev = latest() or {}
        pn = prev.get("notes") or {}
        if pn.get("ai") is not None or pn.get("ai_previous"):
            notes["ai_previous"] = pn.get("ai_previous") or {"ai": pn["ai"], "of": pn.get("of", 20), "ran_at": prev.get("ran_at")}

    seed_text = f"seed {seeds[0]}" if len(seeds) == 1 else "seeds " + ", ".join(map(str, seeds))
    keys = [m[0] for m in METHODS]
    labels = [m[1] for m in METHODS]

    def cells(fn):
        return " | ".join(fn(k) for k in keys)

    def secs(k):
        x = s[k]
        return f"{x['avg_plan_seconds']:.2f} s avg · {x['max_plan_seconds']:.2f} s max" if "avg_plan_seconds" in x else "phone calls (not timed)"

    def optimal(k):
        x = s[k]
        return f"{x['proven_optimal']} of {x['plans']}" if "plans" in x else "no plan"

    if notes["ai"] is not None:
        ai_text = f"AI {notes['ai']}/{notes['of']} · "
    elif notes.get("ai_previous"):
        ap = notes["ai_previous"]
        ai_text = f"AI not run (no key; {ap['ai']}/{ap['of']} on {str(ap.get('ran_at') or '')[:10]}) · "
    else:
        ai_text = "AI not run (no key) · "
    blank = " | ".join("" for _ in keys[:-1])
    table = "\n".join(
        [
            f"| Measure ({total} stalls, {seed_text}) | " + " | ".join(labels) + " |",
            "|---|" + "---:|" * len(keys),
            f"| Idle bay hours, total | " + cells(lambda k: f"{s[k]['idle_hours']:.1f} h") + " |",
            f"| Promises kept ({jobs} jobs) | " + cells(lambda k: f"{s[k]['promises_kept'] * 100:.1f}%") + " |",
            f"| Late minutes per stall (all jobs that day) | " + cells(lambda k: f"{s[k]['late_minutes_per_stall']:.0f} min") + " |",
            f"| Average cost per fix | " + cells(lambda k: inr(s[k]["avg_cost"])) + " |",
            f"| Time to a ready plan | " + cells(secs) + " |",
            f"| Plans proven optimal (fixed solver work) | " + cells(optimal) + " |",
            f"| Jobs the plan could not fit today | " + cells(lambda k: str(s[k]["unplaced_jobs"])) + " |",
            f"| Ordered with no confirmed delivery time | " + cells(lambda k: f"{s[k]['blind_orders']} of {total}") + " |",
            f"| Notes read correctly (20 real-style notes) | {blank} | " + ai_text + f"keyword rules {notes['keyword']}/{notes['of']} |",
        ]
    )
    vs = "\n".join(
        [f"| Missing Piece against | Idle bay hours | Promises kept | Late min per stall | Cost per fix |", "|---|---:|---:|---:|---:|"]
        + [
            f"| {lbl} | {_pct(s[k]['idle_hours'], s['mp']['idle_hours'])} | {(s['mp']['promises_kept'] - s[k]['promises_kept']) * 100:+.1f} pts | "
            f"{s['mp']['late_minutes_per_stall'] - s[k]['late_minutes_per_stall']:+.0f} min | {_pct(s[k]['avg_cost'], s['mp']['avg_cost'])} |"
            for k, lbl, _, _ in METHODS[:-1]
        ]
    )
    per_seed = "\n".join(
        [f"| Seed (idle bay hours / promises kept) | " + " | ".join(labels) + " |", "|---|" + "---:|" * len(keys)]
        + [
            f"| {sd} ({sum(r['seed'] == sd for r in rows)} stalls) | "
            + cells(lambda k, sd=sd: (lambda x: f"{x['idle_hours']:.1f} h / {x['promises_kept'] * 100:.0f}%")(
                _summary([r for r in rows if r["seed"] == sd], k)))
            + " |"
            for sd in seeds
        ]
    )
    reading = _reading(s, rows, total)

    def public(r):
        return {k: v for k, v in r.items() if k not in ("plan", "unplaced")}

    result = {
        "scenarios": total,
        "seed": seeds[0] if len(seeds) == 1 else ", ".join(map(str, seeds)),
        "seeds": seeds,
        "per_seed": n,
        "jobs": jobs,
        # The original two columns, same keys as before (the Trust screen and Reports read these).
        "usual": s["usual"],
        "missing_piece": s["mp"],
        "methods": {k: {"label": lbl, "source_rule": rule, "day": day, **s[k]} for k, lbl, rule, day in METHODS},
        "unknown_times_offered": offered,
        "notes": notes,
        "table_markdown": table,
        "vs_markdown": vs,
        "per_seed_markdown": per_seed,
        "reading": reading,
        "per_scenario": [
            {"n": r["n"], "seed": r["seed"], "usual_source": r["usual"]["source"], "mp_source": r["mp"]["source"],
             "usual_idle_h": r["usual"]["idle_hours"], "mp_idle_h": r["mp"]["idle_hours"],
             "usual_cost": round(r["usual"]["cost"], 2), "mp_cost": round(r["mp"]["cost"], 2),
             "methods": {k: {"source": r[k]["source"], "idle_h": r[k]["idle_hours"], "cost": round(r[k]["cost"], 2),
                             "kept": r[k]["kept"], "jobs": r[k]["jobs"], "late_minutes": r[k]["late_minutes"],
                             "plan_seconds": None if r[k]["plan_seconds"] is None else round(r[k]["plan_seconds"], 4),
                             "status": r[k]["status"]} for k in keys}}
            for r in rows
        ],
    }
    if write:
        RESULTS_MD.write_text(
            f"# {total}-scenario test\n\nGenerated {datetime.now():%Y-%m-%d %H:%M} by `python -m scripts.scenarios` "
            f"({n} stalls for each of {seed_text}; see the docstring there for the rules of each method).\n\n{table}\n\n"
            f"## Missing Piece against each baseline\n\n{vs}\n\n## By seed\n\n{per_seed}\n\n## Reading\n\n{reading}\n",
            encoding="utf-8",
        )
        result["written_to"] = str(RESULTS_MD)
        result["ran_at"] = datetime.now().isoformat(timespec="seconds")
        RESULTS_JSON.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return result


def run_with_plans(n: int, seeds: Sequence[int]) -> List[Tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]]:
    """(scenario, every method's result with its plan) for each stall; for tests and checks."""
    out = []
    for sd in seeds:
        rng = random.Random(sd)
        for i in range(1, n + 1):
            sc = make_scenario(rng, i)
            out.append((sc, run_methods(sc)))
    return out


def latest() -> Optional[Dict[str, Any]]:
    """The last saved scenario run, if any."""
    return json.loads(RESULTS_JSON.read_text(encoding="utf-8")) if RESULTS_JSON.exists() else None


def main(argv: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--count", type=int, default=PER_SEED, help=f"stalls per seed (default {PER_SEED})")
    ap.add_argument("--seeds", type=str, default=",".join(map(str, DEFAULT_SEEDS)),
                    help="comma-separated seeds (default " + ",".join(map(str, DEFAULT_SEEDS)) + ")")
    ap.add_argument("--write", action="store_true", help="save the results even for a non-default run")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # the ₹ sign, on a Windows console
    seeds =[int(x) for x in args.seeds.split(",") if x.strip()]
    default = args.count == PER_SEED and tuple(seeds) == DEFAULT_SEEDS
    res = run(n=args.count, seeds=seeds, write=default or args.write)
    print(res["table_markdown"])
    print()
    print(res["vs_markdown"])
    print()
    print(res["per_seed_markdown"])
    print()
    print(res["reading"])
    return res


if __name__ == "__main__":
    main()
