import time
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

import clock
from config import settings
from trust.audit import AGENT, MANAGER, audit
from trust.queue import publish
from database import SessionLocal, get_db
from models import Bay, NightWarning, Part, RepairOrder, Stall, Stock, Store, Technician, Vehicle
from schemas import (
    BayCard,
    BoardOut,
    LlmToggleIn,
    NightCheckIn,
    NightCheckOut,
    NoteIn,
    PartStatusItem,
    RepairOrderOut,
    StallOut,
    StallsResponse,
    SystemStatus,
)
from seed import seed_database
from spot.night_check import _build_warning_out, night_check
from spot.note_reader import llm_provider, read_note
from spot.parts_map import parts_for_job
from spot.stock_check import check_stock
from spot.vin import fit_part

router = APIRouter()

ACTIVE_RO_STATUSES = ("scheduled", "in_progress", "stalled")


def _vehicle_label(vehicle: Optional[Vehicle], fallback: str = "") -> str:
    if not vehicle:
        return fallback
    return f"{vehicle.year} {vehicle.make} {vehicle.model} {vehicle.engine}"


def _as_utc(value: Optional[datetime]) -> Optional[datetime]:
    """Stored timestamps are naive UTC; tag them so the browser shows local time correctly."""
    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=timezone.utc)


def _available(db: Session, store_id: int, part_no: str) -> int:
    stock = db.query(Stock).filter(Stock.store_id == store_id, Stock.part_no == part_no).first()
    return max(0, stock.qty - stock.reserved) if stock else 0


def _part_source(part: Optional[Part], stall: Stall, job_type: str, job_categories: Optional[List[str]] = None) -> str:
    if part and stall.note_category and part.category.lower() == stall.note_category.lower():
        return "Tech note"
    if part and job_categories is not None and part.category.lower() not in job_categories:
        return "Earlier note"  # found by a previous note on this job, still on the stall
    return job_type.title() if job_type else "Job"


def _build_stall_out(stall: Stall, db: Session) -> StallOut:
    ro = db.query(RepairOrder).filter(RepairOrder.id == stall.ro_id).first()
    bay = db.query(Bay).filter(Bay.id == ro.bay_id).first() if ro and ro.bay_id else None
    tech = db.query(Technician).filter(Technician.id == ro.tech_id).first() if ro and ro.tech_id else None
    store = db.query(Store).filter(Store.id == ro.store_id).first() if ro else None
    vehicle = db.query(Vehicle).filter(Vehicle.vin == ro.vin).first() if ro else None
    job_type = ro.job_type if ro else ""
    job_categories = [c.lower() for c in parts_for_job(job_type, db=db)] if job_type else None

    parts_detail: List[PartStatusItem] = []
    for pno, status in [(p, "0 in stock") for p in stall.missing or []] + [
        (p, "In stock · held") for p in stall.held or []
    ]:
        part = db.query(Part).filter(Part.part_no == pno).first()
        parts_detail.append(
            PartStatusItem(
                part_no=pno,
                category=part.category if part else "unknown",
                name=part.name if part else pno,
                status=status,
                available_qty=_available(db, ro.store_id, pno) if ro and status != "0 in stock" else 0,
                source=_part_source(part, stall, job_type, job_categories),
            )
        )
    # The part named in the note is the headline; list it first.
    parts_detail.sort(key=lambda p: (p.source != "Tech note", p.status != "0 in stock"))

    needs_human = stall.read_by == "unrecognized" or (not stall.missing and not stall.held)
    if needs_human:
        parts_detail.insert(
            0,
            PartStatusItem(
                part_no="UNRECOGNIZED",
                category="unknown",
                name="Part not recognised in the note",
                status="needs a person to check",
                available_qty=0,
                source="Tech note",
            ),
        )

    return StallOut(
        id=stall.id,
        ro_id=stall.ro_id,
        bay=bay.name if bay else "Unassigned",
        vin=ro.vin if ro else "",
        vehicle_label=_vehicle_label(vehicle, ro.vin if ro else ""),
        tech_name=tech.name if tech else "Technician",
        note=stall.note,
        notes=stall.notes or ([{"text": stall.note, "flagged_at": stall.flagged_at, "category": stall.note_category}] if stall.note else []),
        missing=stall.missing or [],
        held=stall.held or [],
        parts_detail=parts_detail,
        read_by=stall.read_by,
        confidence=stall.confidence,
        note_category=stall.note_category,
        needs_human_check=needs_human,
        flagged_at=stall.flagged_at,
        status=stall.status,
        created_at=_as_utc(stall.created_at),
        started_at=clock.from_utc(stall.created_at) if stall.created_at else None,
        store_id=ro.store_id if ro else 0,
        store_name=store.name if store else "",
        job_type=job_type,
        customer_name=ro.customer_name if ro else "",
        promised_at=ro.promised_at if ro else None,
        idle_cost_per_hour=settings.IDLE_BAY_COST_PER_HOUR,
    )


