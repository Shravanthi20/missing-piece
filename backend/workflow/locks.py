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
