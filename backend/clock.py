"""
The demo clock: the shop's "now".

A demo reset starts the shop day at 10:15 AM (or DEMO_CLOCK), whatever the real time, and the
clock ticks on from there. The seeded day (bookings, shifts) is laid out around that time, so
shifts stay 8 AM-5 PM and a pickup is never shown at 11 PM: a car that can't be done by closing
is "not today". An afternoon or evening rehearsal shows the same normal working day, and every
screen agrees on the time.

The offset (shop time minus real time) is saved in the app_state table so it survives a restart.

While the guided walkthrough runs, the clock is paused: shop time moves only when a step moves
it, so every run shows the same times however long the presenter talks. The walkthrough sends a
heartbeat; without one for PAUSE_STALE_SECONDS (a closed tab), the clock runs again by itself.
A reset also lets it run.

Rows are stamped in real UTC. Every change of the clock (a reset, a skip ahead, a pause, a
resume) is kept in a short log, so a stamp maps to the shop time it was made at, not to "now
minus the real time since".
"""
import json
import threading
import time as _time
from datetime import date, datetime, time, timedelta, timezone
from typing import List, Optional

from config import settings

OFF_HOURS_START = time(10, 15)
_KEY = "clock_offset_seconds"
_STATE_KEY = "clock_state"  # {"paused_at": shop ISO or null, "beat": unix seconds, "log": [[utc ISO, shop ISO, running]]}
PAUSE_STALE_SECONDS = 120
_LOG_MAX = 300

_offset: Optional[float] = None  # cached; None = not loaded yet
_paused_at: Optional[datetime] = None  # the shop time the clock is held at, when paused
_beat: float = 0.0
_log: List[list] = []
_loaded_at: float = 0.0
_TTL_SECONDS = 5.0  # other processes (the queue worker) pick up a demo reset within seconds
_lock = threading.RLock()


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
    Choose the shop's "now" for a fresh demo day and set the clock to it (running, with a fresh log).
    DEMO_CLOCK wins; otherwise 10:15 AM.
    """
    global _paused_at, _log
    real = (real_now or _real_now()).replace(second=0, microsecond=0)
    if settings.DEMO_CLOCK:
        h, m = (int(x) for x in settings.DEMO_CLOCK.split(":"))
        shop = datetime.combine(real.date(), time(h, m))
    else:
        shop = datetime.combine(real.date(), OFF_HOURS_START)
    with _lock:
        _paused_at, _log = None, []
        set_offset((shop - real).total_seconds(), db=db, fresh=True)
    return shop


def _note(shop: datetime, running: bool) -> None:
    _log.append([datetime.utcnow().isoformat(), shop.isoformat(), running])
    del _log[:-_LOG_MAX]


def _save(db=None) -> None:
    from models import AppState

    state = json.dumps({"paused_at": _paused_at.isoformat() if _paused_at else None, "beat": _beat, "log": _log})

    def write(session):
        for key, value in ((_KEY, str(_offset)), (_STATE_KEY, state)):
            row = session.query(AppState).filter(AppState.key == key).first()
            if row is None:
                session.add(AppState(key=key, value=value))
            else:
                row.value = value

    if db is not None:
        write(db)
        return
    from database import SessionLocal

    with SessionLocal() as session:
        write(session)
        session.commit()


def set_offset(seconds: float, db=None, fresh: bool = False) -> None:
    """Set the shop clock to real time + `seconds` (while paused, it stays held at that time).
    With `db`, it is written in the caller's transaction (no second connection). `fresh`: a new
    day, so nothing is read back (a reset is rebuilding the tables in that same transaction)."""
    global _offset, _paused_at, _loaded_at
    with _lock:
        if not fresh:
            _load()
        shop = _real_now() + timedelta(seconds=seconds)
        if _paused_at is not None:
            _paused_at = shop.replace(second=0, microsecond=0)
            _note(_paused_at, False)
        else:
            _offset = seconds
            _note(shop, True)
        _loaded_at = _time.monotonic()
        _save(db)


def pause(db=None) -> datetime:
    """Hold the shop clock where it is (or keep holding it): also the walkthrough's heartbeat."""
    global _paused_at, _beat
    with _lock:
        reset_cache()
        _load()
        if _paused_at is None:
            _paused_at = now()
            _note(_paused_at, False)
        _beat = _time.time()
        _save(db)
        return _paused_at


