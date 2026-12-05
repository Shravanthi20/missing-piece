"""
The event queue (Redis Streams): stock and repair-order changes become events, one stream
per store, so each store is handled separately and in parallel.

  producer:  XADD events:{db}:store:{id}  {kind, ro_id, ...}       (publish)
  worker:    XREADGROUP missing-piece <consumer> events:{db}:store:{id}   (process_batch / run_worker)

{db} is the database's name, so two backends sharing one Redis (a test copy and the real one)
never read each other's events.

A burst of events for one store is collapsed into a single re-plan, then acknowledged (XACK).
Without Redis (REDIS_URL unset or unreachable) publish() is a no-op and the app keeps working:
everything that must happen at once (Spot, Source, the approval re-plan) already runs directly.
"""
import json
import time
from datetime import timezone
from typing import Any, Callable, Dict, List, Optional

from config import settings

GROUP = "missing-piece"
_client = None
_checked = False
_published = 0


def _db_name() -> str:
    tail = settings.DATABASE_URL.rsplit("/", 1)[-1].split("?", 1)[0]
    return tail.rsplit(".", 1)[0] or "default"


def stream(store_id: int) -> str:
    return f"events:{_db_name()}:store:{store_id}"


def get_redis():
    """The Redis client, or None when no Redis is reachable (checked once)."""
    global _client, _checked
    if _checked:
        return _client
    _checked = True
    if not settings.REDIS_URL:
        return None
    try:
        import redis

        client = redis.Redis.from_url(settings.REDIS_URL, socket_connect_timeout=0.5, socket_timeout=2)
        client.ping()
        _client = client
    except Exception:  # noqa: BLE001 - no Redis: the queue is simply off
        _client = None
    return _client


def use_client(client) -> None:
    """Point the queue at a given client (tests use fakeredis)."""
    global _client, _checked
    _client, _checked = client, True


def publish(store_id: int, kind: str, **data: Any) -> bool:
    """Add an event to the store's stream. Returns False when the queue is off."""
    global _published
    r = get_redis()
    if r is None:
        return False
    try:
        r.xadd(stream(store_id), {"kind": kind, "data": json.dumps(data, default=str)}, maxlen=10_000, approximate=True)
        _published += 1
        return True
    except Exception:  # noqa: BLE001 - a queue hiccup must never break a request
        return False


def ensure_group(r, store_id: int) -> None:
    try:
        r.xgroup_create(stream(store_id), GROUP, id="0", mkstream=True)
    except Exception as exc:  # noqa: BLE001
        if "BUSYGROUP" not in str(exc):
            raise


def process_batch(
    r, store_id: int, handle: Callable[[int, List[Dict[str, Any]]], None], consumer: str = "worker-1", block_ms: int = 1000
) -> int:
    """Read pending events for one store, hand them to `handle` as one batch, then acknowledge them."""
    ensure_group(r, store_id)
    resp = r.xreadgroup(GROUP, consumer, {stream(store_id): ">"}, count=100, block=block_ms)
    if not resp:
        return 0
    entries = resp[0][1]
    events = []
    for _id, fields in entries:
        f = {(k.decode() if isinstance(k, bytes) else k): (v.decode() if isinstance(v, bytes) else v) for k, v in fields.items()}
        events.append({"id": _id, "kind": f.get("kind"), **json.loads(f.get("data") or "{}")})
    handle(store_id, events)
    r.xack(stream(store_id), GROUP, *[e["id"] for e in events])
    return len(events)


def replan_handler(store_id: int, events: List[Dict[str, Any]]) -> None:
    """The worker's job: bring the store's live plan up to date after the changes, once per batch."""
    from database import SessionLocal
    from replan.service import latest_schedule, replan
    from trust.audit import AGENT, audit

    from models import RepairOrder
    from replan.service import possessive

    with SessionLocal() as db:
        latest = latest_schedule(store_id, db)
        if latest is None:
            return  # nothing re-planned yet today: the day is still as booked
        # A stream id starts with the time it was added (ms). Events from before the live plan was
        # made are already reflected in it (e.g. the note that led to an approval): skip them.
        made_ms = latest.created_at.replace(tzinfo=timezone.utc).timestamp() * 1000
        fresh = [e for e in events if int(str(e["id"].decode() if isinstance(e["id"], bytes) else e["id"]).split("-")[0]) > made_ms]
        if not fresh:
            return
        words = {"note_added": "note", "ro_changed": "job change", "stock_changed": "stock change"}
        whose = []
        for e in fresh:
            ro = db.query(RepairOrder).filter(RepairOrder.id == e.get("ro_id")).first() if e.get("ro_id") else None
            whose.append(f"{possessive(ro.customer_name)} {words.get(e['kind'], 'change')}" if ro else words.get(e["kind"], "a change"))
        why = " and ".join(sorted(set(whose)))
        schedule = replan(store_id, f"after {why}", db, commit=False, focus_ro=fresh[-1].get("ro_id"))
        audit(
            db,
            AGENT,
            "bays_replanned",
            {"store_id": store_id, "ro_id": fresh[-1].get("ro_id"), "events": [e["kind"] for e in fresh]},
            f"Re-planned after {why}" + (f": {schedule['changes'][0]}" if schedule["changes"] else ""),
        )
        db.commit()


def clear_streams() -> int:
    """Delete every store's event stream (demo reset): the worker recreates them on its next read."""
    r = get_redis()
    if r is None:
        return 0
    try:
        keys = list(r.scan_iter(match=f"events:{_db_name()}:store:*"))
        return r.delete(*keys) if keys else 0
    except Exception:  # noqa: BLE001
        return 0


def status() -> Dict[str, Any]:
    r = get_redis()
    out: Dict[str, Any] = {"connected": r is not None, "url_set": bool(settings.REDIS_URL), "published": _published, "streams": []}
    if r is None:
        return out
    try:
        for key in r.scan_iter(match=f"events:{_db_name()}:store:*"):
            name = key.decode() if isinstance(key, bytes) else key
            pending = 0
            try:
                pending = r.xpending(name, GROUP)["pending"]
            except Exception:  # noqa: BLE001
                pass
            out["streams"].append({"stream": name, "length": r.xlen(name), "pending": pending})
    except Exception:  # noqa: BLE001
        pass
    return out


def run_worker(store_id: int, consumer: Optional[str] = None) -> None:  # pragma: no cover - long-running loop
    r = get_redis()
    if r is None:
        raise SystemExit("No Redis at REDIS_URL. Start it with: docker compose up -d redis")
    consumer = consumer or f"worker-store-{store_id}"
    print(f"Worker for store {store_id} reading {stream(store_id)} as {consumer}")
    while True:
        try:
            # Wait less than the client's 2 s socket timeout, so a quiet stream isn't an error
            n = process_batch(r, store_id, replan_handler, consumer=consumer, block_ms=1500)
            if n:
                print(f"store {store_id}: handled {n} event(s)")
        except Exception as exc:  # noqa: BLE001 - keep the worker alive
            if "NOGROUP" in str(exc):
                continue  # a demo reset deleted the stream; the next read recreates it
            print(f"store {store_id}: error {exc}")
            time.sleep(2)
