"""
An independent check of a bay plan: does the scheduler's output keep every rule it was given?

check() takes exactly what the scheduler was given (jobs, bays, technicians, horizon) and what it
returned (placements and unscheduled jobs), and lists every broken rule. It is pure: no database,
no solver. It is written from the rules, not from the solver's constraint code, so a bug in how
the model is built shows up here instead of on the shop floor.

Each violation has a machine code and a sentence a person can read:

  missing           a job is neither placed nor reported unscheduled
  both              a job is placed and also reported unscheduled
  unknown_job       a placement for a job nobody asked for
  wrong_duration    a placement whose length is not the job's labour time
  unknown_bay       placed in a bay this store doesn't have
  unknown_tech      given to a technician who isn't working here today
  bay_overlap       two jobs in one bay at the same time
  tech_overlap      one technician on two jobs at the same time
  missing_skill     the technician lacks a skill the job needs
  excluded_tech     given back to a technician who handed the job over
  outside_shift     starts before the technician's shift, or ends after it (plus approved overtime)
  outside_day       starts before slot 0 or ends after the plan's horizon
  too_early         starts before its earliest slot (now, the booked time, or the part's arrival)
  out_of_order      a found repair starts before the job it must follow has ended (or that job isn't done)
  pinned_moved      a job already under way was moved, or dropped
"""
from dataclasses import asdict, dataclass
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence

# The codes, for callers that branch on them
CODES = (
    "missing", "both", "unknown_job", "wrong_duration", "unknown_bay", "unknown_tech", "bay_overlap",
    "tech_overlap", "missing_skill", "excluded_tech", "outside_shift", "outside_day", "too_early",
    "out_of_order", "pinned_moved",
)


@dataclass(frozen=True)
class Violation:
    code: str
    message: str
    job: Optional[int] = None  # the job key it is about (the first one, for an overlap)
    other: Optional[int] = None  # the second job of an overlap or an ordering rule

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _get(obj: Any, name: str, default: Any = None) -> Any:
    """Read a field from a dataclass/object or a dict alike (placements may come from JSON)."""
    if isinstance(obj, Mapping):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _span(s: int, e: int) -> str:
    return f"slots {s}-{e}"


