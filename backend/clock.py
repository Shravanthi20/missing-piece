"""
The demo clock: the shop's "now".

During working hours (8 AM-6 PM) it is simply the real time. A demo reset outside those
hours (or with DEMO_CLOCK set) starts the shop day at a fixed time instead, 10:15 AM by
default, and the clock ticks on from there. That way an evening rehearsal or a backup video
still shows a normal working day, and every screen agrees on the time.

The offset (shop time minus real time) is saved in the app_state table so it survives a restart.
"""
from datetime import date, datetime, time, timedelta
from typing import Optional

from config import settings

WORKDAY_START = time(8, 0)
WORKDAY_END = time(18, 0)
OFF_HOURS_START = time(10, 15)
_KEY = "clock_offset_seconds"

_offset: Optional[float] = None  # cached; None = not loaded yet
_loaded_at: float = 0.0
_TTL_SECONDS = 5.0  # other processes (the queue worker) pick up a demo reset within seconds


def _real_now() -> datetime:
    return datetime.now()


def start_day(real_now: Optional[datetime] = None, db=None) -> datetime:
    """
    Choose the shop's "now" for a fresh demo day and set the clock to it.
    DEMO_CLOCK wins; outside 8 AM-6 PM it is 10:15 AM; otherwise it is the real time.
    """
    real = (real_now or _real_now()).replace(second=0, microsecond=0)
    if settings.DEMO_CLOCK:
        h, m = (int(x) for x in settings.DEMO_CLOCK.split(":"))
        shop = datetime.combine(real.date(), time(h, m))
    elif not (WORKDAY_START <= real.time() < WORKDAY_END):
        shop = datetime.combine(real.date(), OFF_HOURS_START)
    else:
        shop = real
    set_offset((shop - real).total_seconds(), db=db)
    return shop


def set_offset(seconds: float, db=None) -> None:
    """Save the offset. With `db`, it is written in the caller's transaction (no second connection)."""
    global _offset
    _offset = seconds
    from models import AppState

    def write(session):
        row = session.query(AppState).filter(AppState.key == _KEY).first()
        if row is None:
            session.add(AppState(key=_KEY, value=str(seconds)))
        else:
            row.value = str(seconds)

    if db is not None:
        write(db)
        return
    from database import SessionLocal

    with SessionLocal() as session:
        write(session)
        session.commit()


def offset_seconds() -> float:
    global _offset, _loaded_at
    import time as _time

    if _offset is None or _time.monotonic() - _loaded_at > _TTL_SECONDS:
        _loaded_at = _time.monotonic()
        try:
            from database import SessionLocal
            from models import AppState

            with SessionLocal() as db:
                row = db.query(AppState).filter(AppState.key == _KEY).first()
                _offset = float(row.value) if row else 0.0
        except Exception:  # noqa: BLE001 - before the tables exist, shop time is real time
            return 0.0
    return _offset


def reset_cache() -> None:
    global _offset
    _offset = None


def now() -> datetime:
    """The shop's current time (to the minute)."""
    return (_real_now() + timedelta(seconds=offset_seconds())).replace(second=0, microsecond=0)


def today() -> date:
    return now().date()


def is_shifted() -> bool:
    return abs(offset_seconds()) >= 60
