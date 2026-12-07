import threading
from contextlib import asynccontextmanager
from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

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

scheduler = BackgroundScheduler()


@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_database(db, reset=False)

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

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def remember_public_address(request, call_next):
    """Customer links in texts use the address the app is opened at (a tunnel) when APP_URL is local."""
    from workflow.links import saw_request

    h = request.headers
    saw_request(h.get("origin"), h.get("x-forwarded-host") or h.get("host"), h.get("x-forwarded-proto"))
    response = await call_next(request)
    # Where the shop clock is, on every answer: a screen that sees it change moves every other screen too
    import clock

    response.headers["X-Shop-Offset"] = f"{clock.offset_seconds():.0f}"
    response.headers["X-Shop-Paused"] = "1" if clock.paused() else ""
    return response


app.include_router(spot_router, tags=["Spot"])
app.include_router(source_router, tags=["Source"])
app.include_router(replan_router, tags=["Re-plan"])
app.include_router(customer_router, tags=["Customer"])
app.include_router(trust_router, tags=["Trust"])
app.include_router(workflow_router, tags=["Roles"])


@app.get("/health")
def health():
    return {"status": "ok", "service": "missing-piece"}