@router.post("/notes", response_model=StallOut)
def post_note(payload: NoteIn, db: Session = Depends(get_db)):
    """
    Spot entry point: read a technician's note for an RO, match job + discovered
    part to the car's VIN, check stock (soft-holding available parts), and create a Stall.
    Posting again for an RO that already has an open stall updates that stall.
    """
    started = time.perf_counter()
    ro = db.query(RepairOrder).filter(RepairOrder.id == payload.ro_id).first()
    if not ro:
        raise HTTPException(status_code=404, detail=f"Repair order #{payload.ro_id} not found")
    if not payload.note.strip():
        raise HTTPException(status_code=422, detail="The technician note is empty")

    note_res = read_note(payload.note, db=db)
    discovered_category = note_res.get("part_category")
    read_by = note_res.get("read_by", "unrecognized")
    confidence = note_res.get("confidence", 0.0)

    # Expand the booked job's parts plus the part found in the technician's note
    categories = parts_for_job(ro.job_type, db=db)
    if discovered_category and discovered_category not in categories:
        categories.insert(0, discovered_category)

    part_nos: List[str] = []
    if read_by != "unrecognized":
        for cat in categories:
            matched = fit_part(ro.vin, cat, db=db)
            if matched:
                part_nos.append(matched)

    stall = (
        db.query(Stall)
        .filter(Stall.ro_id == ro.id, Stall.status == "open")
        .order_by(Stall.id.desc())
        .first()
    )
    # A new note adds to what earlier notes found; it never erases a part that is still
    # missing (e.g. "engine oil low" after "water pump leaking" keeps the pump on the job).
    if stall is not None:
        for pno in stall.missing or []:
            if pno not in part_nos:
                part_nos.append(pno)

    stock_res = check_stock(ro.store_id, part_nos, db=db)
    flagged_at = payload.flagged_at or clock.now().strftime("%I:%M %p").lstrip("0")
    # Every part understood and on the shelf: the job isn't stuck. The note is still recorded
    # (status "clear") so the tech gets an answer, but the bay isn't blocked.
    all_on_shelf = read_by != "unrecognized" and not stock_res["missing"] and bool(stock_res["held"])
    # Was the car already being worked on? (A note on a booking that hasn't started doesn't
    # pin it in its bay when the day is re-planned.)
    under_way = ro.status == "in_progress" or (
        ro.status == "stalled" and stall is not None and any(n.get("under_way") for n in (stall.notes or []))
    )
    if all_on_shelf:
        if ro.status == "stalled":
            ro.status = "in_progress"
    else:
        ro.status = "stalled"

    entry = {"text": payload.note.strip(), "flagged_at": flagged_at, "category": discovered_category, "under_way": under_way,
             "read_by": read_by, "why_not_ai": note_res.get("fallback_reason")}
    if stall is None:
        # A new stuck job: the idle clock and the flag time start here, once.
        stall = Stall(ro_id=ro.id, status="open", flagged_at=flagged_at, created_at=datetime.utcnow(), notes=[])
        db.add(stall)
    elif not stall.notes:
        stall.notes = [{"text": stall.note, "flagged_at": stall.flagged_at, "category": stall.note_category}]
    stall.notes = list(stall.notes or []) + [entry]
    stall.note = payload.note.strip()
    stall.missing = stock_res["missing"]
    stall.held = stock_res["held"]
    stall.read_by = read_by
    stall.confidence = confidence
    stall.note_category = discovered_category
    stall.status = "clear" if all_on_shelf else "open"
    names = lambda pnos: ", ".join(  # noqa: E731
        (db.query(Part).filter(Part.part_no == p).first() or Part(category=p)).category for p in pnos
    )
    if all_on_shelf:
        action, why = "parts_on_shelf", f"Everything on the shelf: {names(stock_res['held'])} set aside. Nothing is stuck."
    elif read_by == "unrecognized" or not (stock_res["missing"] or stock_res["held"]):
        action, why = "needs_person", "The note doesn't name a part: a person needs to check the car."
    else:
        action = "stall_flagged"
        why = f"No {names(stock_res['missing'])} on the shelf" + (f"; {names(stock_res['held'])} set aside" if stock_res["held"] else "")
    audit(db, AGENT, action,
          {"ro_id": ro.id, "store_id": ro.store_id, "note": payload.note.strip(), "read_by": read_by,
           "part": discovered_category, "missing": stock_res["missing"], "held": stock_res["held"],
           **({"booked": True} if payload.booked else {})}, why)
    db.commit()
    publish(ro.store_id, "note_added", ro_id=ro.id, status=stall.status)
    db.refresh(stall)

    out = _build_stall_out(stall, db)
    out.processing_ms = int((time.perf_counter() - started) * 1000)
    out.evidence = note_res.get("evidence")
    out.fallback_reason = note_res.get("fallback_reason")
    return out


