"""
The demo clock: the shop's "now".

A demo reset starts the shop day at 10:15 AM (or DEMO_CLOCK), whatever the real time, and the
clock ticks on from there. The seeded day (bookings, shifts) is laid out around that time, so
shifts stay 8 AM-5 PM and a pickup is never shown at 11 PM: a car that can't be done by closing
is "not today". An afternoon or evening rehearsal shows the same normal working day, and every
screen agrees on the time.

The offset (shop time minus real time) is saved in the app_state table so it survives a restart.
"""
from datetime import date, datetime, time, timedelta, timezone
from typing import Optional

from config import settings

OFF_HOURS_START = time(10, 15)
_KEY = "clock_offset_seconds"

_offset: Optional[float] = None  # cached; None = not loaded yet
_loaded_at: float = 0.0
_TTL_SECONDS = 5.0  # other processes (the queue worker) pick up a demo reset within seconds


def _zone():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(settings.STORE_TZ)
    except Exception:  # noqa: BLE001 - no tz database on the host: India has one fixed offset
        return timezone(timedelta(hours=5, minutes=30))


def _real_now() -> datetime:
    """The real time in the store's time zone (naive), not the server's."""
    return datetime.now(_zone()).replace(tzinfo=None)


def start_day(real_now: Optional[datetime] = None, db=None) -> datetime:
    """
    Choose the shop's "now" for a fresh demo day and set the clock to it.
    DEMO_CLOCK wins; otherwise 10:15 AM.
    """
    real = (real_now or _real_now()).replace(second=0, microsecond=0)
    if settings.DEMO_CLOCK:
        h, m = (int(x) for x in settings.DEMO_CLOCK.split(":"))
        shop = datetime.combine(real.date(), time(h, m))
    else:
        shop = datetime.combine(real.date(), OFF_HOURS_START)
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


def _utc_to_shop() -> timedelta:
    """Shop time minus real UTC time: the store's zone plus any demo shift, to the second."""
    gap = _real_now() + timedelta(seconds=offset_seconds()) - datetime.utcnow()
    return timedelta(seconds=round(gap.total_seconds()))


def from_utc(stamp: datetime) -> datetime:
    """A stored UTC timestamp (created_at and the like) on the shop clock, so its date is the shop's date."""
    return stamp + _utc_to_shop()


def to_utc(shop: datetime) -> datetime:
    """A shop-clock time as UTC, to compare with stored UTC timestamps."""
    return shop - _utc_to_shop()


def day_start_utc() -> datetime:
    """When the shop's today began, in UTC."""
    return to_utc(datetime.combine(today(), time.min))


def is_shifted() -> bool:
    return abs(offset_seconds()) >= 60
