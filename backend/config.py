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

    # Cost constants
    IDLE_BAY_COST_PER_HOUR: float = float(os.getenv("IDLE_BAY_COST_PER_HOUR", "125.0"))
    LOANER_CAR_COST: float = float(os.getenv("LOANER_CAR_COST", "50.0"))


settings = Settings()