def resume(db=None) -> None:
    """Let the shop clock run again from the time it was held at."""
    global _paused_at, _offset
    with _lock:
        reset_cache()
        _load()
        if _paused_at is None:
            return
        _offset = (_paused_at - _real_now()).total_seconds()
        _note(_paused_at, True)
        _paused_at = None
        _save(db)


def paused() -> bool:
    _load()
    return _paused_at is not None


def _load() -> None:
    global _offset, _paused_at, _beat, _log, _loaded_at
    with _lock:
        if _offset is None or _time.monotonic() - _loaded_at > _TTL_SECONDS:
            try:
                from database import SessionLocal
                from models import AppState

                with SessionLocal() as db:
                    rows = {r.key: r.value for r in db.query(AppState).filter(AppState.key.in_([_KEY, _STATE_KEY]))}
            except Exception:  # noqa: BLE001 - before the tables exist, shop time is real time
                if _offset is None:
                    _offset = 0.0
                return
            _loaded_at = _time.monotonic()
            _offset = float(rows[_KEY]) if _KEY in rows else 0.0
            state = json.loads(rows[_STATE_KEY]) if rows.get(_STATE_KEY) else {}
            _paused_at = datetime.fromisoformat(state["paused_at"]) if state.get("paused_at") else None
            _beat = float(state.get("beat") or 0.0)
            _log = state.get("log") or []
        if _paused_at is not None and _time.time() - _beat > PAUSE_STALE_SECONDS:
            # The walkthrough stopped sending its heartbeat (the tab closed): the clock runs again
            try:
                _offset = (_paused_at - _real_now()).total_seconds()
                _note(_paused_at, True)
                _paused_at = None
                _save()
            except Exception:  # noqa: BLE001 - tried again on the next read
                pass


def offset_seconds() -> float:
    """Shop time minus real time, now (while paused, it shrinks as real time goes on)."""
    _load()
    if _paused_at is not None:
        return (_paused_at - _real_now()).total_seconds()
    return _offset or 0.0


def reset_cache() -> None:
    global _offset
    _offset = None


def now() -> datetime:
    """The shop's current time (to the minute)."""
    _load()
    if _paused_at is not None:
        return _paused_at
    return (_real_now() + timedelta(seconds=_offset or 0.0)).replace(second=0, microsecond=0)


def today() -> date:
    return now().date()


def _utc_to_shop() -> timedelta:
    """Shop time minus real UTC time: the store's zone plus any demo shift, to the second."""
    gap = _real_now() + timedelta(seconds=offset_seconds()) - datetime.utcnow()
    return timedelta(seconds=round(gap.total_seconds()))


def from_utc(stamp: datetime) -> datetime:
    """A stored UTC timestamp (created_at and the like) on the shop clock: the shop time it was made at."""
    _load()
    log = _log
    if not log:
        return stamp + _utc_to_shop()
    at = stamp.isoformat()
    entry = None
    for e in log:  # oldest first
        if e[0] <= at:
            entry = e
        else:
            break
    if entry is None:  # before the day's first entry (seeded history): the clock ran up to it
        first = log[0]
        return datetime.fromisoformat(first[1]) - (datetime.fromisoformat(first[0]) - stamp)
    utc, shop, running = datetime.fromisoformat(entry[0]), datetime.fromisoformat(entry[1]), entry[2]
    return shop + (stamp - utc) if running else shop


def to_utc(shop: datetime) -> datetime:
    """A shop-clock time as UTC, to compare with stored UTC timestamps."""
    return shop - _utc_to_shop()


def day_start_utc() -> datetime:
    """When the shop's today began, in UTC."""
    return to_utc(datetime.combine(today(), time.min))


def is_shifted() -> bool:
    return abs(offset_seconds()) >= 60