@router.get("/stalls", response_model=StallsResponse)
def get_stalls(db: Session = Depends(get_db)):
    """Return all open stalls and night-before warnings."""
    stalls = db.query(Stall).filter(Stall.status == "open").order_by(Stall.id.desc()).all()
    warnings = (
        db.query(NightWarning)
        .filter(NightWarning.check_date >= clock.today())
        .order_by(NightWarning.check_date.asc(), NightWarning.ro_id.asc())
        .all()
    )
    return StallsResponse(
        stalls=[_build_stall_out(s, db) for s in stalls],
        night_warnings=[_build_warning_out(w, db) for w in warnings],
    )


@router.get("/stalls/{stall_id}", response_model=StallOut)
def get_stall(stall_id: int, db: Session = Depends(get_db)):
    stall = db.query(Stall).filter(Stall.id == stall_id).first()
    if not stall:
        raise HTTPException(status_code=404, detail=f"Stall #{stall_id} not found")
    return _build_stall_out(stall, db)


@router.post("/stalls/{stall_id}/dismiss", response_model=StallOut)
def dismiss_stall(stall_id: int, db: Session = Depends(get_db)):
    """Close a stall raised by mistake (e.g. a person checked and nothing is missing)."""
    stall = db.query(Stall).filter(Stall.id == stall_id).first()
    if not stall:
        raise HTTPException(status_code=404, detail=f"Stall #{stall_id} not found")
    stall.status = "dismissed"
    ro = db.query(RepairOrder).filter(RepairOrder.id == stall.ro_id).first()
    if ro and ro.status == "stalled":
        ro.status = "in_progress"
    audit(db, MANAGER, "stall_dismissed", {"ro_id": stall.ro_id, "store_id": ro.store_id if ro else None}, "Dismissed by the manager")
    db.commit()
    if ro:
        publish(ro.store_id, "ro_changed", ro_id=ro.id)
    db.refresh(stall)
    return _build_stall_out(stall, db)


@router.post("/checks/night", response_model=NightCheckOut)
def run_night_check(
    payload: Optional[NightCheckIn] = Body(default=None),
    db: Session = Depends(get_db),
):
    """Run the night-before stock check for tomorrow's (or specified date's) bookings."""
    target = (payload.date if payload and payload.date else None) or (clock.today() + timedelta(days=1))
    warnings = night_check(target_date=target, db=db)
    audit(db, AGENT, "night_check", {"date": target.isoformat(), "warnings": [w.ro_id for w in warnings]},
          f"{len(warnings)} of the bookings for {target.strftime('%a')} {target.day} {target.strftime('%b')} "
          f"{'is' if len(warnings) == 1 else 'are'} missing a part")
    db.commit()
    return NightCheckOut(check_date=target, warnings_count=len(warnings), warnings=warnings)


