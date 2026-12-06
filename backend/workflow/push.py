"""
Phone notifications (Web Push), so the installed technician and customer apps show updates in
the phone's notification bar even when the app is closed.

  * The server has one VAPID key pair: from VAPID_PUBLIC_KEY / VAPID_PRIVATE_KEY, or made once and
    kept in the database. The app asks for the public key, subscribes through its service worker
    and sends the subscription here (one row per phone, for the signed-in user).
  * Every text to a customer (Message) and every reply in their chat (ChatMessage from the
    manager, the assistant or the shop) is pushed to the customer's phones automatically: a hook
    on the database session picks them up when they are saved and sends them after the commit,
    so a rolled-back change never notifies anyone.
  * Technician and manager notices (a job handed over to you, your part arrived) call notify().
  * Pushes go out on a background thread, never holding up the request. A phone that unsubscribed
    (the push service answers 404 or 410) is forgotten.

Push needs HTTPS, or localhost; on an iPhone the app must be added to the home screen (iOS 16.4+).
"""
import base64
import json
import logging
import threading
from typing import Any, Dict, List, Optional

from sqlalchemy import event
from sqlalchemy.orm import Session

from config import settings
from models import AppState, ChatMessage, Message, PushSubscription, RepairOrder, User

log = logging.getLogger(__name__)

_KEY = "vapid_keys"
_vapid = None
_lock = threading.Lock()

# The customer's notification title, in their app language
_CAR_TITLE = {"en": "Update on your car", "hi": "आपकी कार का अपडेट", "kn": "ನಿಮ್ಮ ಕಾರಿನ ಅಪ್‌ಡೇಟ್", "ta": "உங்கள் காரின் அப்டேட்"}
_CHAT_TITLE = {"en": "New message from the service team", "hi": "सर्विस टीम का नया संदेश",
               "kn": "ಸರ್ವಿಸ್ ತಂಡದಿಂದ ಹೊಸ ಸಂದೇಶ", "ta": "சர்வீஸ் குழுவிடமிருந்து புதிய செய்தி"}


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def _keys(db: Session):
    """The Vapid signer and the public key (base64url), loaded or made once."""
    global _vapid
    from py_vapid import Vapid01
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    with _lock:
        if _vapid is None:
            if settings.VAPID_PRIVATE_KEY:
                v = Vapid01.from_string(settings.VAPID_PRIVATE_KEY)
            else:
                row = db.query(AppState).filter(AppState.key == _KEY).first()
                if row:
                    v = Vapid01.from_pem(json.loads(row.value)["private_pem"].encode())
                else:
                    v = Vapid01()
                    v.generate_keys()
                    db.add(AppState(key=_KEY, value=json.dumps({"private_pem": v.private_pem().decode()})))
                    db.commit()
            pub = _b64(v.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))
            _vapid = (v, settings.VAPID_PUBLIC_KEY or pub)
        return _vapid


def public_key(db: Session) -> Optional[str]:
    try:
        return _keys(db)[1]
    except Exception:  # pywebpush / py_vapid not installed
        log.exception("Web Push keys unavailable")
        return None


def subscribe(user: User, sub: Dict[str, Any], page: str, db: Session) -> None:
    endpoint = (sub or {}).get("endpoint")
    keys = (sub or {}).get("keys") or {}
    if not endpoint or not keys.get("p256dh") or not keys.get("auth"):
        from fastapi import HTTPException

        raise HTTPException(status_code=422, detail="That isn't a push subscription")
    row = db.query(PushSubscription).filter(PushSubscription.endpoint == endpoint).first()
    if row is None:
        row = PushSubscription(endpoint=endpoint)
        db.add(row)
    # The same phone signed in as someone else now belongs to them
    row.user_id, row.p256dh, row.auth, row.page = user.id, keys["p256dh"], keys["auth"], (page or "")[:300]
    db.commit()


def unsubscribe(endpoint: str, db: Session) -> None:
    db.query(PushSubscription).filter(PushSubscription.endpoint == endpoint).delete()
    db.commit()


