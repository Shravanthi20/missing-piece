"""
How the re-plan scales: replan.scheduler.solve timed on generated store days of growing size.

    cd backend && python -m scripts.scale                       # writes scripts/scale_results.md + .json
    cd backend && python -m scripts.scale --sizes 4,12 --days 3  # a quick run (does not overwrite the saved results)

Each day comes from the same generator as the scenario test (scripts/scenarios.make_scenario):
one technician per bay, every bay booked with back-to-back jobs from 8:00 to 18:00, and one stall
at 10:00 whose part comes from the source Missing Piece would pick. So the number of jobs grows in
proportion to the bays (about 8 a bay).

The solver runs as the app runs it (replan/service.py): a wall-clock limit of
settings.SOLVER_TIME_LIMIT_SECONDS (5 s by default) and no deterministic work limit, one search
worker. Times are wall-clock for the whole solve() call (building the model and solving), on
whatever machine runs this, so they vary a little between runs; the solver status (OPTIMAL =
proven optimal, FEASIBLE = a valid plan, not proven best when the time ran out) comes from
solve()'s Result.status (UNKNOWN = the time ran out before any plan was found; solve() then
leaves every not-yet-started job unplaced).

Where the app's limit found no plan for a size, the first two such days are solved again with a
30 s limit, to show whether a longer limit would have helped.
"""
import argparse
import json
import random
import statistics
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from config import settings
from scripts.scenarios import arrival_slot, choose_source, make_scenario, replan_day

DEFAULT_SIZES = (4, 12, 20, 40, 60)
DEFAULT_DAYS = 10
LONG_LIMIT = 30.0  # second look, in seconds, at sizes where the app's limit found no plan
LONG_DAYS = 2
SEED = 11
RESULTS_JSON = Path(__file__).with_name("scale_results.json")
RESULTS_MD = Path(__file__).with_name("scale_results.md")


def run(sizes: Sequence[int] = DEFAULT_SIZES, days: int = DEFAULT_DAYS, seed: int = SEED, write: bool = True,
        time_limit: Optional[float] = None, long_limit: float = LONG_LIMIT, long_days: int = LONG_DAYS) -> Dict[str, Any]:
    limit = settings.SOLVER_TIME_LIMIT_SECONDS if time_limit is None else time_limit
    rows: List[Dict[str, Any]] = []
    for size in sizes:
        rng = random.Random(seed * 1000 + size)
        bays = list(range(1, size + 1))
        runs, scs = [], []
        for d in range(1, days + 1):
            sc = make_scenario(rng, d, bays=bays, n_techs=size)
            scs.append(sc)
            res = replan_day(sc, arrival_slot(choose_source(sc, "mp")), time_limit=limit, work_limit=None)
            placed = res["plan"]
            runs.append({"day": d, "jobs": len(sc["jobs"]), "seconds": round(res["seconds"], 4), "status": res["status"],
                         "placed": len(placed), "unplaced": len(res["unplaced"]),
                         "late_jobs": sum(1 for j in sc["jobs"] if j["key"] in placed and placed[j["key"]][3] > j["promised"])})
        secs = [r["seconds"] for r in runs]
        # Where the app's limit gave no plan, does a longer one? (the first few such days only, to keep the run short)
        longer = []
        no_plan = [(sc, r) for sc, r in zip(scs, runs) if r["status"] not in ("OPTIMAL", "FEASIBLE")]
        for sc, r in no_plan[:long_days]:
            res = replan_day(sc, arrival_slot(choose_source(sc, "mp")), time_limit=long_limit, work_limit=None)
            longer.append({"day": r["day"], "seconds": round(res["seconds"], 3), "status": res["status"], "unplaced": len(res["unplaced"])})
        rows.append({
            "bays": size, "techs": size, "days": days,
            "jobs_avg": round(statistics.mean(r["jobs"] for r in runs), 1),
            "jobs_max": max(r["jobs"] for r in runs),
            "median_seconds": round(statistics.median(secs), 3),
            "max_seconds": round(max(secs), 3),
            "optimal": sum(r["status"] == "OPTIMAL" for r in runs),
            "feasible_only": sum(r["status"] == "FEASIBLE" for r in runs),
            "no_plan": sum(r["status"] not in ("OPTIMAL", "FEASIBLE") for r in runs),
            "unplaced_jobs": sum(r["unplaced"] for r in runs),
            "runs": runs,
            "longer_limit": longer,
        })

    table = "\n".join(
        [f"| Bays | Technicians | Jobs a day (avg / max) | Days | Median solve | Max solve | Proven optimal | Feasible, not proven | No plan | Jobs not fitted |",
         "|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
        + [f"| {r['bays']} | {r['techs']} | {r['jobs_avg']:.0f} / {r['jobs_max']} | {r['days']} | {r['median_seconds']:.2f} s | "
           f"{r['max_seconds']:.2f} s | {r['optimal']} of {r['days']} | {r['feasible_only']} | {r['no_plan']} | {r['unplaced_jobs']} |"
           for r in rows]
    )
    longer_rows = [(r["bays"], x) for r in rows for x in r["longer_limit"]]
    longer_table = "\n".join(
        [f"| Bays | Day | Status with a {long_limit:g} s limit | Solve | Jobs not fitted |", "|---:|---:|---|---:|---:|"]
        + [f"| {b} | {x['day']} | {x['status']} | {x['seconds']:.2f} s | {x['unplaced']} |" for b, x in longer_rows]
    ) if longer_rows else ""
    result = {"sizes": list(sizes), "days": days, "seed": seed, "time_limit_seconds": limit, "long_limit_seconds": long_limit,
              "rows": rows, "table_markdown": table, "longer_markdown": longer_table}
    if write:
        note = (f"Solver as the app runs it: {limit:g} s wall-clock limit, no deterministic work limit, one worker. "
                "Times are wall-clock for the whole `solve()` call (model building + search) on the machine that ran this. "
                "\"Proven optimal\" is CP-SAT's OPTIMAL status; \"feasible, not proven\" means the time limit ended the search "
                "with a valid plan that may not be the best. \"Jobs not fitted\" counts jobs the plan left for another day, summed over the days.")
        RESULTS_MD.write_text(
            f"# Re-plan scale benchmark\n\nGenerated {datetime.now():%Y-%m-%d %H:%M} by `python -m scripts.scale` "
            f"({days} generated days per size, one stall per day, seed {seed}).\n\n{table}\n\n{note}\n"
            + (f"\n## Where the app's limit found no plan\n\nThe same days again with a {long_limit:g} s limit "
               f"(at most {long_days} days per size):\n\n{longer_table}\n" if longer_table else ""), encoding="utf-8")
        result["ran_at"] = datetime.now().isoformat(timespec="seconds")
        RESULTS_JSON.write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def main(argv: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    ap = argparse.ArgumentParser(description="Time the re-plan on store days of growing size.")
    ap.add_argument("--sizes", type=str, default=",".join(map(str, DEFAULT_SIZES)), help="comma-separated bay counts")
    ap.add_argument("--days", type=int, default=DEFAULT_DAYS, help=f"days per size (default {DEFAULT_DAYS})")
    ap.add_argument("--write", action="store_true", help="save the results even for a non-default run")
    args = ap.parse_args(argv)
    sizes = [int(x) for x in args.sizes.split(",") if x.strip()]
    default = tuple(sizes) == DEFAULT_SIZES and args.days == DEFAULT_DAYS
    res = run(sizes=sizes, days=args.days, write=default or args.write)
    print(res["table_markdown"])
    if res["longer_markdown"]:
        print()
        print(res["longer_markdown"])
    return res


if __name__ == "__main__":
    main()