@router.get("/board", response_model=BoardOut)
def get_board(store_id: int = Query(1), db: Session = Depends(get_db)):
    """Today's bay board for one store: what is in each bay and whether it is blocked."""
    store = db.query(Store).filter(Store.id == store_id).first()
    if not store:
        raise HTTPException(status_code=404, detail=f"Store #{store_id} not found")

    today = clock.today()
    ros = (
        db.query(RepairOrder)
        .filter(
            RepairOrder.store_id == store_id,
            RepairOrder.scheduled_date == today,
            RepairOrder.status.in_(ACTIVE_RO_STATUSES),
        )
        .order_by(RepairOrder.promised_at.asc())
        .all()
    )
    open_stalls: Dict[int, int] = {
        s.ro_id: s.id for s in db.query(Stall).filter(Stall.status == "open").all()
    }
    # Stalls whose fix was approved in Source: the part is on its way.
    sourced_stalls: Dict[int, int] = {
        s.ro_id: s.id for s in db.query(Stall).filter(Stall.status == "sourced").all()
    }
    techs = {t.id: t.name for t in db.query(Technician).filter(Technician.store_id == store_id).all()}

    cards: List[BayCard] = []
    for bay in db.query(Bay).filter(Bay.store_id == store_id).order_by(Bay.id).all():
        in_bay = [r for r in ros if r.bay_id == bay.id]
        # The car physically in the bay comes first, then the queue by promise time.
        in_bay.sort(key=lambda r: (r.status not in ("stalled", "in_progress"), r.promised_at))
        if not in_bay:
            cards.append(BayCard(bay_id=bay.id, bay=bay.name, status="free"))
            continue
        current = in_bay[0]
        if current.id in open_stalls:
            status = "blocked"
        elif current.id in sourced_stalls:
            status = "waiting"
        elif current.status in ("in_progress", "stalled"):
            status = "working"
        else:
            status = "booked"
        vehicle = db.query(Vehicle).filter(Vehicle.vin == current.vin).first()
        cards.append(
            BayCard(
                bay_id=bay.id,
                bay=bay.name,
                status=status,
                ro_id=current.id,
                job_type=current.job_type,
                customer_name=current.customer_name,
                vehicle_label=_vehicle_label(vehicle, current.vin),
                tech_name=techs.get(current.tech_id),
                promised_at=current.promised_at,
                stall_id=open_stalls.get(current.id, sourced_stalls.get(current.id)),
                queue=[r.id for r in in_bay[1:]],
            )
        )
    return BoardOut(store_id=store.id, store_name=store.name, bays=cards)


@router.get("/repair-orders", response_model=List[RepairOrderOut])
def list_repair_orders(
    store_id: Optional[int] = Query(None),
    on: Optional[date] = Query(None, description="Scheduled date; defaults to today"),
    db: Session = Depends(get_db),
):
    """Open repair orders, used by the note composer to pick an RO."""
    target = on or clock.today()
    q = db.query(RepairOrder).filter(
        RepairOrder.scheduled_date == target, RepairOrder.status.in_(ACTIVE_RO_STATUSES)
    )
    if store_id:
        q = q.filter(RepairOrder.store_id == store_id)
    out: List[RepairOrderOut] = []
    for ro in q.order_by(RepairOrder.store_id, RepairOrder.id).all():
        bay = db.query(Bay).filter(Bay.id == ro.bay_id).first() if ro.bay_id else None
        tech = db.query(Technician).filter(Technician.id == ro.tech_id).first() if ro.tech_id else None
        vehicle = db.query(Vehicle).filter(Vehicle.vin == ro.vin).first()
        out.append(
            RepairOrderOut(
                id=ro.id,
                store_id=ro.store_id,
                bay=bay.name if bay else "Unassigned",
                job_type=ro.job_type,
                customer_name=ro.customer_name,
                vehicle_label=_vehicle_label(vehicle, ro.vin),
                vin=ro.vin,
                tech_name=tech.name if tech else "",
                status=ro.status,
                scheduled_date=ro.scheduled_date,
                promised_at=ro.promised_at,
                duration_minutes=ro.duration_minutes,
            )
        )
    return out


