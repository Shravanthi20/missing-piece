"""
Shared-demo safety: one hosted backend, one database, one shop clock, several visitors at once.

- The presenter lock: while the guided walkthrough runs ("Watch the automation"), only the browser
  tab that started it may reset the demo, move or hold the shop clock, toggle the AI or send the
  Director's events. Everyone else gets 423 and a banner ("a presentation is running"). The lock is
  taken and renewed by the walkthrough's clock heartbeat (POST /demo/clock/pause, every 20 s) and
  given back by POST /demo/clock/resume. If the heartbeat stops (the tab closed), the lock lapses
  after clock.PAUSE_STALE_SECONDS, the same time after which the held clock runs again.
- DEMO_ADMIN_TOKEN (optional): when set, those same endpoints need the header X-Demo-Token.
- DEMO_AUTO_RESET_MINUTES (optional): when something changed and then nothing happened for that
  long (and no walkthrough runs), the demo is reset by itself.

A tab is told apart by its X-Demo-Client header (a random id the frontend makes per tab). A request
without one never holds the lock (tests and scripts behave as before when no lock is held).

The state lives in this process: the app runs as one server process (see workflow/locks.py).
"""
import hmac
import threading
import time
from typing import Optional, Tuple

from config import settings

# The demo controls: every one changes what all visitors see at once.
GUARDED = {
    "/demo/reset",
    "/demo/clock/pause",
    "/demo/clock/resume",
    "/demo/advance",
    "/demo/booked-check",
    "/events",  # the Director's shop events (a part runs late, a walk-in, ...)
    "/system/llm",  # AI on/off
}
# POSTs that only read or prepare something: they don't count as "something happened" for auto-reset
_NOT_ACTIVITY = {"/translate", "/messages/preview", "/push/subscribe", "/demo/clock/pause", "/demo/clock/resume", "/demo/reset"}

LOCKED_MESSAGE = "A presentation is running: you can watch, changes are paused until it ends."
TOKEN_MESSAGE = "Demo controls need the presenter link (open the app once with ?presenter=<token>)."

_lock = threading.Lock()
_holder: Optional[str] = None
_beat: float = 0.0
_last_activity: float = time.time()
_dirty: bool = False


def _stale_seconds() -> float:
    import clock

    return float(clock.PAUSE_STALE_SECONDS)


def holder() -> Optional[str]:
    """The tab running the walkthrough, while its heartbeat is fresh."""
    global _holder
    with _lock:
        if _holder is not None and time.time() - _beat > _stale_seconds():
            _holder = None  # the heartbeat stopped: the lock lapses
        return _holder


def locked_for(client: Optional[str]) -> bool:
    """A presentation is running and this tab isn't the one running it."""
    h = holder()
    return h is not None and h != (client or None)


def take(client: Optional[str]) -> bool:
    """Take or renew the presenter lock (the walkthrough's heartbeat). False if another tab holds it."""
    global _holder, _beat
    if not client:
        return holder() is None
    with _lock:
        if _holder is not None and _holder != client and time.time() - _beat <= _stale_seconds():
            return False
        _holder, _beat = client, time.time()
        return True


def release(client: Optional[str]) -> None:
    global _holder
    with _lock:
        if _holder is not None and (_holder == client or time.time() - _beat > _stale_seconds()):
            _holder = None


def clear() -> None:
    """Forget the lock and the activity record (tests)."""
    global _holder, _beat, _dirty, _last_activity
    with _lock:
        _holder, _beat, _dirty, _last_activity = None, 0.0, False, time.time()


def check(method: str, path: str, client: Optional[str], token: Optional[str]) -> Optional[Tuple[int, str]]:
    """(status, message) when this request must be refused, else None."""
    if method.upper() != "POST" or path.rstrip("/") not in GUARDED:
        return None
    want = settings.DEMO_ADMIN_TOKEN
    if want and not hmac.compare_digest((token or "").encode(), want.encode()):
        return 401, TOKEN_MESSAGE
    if locked_for(client):
        return 423, LOCKED_MESSAGE
    return None


# ------------------------------------------------------------------ auto-reset after idle

def saw(method: str, path: str) -> None:
    """A request arrived: a change (not a read) marks the demo as used."""
    global _last_activity, _dirty
    if method.upper() in ("GET", "HEAD", "OPTIONS"):
        return
    with _lock:
        _last_activity = time.time()
        if path.rstrip("/") not in _NOT_ACTIVITY:
            _dirty = True


def was_reset() -> None:
    """The demo was just reset: a fresh day is not "used"."""
    global _dirty, _last_activity
    with _lock:
        _dirty, _last_activity = False, time.time()


def mark_used() -> None:
    global _dirty
    with _lock:
        _dirty = True


def auto_reset_due(now: Optional[float] = None) -> bool:
    minutes = settings.DEMO_AUTO_RESET_MINUTES
    if minutes <= 0 or not settings.DEMO_MODE or holder() is not None:
        return False
    with _lock:
        return _dirty and (now or time.time()) - _last_activity >= minutes * 60


def auto_reset() -> bool:
    """The scheduler's check (every minute): reset the demo when it has been idle long enough."""
    if not auto_reset_due():
        return False
    from spot.router import _reset
    from workflow.locks import demo_gate

    if not demo_gate.acquire(timeout=30):
        return False
    try:
        if not auto_reset_due():  # someone acted (or a walkthrough started) meanwhile
            return False
        _reset()
        return True
    finally:
        demo_gate.release()
