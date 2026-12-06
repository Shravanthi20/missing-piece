"""
The bay scheduler: OR-Tools CP-SAT over 15-minute slots.

Rules (hard):
  - every job gets exactly one bay and one technician (AddExactlyOne), or is left unscheduled
    (heavily penalised) when it cannot fit today
  - a technician only gets jobs they have every skill for
  - no two jobs overlap in a bay or for a technician (AddNoOverlap)
  - a job stays inside its technician's shift
  - a job never starts before its earliest slot (now, or the slot after its part arrives)
  - jobs already in progress are fixed where they are

Goal, in order of weight:
  1. schedule every job that can fit today
  2. fewest slots late against the promised pickup times
  3. earliest starts, so waiting work is pulled forward and bays don't sit idle
  4. stability: a job keeps the bay and technician the last plan gave it, unless moving gains a lot
     (more than about 2.5 hours sooner); an event elsewhere doesn't reshuffle unrelated cars
  5. tie-breakers: keep the stuck bay's crew working; keep jobs in their booked bay and with their booked technician
"""
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple

from ortools.sat.python import cp_model

W_UNSCHEDULED = 1_000_000
W_UNSCHEDULED_TOLD = 10_000_000  # the customer was already told a pickup time: keep them first
W_LATE = 10_000
W_START = 10
W_CREW = 5
W_BAY_CHANGE = 2
W_TECH_CHANGE = 1
W_PREV_BAY = 100  # moving off the bay the last plan gave the job (worth 10 slots of starting sooner)
W_PREV_TECH = 40  # moving off the technician the last plan gave the job
W_AWAY_FROM_HOME = 1  # a technician working outside their own bay


@dataclass
class Tech:
    id: int
    skills: Set[str]
    shift_start: int  # slot
    shift_end: int  # slot (exclusive)
    home_bay: Optional[int] = None  # the bay this technician normally works in


@dataclass
class Job:
    key: int  # repair order id
    duration: int  # slots
    earliest: int  # slot
    skills: Set[str]
    promised: Optional[int] = None  # slot the car is promised by
    booked_bay: Optional[int] = None
    booked_tech: Optional[int] = None
    fixed: Optional[Tuple[int, int, int]] = None  # (bay, tech, start) for jobs already under way
    told: bool = False  # the customer has already been texted a pickup time
    after: Optional[int] = None  # key of a job on the same car that must finish first
    overtime: int = 0  # slots this job may run past the technician's shift end (manager-approved)
    prev_bay: Optional[int] = None  # where the last plan had it
    prev_tech: Optional[int] = None
    exclude_techs: Set[int] = field(default_factory=set)  # technicians who handed this job over today


@dataclass
class Placement:
    bay: int
    tech: int
    start: int
    end: int


@dataclass
class Result:
    placements: Dict[int, Placement] = field(default_factory=dict)
    unscheduled: Dict[int, str] = field(default_factory=dict)  # job key -> reason
    status: str = ""
    wall_ms: int = 0


def eligible(job: Job, techs: List[Tech]) -> List[Tech]:
    return [t for t in techs if job.skills <= t.skills and t.id not in job.exclude_techs]