def _system_status() -> SystemStatus:
    url = settings.DATABASE_URL
    return SystemStatus(
        llm_enabled=settings.LLM_ENABLED,
        llm_provider=llm_provider(),
        llm_timeout_seconds=settings.LLM_TIMEOUT_SECONDS,
        database="sqlite" if url.startswith("sqlite") else "postgresql",
        demo_mode=settings.DEMO_MODE,
        idle_bay_cost_per_hour=settings.IDLE_BAY_COST_PER_HOUR,
        shop_now=clock.now(),
        shop_clock_shifted=clock.is_shifted(),
        shop_offset_seconds=clock.offset_seconds(),
        shop_clock_paused=clock.paused(),
        demo_epoch=_epoch(),
    )


def _epoch() -> str:
    """When the demo was last reset (or first seeded)."""
    import json as _json

    from models import AppState

    with SessionLocal() as db:
        row = db.query(AppState).filter(AppState.key == "demo_epoch").first()
        return _json.loads(row.value) if row else ""


@router.get("/system/status", response_model=SystemStatus)
def system_status():
    return _system_status()


@router.post("/system/llm", response_model=SystemStatus)
def toggle_llm(payload: LlmToggleIn):
    """Switch the AI layer on or off at runtime, to show the keyword fallback live."""
    settings.LLM_ENABLED = payload.enabled
    return _system_status()


@router.post("/demo/reset")
def demo_reset():
    """Drop and reseed the demo data so the demo starts from the same state every time.
    The background jobs pause meanwhile, and a second reset waits for the first."""
    if not settings.DEMO_MODE:
        raise HTTPException(status_code=403, detail="Demo reset is turned off (DEMO_MODE=false)")
    from workflow.locks import demo_gate

    with demo_gate:
        return _reset()


def _reset():
    from workflow.locks import resetting, wait_for_requests

    resetting.set()  # new requests wait (main.py) ...
    try:
        wait_for_requests()  # ... and the ones already running finish first
        return _rebuild()
    finally:
        resetting.clear()


def _rebuild():
    import json as _json
    import secrets

    from models import AppState

    with SessionLocal() as db:
        # Each customer keeps the same private link, so a customer's screen that's open stays on their car
        links = [(r.key, r.value) for r in db.query(AppState).filter(AppState.key.like("link%")).all()]
        db.rollback()  # end this read before the tables are dropped, or the drop waits on it forever
        seed_database(db, reset=True)
        for key, value in links:
            # The saved link wins over one made meanwhile, so an open customer screen stays on its car
            db.query(AppState).filter(AppState.key == key).delete()
            db.add(AppState(key=key, value=value))
        db.flush()
        epoch = f"{datetime.now(timezone.utc).isoformat()}-{secrets.token_hex(3)}"
        db.query(AppState).filter(AppState.key == "demo_epoch").delete()
        db.add(AppState(key="demo_epoch", value=_json.dumps(epoch)))
        db.commit()
    from trust.queue import clear_streams

    cleared = clear_streams()  # old events must not re-plan the fresh day
    import demo_guard

    demo_guard.was_reset()  # a clean morning: nothing to auto-reset until someone changes something
    return {"status": "reset", "streams_cleared": cleared, "demo_epoch": epoch}


def _answers(url: str) -> bool:
    """The address answers with the app (any 2xx/3xx), within a few seconds."""
    import httpx

    try:
        return httpx.get(url.rstrip("/") + "/", timeout=6, follow_redirects=True).status_code < 400
    except httpx.HTTPError:
        return False


