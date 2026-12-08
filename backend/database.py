from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import declarative_base, sessionmaker

from config import settings

connect_args = {}
engine_args = {}
if settings.DATABASE_URL.startswith("sqlite"):
    # Requests, the background jobs and the AI threads share one file: wait for a write lock, don't fail
    connect_args = {"check_same_thread": False, "timeout": 15}
else:
    # Hosted Postgres (free tiers) closes idle connections: check a pooled connection before use
    # and renew it every few minutes.
    engine_args = {"pool_pre_ping": True, "pool_recycle": 300}

engine = create_engine(settings.DATABASE_URL, connect_args=connect_args, **engine_args)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

_ADDITIVE_COLUMNS = {
    "stalls": {
        "confidence": "DOUBLE PRECISION" if not settings.DATABASE_URL.startswith("sqlite") else "REAL",
        "note_category": "TEXT",
        "notes": "JSON",
    },
    "messages": {"lang": "TEXT", "translations": "JSON", "facts": "JSON"},
    "repair_orders": {"starts_at": "TIMESTAMP"},
    "suppliers": {"rush_eta_hours": "REAL" if settings.DATABASE_URL.startswith("sqlite") else "DOUBLE PRECISION",
                  "rush_fee": "REAL" if settings.DATABASE_URL.startswith("sqlite") else "DOUBLE PRECISION",
                  "return_days": "INTEGER"},
    "technicians": {
        "available": "BOOLEAN NOT NULL DEFAULT TRUE",
        "away_reason": "TEXT",
        "away_since": "TIMESTAMP",
    },
}


def ensure_columns() -> None:
    """Add any missing columns listed in _ADDITIVE_COLUMNS (safe to run repeatedly)."""
    insp = inspect(engine)
    existing_tables = set(insp.get_table_names())
    with engine.begin() as conn:
        for table, columns in _ADDITIVE_COLUMNS.items():
            if table not in existing_tables:
                continue
            present = {c["name"] for c in insp.get_columns(table)}
            for name, col_type in columns.items():
                if name not in present:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {col_type}"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
