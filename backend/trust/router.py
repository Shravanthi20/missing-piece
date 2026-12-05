from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from trust import queue
from trust.audit import recent
from trust.insights import restock, stocking_tips

router = APIRouter()


@router.get("/audit")
def get_audit(
    ro_id: Optional[int] = Query(None), limit: int = Query(200, ge=1, le=1000), db: Session = Depends(get_db)
) -> List[Dict[str, Any]]:
    """The decision log, newest first: who did what, what they saw, and why."""
    return recent(db, ro_id=ro_id, limit=limit)


@router.get("/insights/stocking")
def get_stocking_tips(store_id: Optional[int] = Query(None), top: int = Query(5, ge=1, le=50),
                      db: Session = Depends(get_db)) -> List[Dict[str, Any]]:
    """The parts behind the most stalls in the last 30 days, and how many more to keep, most money lost first."""
    return stocking_tips(db, store_id=store_id, top=top)


class RestockIn(BaseModel):
    store_id: int
    part_no: str
    qty: int = Field(gt=0, le=20)
    by: str = Field(default="Service manager", max_length=80)


@router.post("/insights/restock")
def post_restock(payload: RestockIn, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Order the extra units a stocking tip suggests: a sister-store transfer or a supplier order."""
    from fastapi import HTTPException

    try:
        return restock(payload.store_id, payload.part_no, payload.qty, payload.by, db)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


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


class TranslateIn(BaseModel):
    lang: str = Field(pattern="^(hi|kn|ta)$")
    texts: List[str] = Field(max_length=60)


@router.post("/translate")
def translate_screen_text(payload: TranslateIn):
    """Lines the backend wrote in English, in the app language. None = keep the English."""
    from trust.translate import translate_many

    texts = [t[:1000] for t in payload.texts]
    return {"lang": payload.lang, "texts": translate_many(texts, payload.lang)}


@router.get("/names")
def names_in_language(lang: str = Query(pattern="^(hi|kn|ta)$"), db: Session = Depends(get_db)):
    """People's names in the app language's script, for the technician's and customer's screens."""
    from trust.translate import people_names

    return {"lang": lang, "names": people_names(lang, db)}