def preflight_problems() -> list:
    """What would make the presenter's walkthrough show something wrong, before step 1 starts."""
    from workflow.links import _local

    problems = []
    if not settings.APP_URL.strip() or _local(settings.APP_URL):
        problems.append(
            f"APP_URL is {settings.APP_URL.strip() or 'not set'}, so customer texts would carry a link only this computer can open. "
            "Set APP_URL in backend/.env to the public address (your tunnel), then restart the backend.")
    elif not _answers(settings.APP_URL):
        problems.append(
            f"APP_URL ({settings.APP_URL.strip()}) doesn't answer, so the link in customer texts wouldn't open. "
            "A quick tunnel gets a new address each time it restarts: start it, put its address in backend/.env, restart the backend.")
    if not settings.LLM_ENABLED:
        problems.append("The AI is switched off, so Ravi's voice note would be read by keyword rules. Switch the AI on first.")
    return problems


@router.get("/demo/preflight")
def demo_preflight():
    """The walkthrough's checks before step 1: customer links must be public, the AI must be on."""
    problems = preflight_problems()
    return {"ok": not problems, "problems": problems, "app_url": settings.APP_URL}


@router.post("/demo/clock/pause")
def clock_pause(request: Request):
    """The guided walkthrough holds the shop clock (and calls this as its heartbeat while it runs).
    It also takes (and keeps) the presenter lock for the tab that runs it: see demo_guard."""
    import demo_guard
    from workflow.locks import demo_gate

    if not demo_guard.take(request.headers.get("x-demo-client")):
        raise HTTPException(status_code=423, detail=demo_guard.LOCKED_MESSAGE)

    if not demo_gate.acquire(timeout=15):  # a reset is running: the next heartbeat holds the new day
        return {"paused": False, "shop_now": clock.now()}
    try:
        return {"paused": True, "shop_now": clock.pause()}
    finally:
        demo_gate.release()


@router.post("/demo/clock/resume")
def clock_resume(request: Request):
    """The walkthrough ended or stopped: the shop clock runs again from where it was held, and the
    presenter lock is given back."""
    import demo_guard

    clock.resume()
    demo_guard.release(request.headers.get("x-demo-client"))
    return {"paused": False, "shop_now": clock.now()}


@router.get("/demo/sarvam-usage")
def sarvam_usage(reset: bool = False):
    """Sarvam requests since the backend started (or the last reset=true): answered from the saved
    answers ("hits") vs real calls that spend credits ("calls"), by kind."""
    import sarvam_cache

    return sarvam_cache.stats(reset=reset)


@router.post("/demo/booked-check")
def demo_booked_check(ro_id: Optional[int] = None):
    """Run the booked-parts check now instead of waiting up to 15 s for the background run. Same rule:
    only bookings whose start is within the lead time. With ro_id, the shop clock first skips to that
    booking's check time (its start minus the lead) if that is still ahead, as the Director's skips do."""
    if not settings.DEMO_MODE:
        raise HTTPException(status_code=403, detail="Demo controls are turned off (DEMO_MODE=false)")
    from models import RepairOrder
    from workflow.booked import check_at, source_booked_parts

    with SessionLocal() as db:
        ro = db.query(RepairOrder).filter(RepairOrder.id == ro_id).first() if ro_id else None
        if ro_id and ro is None:
            raise HTTPException(status_code=404, detail=f"Repair order #{ro_id} not found")
        if ro is not None:
            ahead = (check_at(ro) - clock.now()).total_seconds()
            if ahead > 0:
                clock.set_offset(clock.offset_seconds() + ahead, db=db)
                db.commit()  # saved now: every screen (and the flag's time) reads the same clock
        started = source_booked_parts(db, run_now=True)
    return {"stalls": started, "shop_now": clock.now().isoformat()}


class AdvanceIn(BaseModel):
    minutes: int = Field(gt=0, le=240)


@router.post("/demo/advance")
def demo_advance(payload: AdvanceIn):
    """Move the shop clock forward (demo only), e.g. to show a customer reminder falling due."""
    if not settings.DEMO_MODE:
        raise HTTPException(status_code=403, detail="Demo controls are turned off (DEMO_MODE=false)")
    from trust.reminders import check

    with SessionLocal() as db:
        clock.set_offset(clock.offset_seconds() + payload.minutes * 60, db=db)
        db.commit()
        done = check(db)
        from replan.arrivals import arrive_due

        arrived = arrive_due(db)  # a van that fell due in the skipped time is checked in at once
    return {**_system_status().model_dump(), "reminders": done, "arrived": arrived}
