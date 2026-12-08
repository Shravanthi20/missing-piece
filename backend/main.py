import asyncio
import threading
from contextlib import asynccontextmanager
from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from config import settings

from database import Base, engine, SessionLocal
from llm import warm_up
from seed import seed_database
from spot.night_check import night_check
from spot.router import router as spot_router
from source.router import router as source_router
from replan.router import router as replan_router
from customer.router import router as customer_router
from trust.router import router as trust_router
from workflow.router import router as workflow_router
import workflow.push  # noqa: F401  (phone notifications for customer texts and chat replies)
import live  # noqa: F401  (the "something changed" signal for open screens, GET /stream)

scheduler = BackgroundScheduler()


@asynccontextmanager
async def lifespan(app: FastAPI):
    from sqlalchemy import inspect as _inspect

    fresh = not _inspect(engine).has_table("stores")
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_database(db, reset=False)
    if not fresh:
        _stale_demo_on_start()

    # Warm the AI in the background so startup isn't held up waiting on it
    threading.Thread(target=warm_up, name="ai-warm-up", daemon=True).start()

    # Schedule night-before check every evening at 19:00
    if not scheduler.running:
        from workflow.locks import unless_resetting as quiet

        scheduler.add_job(quiet(night_check), "cron", hour=19, minute=0, id="night_check_job", replace_existing=True)
        from trust.reminders import check_all

        scheduler.add_job(quiet(check_all), "interval", seconds=30, id="approval_reminders", replace_existing=True)
        from trust.auto_text import flush_all

        # Earlier-pickup texts wait for the plan to settle (90 s), then go out as one text
        scheduler.add_job(quiet(flush_all), "interval", seconds=15, id="pickup_texts", replace_existing=True)
        from workflow.booked import run_check as source_booked

        # A booked job's own part that isn't on the shelf is found before the technician gets to it
        scheduler.add_job(quiet(source_booked), "interval", seconds=15, id="booked_parts", replace_existing=True)
        from replan.arrivals import run_check as arrive_due

        # Demo: a sister-store part is checked in at the bay by itself once its van is due
        scheduler.add_job(quiet(arrive_due), "interval", seconds=5, id="demo_arrivals", replace_existing=True)
        if settings.DEMO_AUTO_RESET_MINUTES > 0:
            import demo_guard

            # Shared hosted demo: back to a clean morning after a while with nobody changing anything
            scheduler.add_job(demo_guard.auto_reset, "interval", seconds=60, id="demo_auto_reset", replace_existing=True)
        scheduler.start()
    yield
    if scheduler.running:
        scheduler.shutdown(wait=False)


app = FastAPI(
    title="Missing Piece API",
    description="AI-powered Service Parts Shortage Resolver Agent",
    version="0.2.0",
    lifespan=lifespan,
)

def _stale_demo_on_start() -> None:
    """With DEMO_AUTO_RESET_MINUTES, a restart (a free host wakes up after sleeping, which it only
    does after 15 idle minutes) starts on a clean morning if the last reset is older than that."""
    minutes = settings.DEMO_AUTO_RESET_MINUTES
    if minutes <= 0 or not settings.DEMO_MODE:
        return
    from datetime import datetime, timezone

    from spot.router import _epoch, _reset

    try:
        epoch = _epoch()
        since = datetime.fromisoformat(epoch.rsplit("-", 1)[0]) if epoch else None
    except ValueError:
        since = None
    if since is None or (datetime.now(timezone.utc) - since).total_seconds() >= minutes * 60:
        _reset()


# Paths that skip the per-request work below (keep-alive pings must stay cheap: no database at all)
_QUIET_PATHS = {"/health", "/stream"}
_TAKES_RESET_LOCK = {"/demo/reset", "/demo/clock/pause"}


@app.middleware("http")
async def remember_public_address(request, call_next):
    """Customer links in texts use the address the app is opened at (a tunnel) when APP_URL is local.
    Also: the shared demo's guard (presenter lock, admin token) and the shop clock headers."""
    if request.url.path in _QUIET_PATHS or request.method == "OPTIONS":
        return await call_next(request)
    if request.url.path in _TAKES_RESET_LOCK:  # these take their own turn with a reset (workflow/locks.demo_gate)
        return await _serve(request, call_next)
    from workflow.locks import request_ended, request_started, resetting

    # A demo reset is rebuilding the tables: answer from the fresh data a moment later, not with an error
    for _ in range(300):  # up to 15 s
        if not resetting.is_set():
            break
        await asyncio.sleep(0.05)
    request_started()
    try:
        return await _serve(request, call_next)
    finally:
        request_ended()


async def _serve(request, call_next):
    import demo_guard
    from workflow.links import saw_request

    h = request.headers
    saw_request(h.get("origin"), h.get("x-forwarded-host") or h.get("host"), h.get("x-forwarded-proto"))
    client = h.get("x-demo-client")
    refused = demo_guard.check(request.method, request.url.path, client, h.get("x-demo-token"))
    if refused:
        status, message = refused
        response = JSONResponse({"detail": message, "presentation_running": status == 423}, status_code=status)
    else:
        demo_guard.saw(request.method, request.url.path)
        response = await call_next(request)
    # Where the shop clock is, on every answer: a screen that sees it change moves every other screen too
    import clock

    response.headers["X-Shop-Offset"] = f"{clock.offset_seconds():.0f}"
    response.headers["X-Shop-Paused"] = "1" if clock.paused() else ""
    # A presentation is running in another tab: this screen shows "you can watch, changes are paused"
    response.headers["X-Demo-Locked"] = "1" if demo_guard.locked_for(client) else ""
    return response


# Added last so it wraps everything above: a refused demo control (423) still carries CORS headers,
# and the browser may read the shop clock headers when the app and the API are on different hosts.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Shop-Offset", "X-Shop-Paused", "X-Demo-Locked"],
)


app.include_router(spot_router, tags=["Spot"])
app.include_router(source_router, tags=["Source"])
app.include_router(replan_router, tags=["Re-plan"])
app.include_router(customer_router, tags=["Customer"])
app.include_router(trust_router, tags=["Trust"])
app.include_router(workflow_router, tags=["Roles"])


@app.get("/stream", include_in_schema=False)
async def stream(request: Request):
    """Server-Sent Events: a version number each time something is saved, so open screens refresh at
    once. The screens keep polling too; this only makes them faster. See live.py."""
    return StreamingResponse(
        live.stream(request.is_disconnected),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@app.get("/health")
@app.head("/health", include_in_schema=False)
async def health():
    """Keep-alive ping: no database, no clock, nothing written. Async, so it answers on the event loop
    instead of queuing behind slow requests in the thread pool (a plan, an AI call)."""
    return {"status": "ok", "service": "missing-piece"}
