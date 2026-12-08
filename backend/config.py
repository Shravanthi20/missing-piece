import os
from pathlib import Path

from dotenv import dotenv_values, load_dotenv

# Load backend/.env wherever the server is started from (env vars already set win).
load_dotenv(Path(__file__).resolve().parent / ".env")
# A .env at the repo root also works: it fills any key that is unset or empty after backend/.env.
for _k, _v in dotenv_values(Path(__file__).resolve().parent.parent / ".env").items():
    if _v and not os.environ.get(_k):
        os.environ[_k] = _v


def _database_url(url: str) -> str:
    """Hosted Postgres often hands out postgres://..., which SQLAlchemy 2 no longer accepts."""
    url = url.strip()
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://"):]
    return url


def _list(value: str) -> list:
    return [v.strip().rstrip("/") for v in value.split(",") if v.strip()]


class Settings:
    DATABASE_URL: str = _database_url(os.getenv("DATABASE_URL") or "postgresql://postgres:postgres@localhost:5432/missing_piece")
    # Browser origins allowed to call the API (comma list). "*" (the default) = any origin.
    CORS_ORIGINS: list = _list(os.getenv("CORS_ORIGINS", "*")) or ["*"]
    LLM_ENABLED: bool = os.getenv("LLM_ENABLED", "true").lower() in ("true", "1", "yes")
    LLM_TIMEOUT_SECONDS: float = float(os.getenv("LLM_TIMEOUT_SECONDS", "3.0"))
    # The "why #1" line is a longer answer than a note label, so it gets more time
    EXPLAIN_TIMEOUT_SECONDS: float = float(os.getenv("EXPLAIN_TIMEOUT_SECONDS", "8.0"))
    # A voice note is read after transcription and may come in two forms (as spoken, translated)
    # A customer who hasn't approved the extra repair: a reminder, then a call task for the manager
    APPROVAL_NUDGE_MINUTES: int = int(os.getenv("APPROVAL_NUDGE_MINUTES", "15"))
    APPROVAL_CALL_MINUTES: int = int(os.getenv("APPROVAL_CALL_MINUTES", "30"))
    # No answer this long after asking: the held part is released for other bays
    APPROVAL_RELEASE_MINUTES: int = int(os.getenv("APPROVAL_RELEASE_MINUTES", "45"))
    # No source has the part: "call the supplier" is followed up this many minutes later; the
    # other choices, and the customer's next update, the next day at this hour
    NO_SOURCE_CHECK_MINUTES: int = int(os.getenv("NO_SOURCE_CHECK_MINUTES", "120"))
    NO_SOURCE_UPDATE_HOUR: int = int(os.getenv("NO_SOURCE_UPDATE_HOUR", "12"))
    # Every shop day at this hour, a part nobody has is brought up again with this store's manager and the sister stores'
    NO_SOURCE_REMINDER_HOUR: int = int(os.getenv("NO_SOURCE_REMINDER_HOUR", "9"))
    # "I'll get the part myself": the car keeps its bay this long (unless another car needs the bay), then it's moved out
    BAY_HOLD_HOURS: float = float(os.getenv("BAY_HOLD_HOURS", "24"))
    # A car that went home is booked back in when its part arrives (source/rebook.py): the customer picks one of
    # REBOOK_SLOTS times; no pick after REBOOK_CALL_HOURS and the manager gets a call task
    REBOOK_SLOTS: int = int(os.getenv("REBOOK_SLOTS", "3"))
    REBOOK_LEAD_MINUTES: int = int(os.getenv("REBOOK_LEAD_MINUTES", "60"))
    REBOOK_CALL_HOURS: float = float(os.getenv("REBOOK_CALL_HOURS", "4"))
    # A part nobody comes back for: suppliers take it back for PART_RETURN_DAYS (unless a supplier says otherwise);
    # the manager is asked to return it or shelve it RETURN_WARN_DAYS before that
    PART_RETURN_DAYS: int = int(os.getenv("PART_RETURN_DAYS", "30"))
    RETURN_WARN_DAYS: int = int(os.getenv("RETURN_WARN_DAYS", "5"))
    # Supplier reliability (source/reliability.py): deliveries in the last RELIABILITY_DAYS; a supplier on time less
    # than RELIABILITY_ON_TIME_MIN of the time (with RELIABILITY_MIN_DELIVERIES or more) gets its lateness added
    RELIABILITY_DAYS: int = int(os.getenv("RELIABILITY_DAYS", "90"))
    RELIABILITY_MIN_DELIVERIES: int = int(os.getenv("RELIABILITY_MIN_DELIVERIES", "3"))
    RELIABILITY_ON_TIME_MIN: float = float(os.getenv("RELIABILITY_ON_TIME_MIN", "0.8"))
    # A repair the customer declined: remind them this many days later
    DEFERRED_REMINDER_DAYS: int = int(os.getenv("DEFERRED_REMINDER_DAYS", "14"))
    VOICE_AI_TIMEOUT_SECONDS: float = float(os.getenv("VOICE_AI_TIMEOUT_SECONDS", "15.0"))
    # The voice reader's second AI when the first one fails (quota, outage): Sarvam's chat model, same key as voice
    SARVAM_LLM_MODEL: str = os.getenv("SARVAM_LLM_MODEL", "sarvam-105b")
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    OPENAI_MODEL: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

    # Demo helpers (POST /demo/reset). Turn off outside local demos.
    DEMO_MODE: bool = os.getenv("DEMO_MODE", "true").lower() in ("true", "1", "yes")
    # The demo day is anchored on T: today's bookings sit at the same distance from T as
    # the story's times sit from 10:15 (Sarah's 1:00 PM promise = T + 2h45). Empty = the
    # moment the data is seeded or reset, rounded up to the next quarter hour. Set e.g.
    # DEMO_CLOCK=10:15 to pin the original story times (tests and rehearsals do this).
    DEMO_CLOCK: str = os.getenv("DEMO_CLOCK", "")
    # The store's time zone: the shop clock and every "today" follow it, whatever zone the server runs in.
    # Shared hosted demo. DEMO_ADMIN_TOKEN: when set, the demo controls (reset, shop clock, the
    # Director's events, AI on/off, the walkthrough) need the header X-Demo-Token; the presenter opens
    # the app once with ?presenter=<token>. Empty = anyone may use them (local demos, tests).
    DEMO_ADMIN_TOKEN: str = os.getenv("DEMO_ADMIN_TOKEN", "").strip()
    # Reset the demo by itself after this many minutes with no changes (and no walkthrough running). 0 = never.
    DEMO_AUTO_RESET_MINUTES: float = float(os.getenv("DEMO_AUTO_RESET_MINUTES", "0") or 0)
    STORE_TZ: str = os.getenv("STORE_TZ", "Asia/Kolkata")

    # Cost constants, in rupees like the bill. The environment names end in _INR so an older
    # .env that still has dollar values can't mix with rupee prices.
    IDLE_BAY_COST_PER_HOUR: float = float(os.getenv("IDLE_BAY_COST_PER_HOUR_INR", "3125.0"))
    LOANER_CAR_COST: float = float(os.getenv("LOANER_CAR_COST_INR", "1250.0"))

    # Source: sister-store transfers. Delivery time = distance / speed + packing time.
    TRANSFER_SPEED_KMH: float = float(os.getenv("TRANSFER_SPEED_KMH", "30.0"))
    TRANSFER_PACK_HOURS: float = float(os.getenv("TRANSFER_PACK_HOURS", "0.25"))
    # Transfer price = dealer cost (cheapest supplier price for the part) + handling fee;
    # the default is used when no supplier lists the part. Courier fee is the delivery cost.
    TRANSFER_HANDLING_FEE: float = float(os.getenv("TRANSFER_HANDLING_FEE_INR", "500.0"))
    TRANSFER_DEFAULT_PART_PRICE: float = float(os.getenv("TRANSFER_DEFAULT_PART_PRICE_INR", "3750.0"))
    TRANSFER_COURIER_FEE: float = float(os.getenv("TRANSFER_COURIER_FEE_INR", "750.0"))
    # Lending risk (lend_risk/): a sister store's next delivery is this many days away, and a lend
    # that gives it this chance or more of running short before then is "unsafe to lend".
    LEND_RESTOCK_DAYS: int = int(os.getenv("LEND_RESTOCK_DAYS", "3"))
    LEND_RISK_UNSAFE: float = float(os.getenv("LEND_RISK_UNSAFE", "0.20"))

    # Customer bill and payment (Razorpay test mode only: keys must start with rzp_test_).
    BILL_CURRENCY: str = "INR"
    BILL_TAX_RATE: float = float(os.getenv("BILL_TAX_RATE", "0.18"))  # GST
    RAZORPAY_KEY_ID: str = os.getenv("RAZORPAY_KEY_ID", "")
    RAZORPAY_KEY_SECRET: str = os.getenv("RAZORPAY_KEY_SECRET", "")

    # Technician voice notes: Sarvam speech-to-text (Hindi, Kannada, Tamil, English). Empty = voice off.
    SARVAM_API_KEY: str = os.getenv("SARVAM_API_KEY", "")
    SARVAM_STT_MODEL: str = os.getenv("SARVAM_STT_MODEL", "saaras:v4")
    SARVAM_TIMEOUT_SECONDS: float = float(os.getenv("SARVAM_TIMEOUT_SECONDS", "20"))

    # Where customers open the app (links in texts).
    APP_URL: str = os.getenv("APP_URL", "http://localhost:5173")

    # Event queue (Redis Streams). Empty = queue off: everything runs directly.
    REDIS_URL: str = os.getenv("REDIS_URL", "")

    # Re-plan: the scheduler works in 15-minute slots and stops searching after 5 seconds.
    SLOT_MINUTES: int = 15
    # Customer pickup texts: wait until the plan has been still this long (bay and technician
    # reshuffles settle), then send one merged update, and only if the pickup moved this much
    PICKUP_TEXT_SETTLE_SECONDS: int = int(os.getenv("PICKUP_TEXT_SETTLE_SECONDS", "90"))
    PICKUP_TEXT_MIN_CHANGE_MINUTES: int = int(os.getenv("PICKUP_TEXT_MIN_CHANGE_MINUTES", "15"))
    # A booked job's own parts are checked this long before the job's start (enough for a sister-store van)
    BOOKED_CHECK_LEAD_MINUTES: int = int(os.getenv("BOOKED_CHECK_LEAD_MINUTES", "60"))

    # Phone notifications (Web Push). Empty keys: a key pair is made once and kept in the database.
    VAPID_PUBLIC_KEY: str = os.getenv("VAPID_PUBLIC_KEY", "")
    VAPID_PRIVATE_KEY: str = os.getenv("VAPID_PRIVATE_KEY", "")
    VAPID_SUBJECT: str = os.getenv("VAPID_SUBJECT", "mailto:service@example.com")
    SOLVER_TIME_LIMIT_SECONDS: float = float(os.getenv("SOLVER_TIME_LIMIT_SECONDS", "5"))
    # Extra labour when a technician finds another repair during a job (minutes, by part).
    # Sarah's water pump (105 min) runs after her brake job (120 min) once the pump arrives.
    ADDED_LABOR_MINUTES: dict = {
        "water pump": 105,
        "alternator": 90,
        "strut assembly": 90,
        "brake rotors": 30,
        "brake pads": 30,
        "battery": 30,
        "oil filter": 15,
        "engine oil": 15,
    }
    DEFAULT_ADDED_LABOR_MINUTES: int = 60
    PICKUP_BUFFER_MINUTES: int = 15  # pickup time = end of the car's last job + 15 minutes
    OVERTIME_MINUTES: int = 120  # how long past the end of a shift the manager can approve


settings = Settings()