def _payloads(user_ids: List[int], title: str, body: str, url: Optional[str], tag: Optional[str],
              db: Session) -> List[Dict[str, Any]]:
    subs = db.query(PushSubscription).filter(PushSubscription.user_id.in_(user_ids)).all() if user_ids else []
    return [{"sub": {"endpoint": s.endpoint, "keys": {"p256dh": s.p256dh, "auth": s.auth}},
             "data": {"title": title, "body": body[:240], "url": url or s.page or "/", "tag": tag}} for s in subs]


def _queue(db: Session, items: List[Dict[str, Any]]) -> None:
    if items:
        db.info.setdefault("push_out", []).extend(items)


def notify(user_id: Optional[int], title: str, body: str, url: Optional[str] = None, tag: Optional[str] = None,
           db: Session = None) -> None:
    """Notify one user's phones once the current transaction commits (right away if it already has)."""
    if not user_id or db is None:
        return
    items = _payloads([user_id], title, body, url, tag, db)
    if db.in_transaction():
        _queue(db, items)
    else:
        _send(items)


def _send(items: List[Dict[str, Any]]) -> None:
    if not items:
        return

    def run():
        try:
            from pywebpush import WebPushException, webpush
        except ImportError:
            log.warning("pywebpush is not installed: phone notifications are off")
            return
        from database import SessionLocal

        with SessionLocal() as db:
            v = _keys(db)[0]
        gone = []
        for it in items:
            try:
                webpush(it["sub"], json.dumps(it["data"]), vapid_private_key=v,
                        vapid_claims={"sub": settings.VAPID_SUBJECT}, ttl=3600, timeout=10)
            except WebPushException as e:
                code = getattr(e.response, "status_code", None)
                if code in (404, 410):
                    gone.append(it["sub"]["endpoint"])
                else:
                    log.warning("push failed (%s): %s", code, e)
            except Exception as e:  # network trouble: the app still shows it when opened
                log.warning("push failed: %s", e)
        if gone:
            with SessionLocal() as db:
                db.query(PushSubscription).filter(PushSubscription.endpoint.in_(gone)).delete(synchronize_session=False)
                db.commit()

    threading.Thread(target=run, name="web-push", daemon=True).start()


# ---------------------------------------------------------------- automatic: customer texts and chat replies

def _customer_items(db: Session, new: List[Any]) -> List[Dict[str, Any]]:
    from workflow.links import _get

    out: List[Dict[str, Any]] = []
    for obj in new:
        if isinstance(obj, ChatMessage) and obj.sender == "customer":
            continue  # their own message
        user = db.query(User).filter(User.role == "customer", User.ro_id == obj.ro_id).first()
        if user is None:
            continue
        token = _get(f"link_of:{obj.ro_id}", db)
        url = f"/#/c/{token}" if token else None
        if isinstance(obj, Message):
            lang = obj.lang or "en"
            text = ((obj.translations or {}).get(lang) or {}).get("app") or obj.text
            out += _payloads([user.id], _CAR_TITLE.get(lang, _CAR_TITLE["en"]), text, url, f"car-{obj.ro_id}", db)
        else:
            out += _payloads([user.id], _CHAT_TITLE["en"] if not obj.author else obj.author, obj.text,
                             url, f"chat-{obj.ro_id}", db)
    return out


@event.listens_for(Session, "after_flush")
def _collect(session: Session, ctx) -> None:
    new = [o for o in session.new if isinstance(o, (Message, ChatMessage))]
    if not new:
        return
    try:
        with session.no_autoflush:
            if session.query(PushSubscription.id).first() is None:
                return  # nobody has turned notifications on
            _queue(session, _customer_items(session, new))
    except Exception:
        log.exception("could not prepare phone notifications")


@event.listens_for(Session, "after_commit")
def _flush_out(session: Session) -> None:
    _send(session.info.pop("push_out", []))


@event.listens_for(Session, "after_rollback")
def _drop(session: Session) -> None:
    session.info.pop("push_out", None)