def check(
    jobs: Sequence[Any],
    bays: Iterable[int],
    techs: Sequence[Any],
    horizon: int,
    placements: Mapping[int, Any],
    unscheduled: Iterable[int] = (),
) -> List[Violation]:
    """
    Every rule the plan breaks; an empty list means the plan is sound.

    jobs / techs: scheduler.Job / scheduler.Tech (or anything with the same fields).
    placements: job key -> object with bay, tech, start, end (slots, end exclusive).
    unscheduled: the job keys reported as not fitting today (a dict of key -> reason works too).
    """
    out: List[Violation] = []
    bay_ids = set(bays)
    tech_by_id = {_get(t, "id"): t for t in techs}
    job_by_key = {_get(j, "key"): j for j in jobs}
    left_out = set(unscheduled)

    # 1. Every job is accounted for exactly once, and nothing extra is placed.
    for key in job_by_key:
        if key not in placements and key not in left_out:
            out.append(Violation("missing", f"Job {key} is neither in the plan nor reported as not fitting today.", key))
        elif key in placements and key in left_out:
            out.append(Violation("both", f"Job {key} is in the plan and also reported as not fitting today.", key))
    for key in placements:
        if key not in job_by_key:
            out.append(Violation("unknown_job", f"The plan places job {key}, which was never asked for.", key))

    # 2. Each placement on its own.
    for key, p in placements.items():
        job = job_by_key.get(key)
        if job is None:
            continue
        bay, tech_id, start, end = _get(p, "bay"), _get(p, "tech"), _get(p, "start"), _get(p, "end")
        duration = _get(job, "duration")
        fixed = _get(job, "fixed")

        if end - start != duration:
            out.append(Violation("wrong_duration",
                                 f"Job {key} runs {end - start} slots ({_span(start, end)}) but needs {duration}.", key))
        if bay not in bay_ids:
            out.append(Violation("unknown_bay", f"Job {key} is in bay {bay}, which isn't one of this store's bays.", key))
        tech = tech_by_id.get(tech_id)
        if tech is None:
            out.append(Violation("unknown_tech", f"Job {key} is given to technician {tech_id}, who isn't working here today.", key))
        if start < 0 or end > horizon:
            out.append(Violation("outside_day",
                                 f"Job {key} runs {_span(start, end)}, outside the plan's day (slots 0-{horizon}).", key))

        if fixed:
            # Already under way: it stays exactly where it is. Its shift, skills and earliest time
            # were settled when it started, so they aren't re-judged here.
            f_bay, f_tech, f_start = fixed
            if (bay, tech_id, start) != (f_bay, f_tech, f_start):
                out.append(Violation(
                    "pinned_moved",
                    f"Job {key} is under way in bay {f_bay} with technician {f_tech} from slot {f_start}, "
                    f"but the plan has it in bay {bay} with technician {tech_id} from slot {start}.", key))
            continue

        if tech is not None:
            missing = set(_get(job, "skills") or ()) - set(_get(tech, "skills") or ())
            if missing:
                out.append(Violation("missing_skill",
                                     f"Job {key} needs {', '.join(sorted(missing))}, which technician {tech_id} can't do.", key))
            if tech_id in set(_get(job, "exclude_techs") or ()):
                out.append(Violation("excluded_tech",
                                     f"Job {key} went back to technician {tech_id}, who handed it over today.", key))
            s_start, s_end = _get(tech, "shift_start"), _get(tech, "shift_end")
            allowed_end = s_end + (_get(job, "overtime") or 0)
            if start < s_start or end > allowed_end:
                out.append(Violation(
                    "outside_shift",
                    f"Job {key} runs {_span(start, end)}, outside technician {tech_id}'s shift "
                    f"({_span(s_start, allowed_end)}{' with overtime' if allowed_end != s_end else ''}).", key))
        earliest = _get(job, "earliest") or 0
        if start < earliest:
            out.append(Violation("too_early",
                                 f"Job {key} starts at slot {start}, before it can (slot {earliest}: now, its booked time or its part).", key))

    # 3. Pinned jobs that were dropped although their bay and technician are here.
    for key, job in job_by_key.items():
        fixed = _get(job, "fixed")
        if fixed and key not in placements and fixed[0] in bay_ids and fixed[1] in tech_by_id:
            out.append(Violation("pinned_moved", f"Job {key} is under way but was left out of the plan.", key))

    # 4. A job that must follow another (same car) starts once that one has ended.
    for key, job in job_by_key.items():
        first = _get(job, "after")
        if first is None or key not in placements:
            continue
        if first not in placements:
            out.append(Violation("out_of_order",
                                 f"Job {key} must follow job {first}, which isn't in the plan.", key, first))
        elif _get(placements[key], "start") < _get(placements[first], "end"):
            out.append(Violation(
                "out_of_order",
                f"Job {key} starts at slot {_get(placements[key], 'start')}, before job {first} on the same car "
                f"ends (slot {_get(placements[first], 'end')}).", key, first))

    # 5. No bay, and no technician, holds two jobs at once (pairwise, in start order).
    for code, field_, noun in (("bay_overlap", "bay", "Bay"), ("tech_overlap", "tech", "Technician")):
        groups: Dict[Any, List[tuple]] = {}
        for key, p in placements.items():
            groups.setdefault(_get(p, field_), []).append((_get(p, "start"), _get(p, "end"), key))
        for owner, spans in groups.items():
            spans.sort()
            for i, (s1, e1, k1) in enumerate(spans):
                for s2, e2, k2 in spans[i + 1:]:
                    if s2 >= e1:
                        break  # sorted by start: nothing later overlaps this one
                    if s1 < e2 and e1 > s1 and e2 > s2:  # empty spans can't clash
                        out.append(Violation(
                            code,
                            f"{noun} {owner} has job {k1} ({_span(s1, e1)}) and job {k2} ({_span(s2, e2)}) at the same time.",
                            k1, k2))
    return out


def check_result(jobs: Sequence[Any], bays: Iterable[int], techs: Sequence[Any], horizon: int, result: Any) -> List[Violation]:
    """check() on a scheduler.Result."""
    return check(jobs, bays, techs, horizon, result.placements, result.unscheduled)
