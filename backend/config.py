import os
from pathlib import Path

from dotenv import load_dotenv

# Load backend/.env wherever the server is started from (env vars already set win).
load_dotenv(Path(__file__).resolve().parent / ".env")


class Settings:
    DATABASE_URL: str = os.getenv(
        "DATABASE_URL",
        "postgresql://postgres:postgres@localhost:5432/missing_piece",
    )
    LLM_ENABLED: bool = os.getenv("LLM_ENABLED", "true").lower() in ("true", "1", "yes")
    LLM_TIMEOUT_SECONDS: float = float(os.getenv("LLM_TIMEOUT_SECONDS", "3.0"))
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "")
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
    GEMINI_MODEL: str = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
    OPENAI_MODEL: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

    # Demo helpers (POST /demo/reset). Turn off outside local demos.
    DEMO_MODE: bool = os.getenv("DEMO_MODE", "true").lower() in ("true", "1", "yes")
    # The demo day is anchored on T: today's bookings sit at the same distance from T as
    # the story's times sit from 10:15 (Sarah's 1:00 PM promise = T + 2h45). Empty = the
    # moment the data is seeded or reset, rounded up to the next quarter hour. Set e.g.
    # DEMO_CLOCK=10:15 to pin the original story times (tests and rehearsals do this).
    DEMO_CLOCK: str = os.getenv("DEMO_CLOCK", "")

    # Cost constants
    IDLE_BAY_COST_PER_HOUR: float = float(os.getenv("IDLE_BAY_COST_PER_HOUR", "125.0"))
    LOANER_CAR_COST: float = float(os.getenv("LOANER_CAR_COST", "50.0"))

    # Source: sister-store transfers. Delivery time = distance / speed + packing time.
    TRANSFER_SPEED_KMH: float = float(os.getenv("TRANSFER_SPEED_KMH", "30.0"))
    TRANSFER_PACK_HOURS: float = float(os.getenv("TRANSFER_PACK_HOURS", "0.25"))
    # Transfer price = dealer cost (cheapest supplier price for the part) + handling fee;
    # the default is used when no supplier lists the part. Courier fee is the delivery cost.
    TRANSFER_HANDLING_FEE: float = float(os.getenv("TRANSFER_HANDLING_FEE", "20.0"))
    TRANSFER_DEFAULT_PART_PRICE: float = float(os.getenv("TRANSFER_DEFAULT_PART_PRICE", "150.0"))
    TRANSFER_COURIER_FEE: float = float(os.getenv("TRANSFER_COURIER_FEE", "30.0"))


settings = Settings()
