from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from database import get_db
from trust import queue
from trust.audit import recent
from trust.insights import stocking_tips

router = APIRouter()


@router.get("/audit")
def get_audit(
    ro_id: Optional[int] = Query(None), limit: int = Query(200, ge=1, le=1000), db: Session = Depends(get_db)
) -> List[Dict[str, Any]]:
    """The decision log, newest first: who did what, what they saw, and why."""
    return recent(db, ro_id=ro_id, limit=limit)


@router.get("/insights/stocking")
def get_stocking_tips(store_id: Optional[int] = Query(None), db: Session = Depends(get_db)) -> List[Dict[str, Any]]:
    """The parts behind the most stalls in the last 30 days, and how many more to keep."""
    return stocking_tips(db, store_id=store_id)


@router.post("/scenarios/run")
def run_scenarios(n: int = Query(50, ge=1, le=200), seed: int = Query(7)) -> Dict[str, Any]:
    """Run the scenario test (usual way vs Missing Piece) and return the results table."""
    from scripts.scenarios import run

    return run(n=n, seed=seed, write=n == 50 and seed == 7)


@router.get("/scenarios/latest")
def latest_scenarios() -> Dict[str, Any]:
    """The last saved 50-scenario run (run it with POST /scenarios/run or python -m scripts.scenarios)."""
    from scripts.scenarios import latest

    return latest() or {}


@router.get("/queue/status")
def queue_status() -> Dict[str, Any]:
    """Whether the Redis event queue is connected, and each store stream's length and backlog."""
    return queue.status()