def solve(
    jobs: List[Job],
    bays: List[int],
    techs: List[Tech],
    horizon: int,
    crew_bonus: List[Tuple[int, int]] = (),
    time_limit: float = 5.0,
    work_limit: Optional[float] = None,
) -> Result:
    """Place every job it can. `crew_bonus` lists (bay, tech) pairs whose work should keep going."""
    result = Result()
    m = cp_model.CpModel()
    bay_iv: Dict[int, list] = {b: [] for b in bays}
    tech_iv: Dict[int, list] = {t.id: [] for t in techs}
    cost = []
    vars_ = {}

    for j in jobs:
        if j.fixed:
            fb, ft, fs = j.fixed
            if fb not in bay_iv or ft not in tech_iv:
                result.unscheduled[j.key] = "its bay or technician is not in this store"
                continue
            iv = m.NewIntervalVar(fs, j.duration, fs + j.duration, f"fixed_{j.key}")
            bay_iv[fb].append(iv)
            tech_iv[ft].append(iv)
            result.placements[j.key] = Placement(fb, ft, fs, fs + j.duration)
            continue

        crew = eligible(j, techs)
        if not crew:
            result.unscheduled[j.key] = "no technician has the skills for this job"
            continue
        latest = horizon - j.duration
        if j.earliest > latest:
            result.unscheduled[j.key] = "it can't finish before the day ends"
            continue

        done = m.NewBoolVar(f"done_{j.key}")
        start = m.NewIntVar(j.earliest, latest, f"start_{j.key}")
        end = m.NewIntVar(j.earliest + j.duration, horizon, f"end_{j.key}")
        m.Add(end == start + j.duration)

        xb = {}
        for b in bays:
            xb[b] = m.NewBoolVar(f"x_{j.key}_{b}")
            bay_iv[b].append(m.NewOptionalIntervalVar(start, j.duration, end, xb[b], f"bi_{j.key}_{b}"))
        m.Add(sum(xb.values()) == done)

        yt = {}
        for t in crew:
            yt[t.id] = m.NewBoolVar(f"y_{j.key}_{t.id}")
            tech_iv[t.id].append(m.NewOptionalIntervalVar(start, j.duration, end, yt[t.id], f"ti_{j.key}_{t.id}"))
            m.Add(start >= t.shift_start).OnlyEnforceIf(yt[t.id])
            m.Add(end <= t.shift_end + j.overtime).OnlyEnforceIf(yt[t.id])
        m.Add(sum(yt.values()) == done)

        cost.append((W_UNSCHEDULED_TOLD if j.told else W_UNSCHEDULED) * (1 - done))
        cost.append(W_START * start)
        if j.promised is not None:
            late = m.NewIntVar(0, horizon, f"late_{j.key}")
            m.Add(late >= end - j.promised).OnlyEnforceIf(done)
            cost.append(W_LATE * late)
        if j.booked_bay in xb:
            cost.append(W_BAY_CHANGE * (done - xb[j.booked_bay]))
        if j.booked_tech in yt:
            cost.append(W_TECH_CHANGE * (done - yt[j.booked_tech]))
        if j.prev_bay in xb:
            cost.append(W_PREV_BAY * (done - xb[j.prev_bay]))
        if j.prev_tech in yt:
            cost.append(W_PREV_TECH * (done - yt[j.prev_tech]))
        for t in crew:
            if t.home_bay in xb:
                away = m.NewBoolVar(f"away_{j.key}_{t.id}")
                m.Add(away >= yt[t.id] - xb[t.home_bay])  # assigned to t but not in t's bay
                cost.append(W_AWAY_FROM_HOME * away)
        for b, t in crew_bonus:
            if b in xb and t in yt and (j.booked_bay, j.booked_tech) != (b, t):
                z = m.NewBoolVar(f"crew_{j.key}_{b}_{t}")
                m.AddImplication(z, xb[b])
                m.AddImplication(z, yt[t])
                cost.append(-W_CREW * z)
        vars_[j.key] = (done, start, end, xb, yt, j)

    # Same car: a job that must wait for another (the repair found during the job, after the
    # booked work) starts only once that one has finished, and can't be done if it isn't.
    for j in jobs:
        if j.after is None or j.key not in vars_:
            continue
        done, start, _end, _xb, _yt, _ = vars_[j.key]
        if j.after in vars_:
            p_done, _ps, p_end, _pxb, _pyt, _ = vars_[j.after]
            m.Add(start >= p_end).OnlyEnforceIf(done)
            m.AddImplication(done, p_done)
        elif j.after in result.placements:
            m.Add(start >= result.placements[j.after].end)
        else:
            m.Add(done == 0)

    for ivs in bay_iv.values():
        m.AddNoOverlap(ivs)
    for ivs in tech_iv.values():
        m.AddNoOverlap(ivs)
    m.Minimize(sum(cost) if cost else 0)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit
    if work_limit is not None:
        # A limit on work done rather than seconds: the same input gives the same plan on any machine.
        solver.parameters.max_deterministic_time = work_limit
    solver.parameters.num_search_workers = 1  # deterministic: the same day gives the same plan
    status = solver.Solve(m)
    result.status = solver.StatusName(status)
    result.wall_ms = int(solver.WallTime() * 1000)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        for key in vars_:
            result.unscheduled[key] = "no feasible plan was found"
        return result

    for key, (done, start, end, xb, yt, j) in vars_.items():
        if not solver.Value(done):
            result.unscheduled[key] = "it doesn't fit in today's shifts"
            continue
        bay = next(b for b, v in xb.items() if solver.Value(v))
        tech = next(t for t, v in yt.items() if solver.Value(v))
        result.placements[key] = Placement(bay, tech, solver.Value(start), solver.Value(end))
    return result
