"""
One repair order at a time: a technician's report, the booked-parts check and the agent's pipeline
can all start work on the same car within the same second (each in its own thread). Each takes
this car's lock first, so their runs never overlap or interleave in the log. The lock is
re-entrant, so code that already holds it can call code that takes it again.

Locks live in this process: the app runs as one server process (the queue workers only re-plan).
"""
import threading
from contextlib import contextmanager
from typing import Dict, Iterator

_guard = threading.Lock()
_locks: Dict[int, threading.RLock] = {}


@contextmanager
def ro_lock(ro_id: int) -> Iterator[None]:
    with _guard:
        lock = _locks.setdefault(int(ro_id), threading.RLock())
    with lock:
        yield


# A demo reset drops and rebuilds every table: the background jobs pause for it, and two resets take turns
demo_gate = threading.Lock()


# Requests from open screens during a reset: they wait for it (main.py), and the reset waits for the ones
# already running to finish before it drops the tables. Neither side sees a half-built database.
resetting = threading.Event()
_busy = 0
_busy_guard = threading.Lock()


def request_started() -> None:
    global _busy
    with _busy_guard:
        _busy += 1


def request_ended() -> None:
    global _busy
    with _busy_guard:
        _busy -= 1


def wait_for_requests(timeout: float = 10.0) -> None:
    """Let requests already reading the data finish (a stuck one can't hold a reset back for long)."""
    import time

    end = time.monotonic() + timeout
    while _busy > 0 and time.monotonic() < end:
        time.sleep(0.02)


def unless_resetting(job):
    """A background job that skips its turn while a demo reset is rebuilding the data."""
    def run() -> None:
        if not demo_gate.acquire(blocking=False):
            return
        try:
            job()
        finally:
            demo_gate.release()

    run.__name__ = getattr(job, "__name__", "job")
    return run
