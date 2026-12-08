"""
Live updates: a "something changed" signal pushed to open screens (Server-Sent Events, GET /stream).

Every database commit that changed a row bumps a version number, and every open stream gets the new
number a moment later (a burst of commits is sent as one signal). The screens then fetch fresh data
at once instead of waiting for their next poll. Only the signal travels: no data, no ids, nothing
private, so the stream needs no sign-in.

This adds to polling, it doesn't replace it: the screens keep polling as before, so a dropped stream,
a proxy that buffers it or a server restart only means waiting for the next poll, as before.

The signal comes from commits made in this process. With REDIS_URL set, re-plans made by a separate
queue worker reach the screens through their polling instead.
"""
import asyncio
import threading
import time
from typing import AsyncIterator, Awaitable, Callable, List, Optional, Set, Tuple

from sqlalchemy import event
from sqlalchemy.orm import Session

HEARTBEAT_SECONDS = 15.0  # a comment line, so proxies and the browser keep the connection open
SETTLE_SECONDS = 0.3  # commits that land within this window go out as one signal
LIFETIME_SECONDS = 30.0  # a stream ends by itself after this; the browser reconnects in 1 second
RETRY_MS = 1000

_lock = threading.Lock()
_version = 0
_subscribers: Set[Tuple[asyncio.AbstractEventLoop, asyncio.Event]] = set()


def version() -> int:
    return _version


def subscribers() -> int:
    with _lock:
        return len(_subscribers)


def changed() -> None:
    """Something was saved: wake every open stream (safe to call from any thread)."""
    global _version
    with _lock:
        _version += 1
        subs: List[Tuple[asyncio.AbstractEventLoop, asyncio.Event]] = list(_subscribers)
    for loop, ev in subs:
        try:
            loop.call_soon_threadsafe(ev.set)
        except RuntimeError:  # that stream's loop has closed
            pass


async def stream(
    is_disconnected: Callable[[], Awaitable[bool]],
    heartbeat: Optional[float] = None,
    settle: Optional[float] = None,
    lifetime: Optional[float] = None,
) -> AsyncIterator[str]:
    """The event stream for one open screen: the current version now, then one line per change."""
    heartbeat = HEARTBEAT_SECONDS if heartbeat is None else heartbeat
    settle = SETTLE_SECONDS if settle is None else settle
    lifetime = LIFETIME_SECONDS if lifetime is None else lifetime
    loop = asyncio.get_running_loop()
    ev = asyncio.Event()
    sub = (loop, ev)
    with _lock:
        _subscribers.add(sub)
    ends = time.monotonic() + lifetime
    try:
        yield f"retry: {RETRY_MS}\ndata: {_version}\n\n"
        while True:
            left = ends - time.monotonic()
            if left <= 0:
                return  # a fresh connection now and then: a server restart never waits on old streams
            try:
                await asyncio.wait_for(ev.wait(), timeout=min(heartbeat, left))
            except asyncio.TimeoutError:
                if await is_disconnected():
                    return
                yield ": keep-alive\n\n"
                continue
            await asyncio.sleep(settle)
            ev.clear()
            yield f"data: {_version}\n\n"
    finally:
        with _lock:
            _subscribers.discard(sub)


# ------------------------------------------------------------------ the signal: committed changes

_FLAG = "mp_live_changed"


@event.listens_for(Session, "after_flush")
def _flushed(session, flush_context) -> None:
    if session.new or session.dirty or session.deleted:
        session.info[_FLAG] = True


@event.listens_for(Session, "do_orm_execute")
def _bulk(orm_execute_state) -> None:
    if orm_execute_state.is_update or orm_execute_state.is_delete or orm_execute_state.is_insert:
        orm_execute_state.session.info[_FLAG] = True


@event.listens_for(Session, "after_commit")
def _committed(session) -> None:
    if session.info.pop(_FLAG, False):
        changed()


@event.listens_for(Session, "after_rollback")
def _rolled_back(session) -> None:
    session.info.pop(_FLAG, None)
