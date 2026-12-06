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
        scheduler.add_job(night_check, "cron", hour=19, minute=0, id="night_check_job", replace_existing=True)
        from trust.reminders import check_all

        scheduler.add_job(check_all, "interval", seconds=30, id="approval_reminders", replace_existing=True)
        from trust.auto_text import flush_all

        # Earlier-pickup texts wait for the plan to settle (90 s), then go out as one text
        scheduler.add_job(flush_all, "interval", seconds=15, id="pickup_texts", replace_existing=True)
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

app.include_router(spot_router, tags=["Spot"])
app.include_router(source_router, tags=["Source"])
app.include_router(replan_router, tags=["Re-plan"])
app.include_router(customer_router, tags=["Customer"])
app.include_router(trust_router, tags=["Trust"])
app.include_router(workflow_router, tags=["Roles"])


@app.get("/health")
def health():
    return {"status": "ok", "service": "missing-piece"}
