"""
The private link a customer opens from a text: #/c/<token>, where the token is random (10
characters, about 50 bits), never the repair order number, so nobody can reach another car by
changing a digit. Customers are signed in by this token only (X-Customer-Token).
"""
import json
import secrets
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from config import settings
from models import AppState

ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # no 0/o, 1/l/i: easy to read aloud


def _get(key: str, db: Session) -> Optional[str]:
    row = db.query(AppState).filter(AppState.key == key).first()
    return json.loads(row.value) if row else None


def token_for(ro_id: int, db: Session) -> str:
    """This car's link token, made once."""
    token = _get(f"link_of:{ro_id}", db)
    if token:
        return token
    while True:
        token = "".join(secrets.choice(ALPHABET) for _ in range(10))
        if _get(f"link:{token}", db) is None:
            break
    try:
        with db.begin_nested():  # two screens can make this car's first link in the same moment: one wins
            db.add(AppState(key=f"link_of:{ro_id}", value=json.dumps(token)))
            db.add(AppState(key=f"link:{token}", value=json.dumps(ro_id)))
    except IntegrityError:
        return _get(f"link_of:{ro_id}", db)
    return token


def ro_for(token: str, db: Session) -> Optional[int]:
    return _get(f"link:{token}", db) if token else None


_public_origin: Optional[str] = None  # the address the app was last opened at, if not this computer


def _local(url: str) -> bool:
    host = url.split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0].lower()
    # A name without a dot ("localhost", a machine name, the test client's "testserver") isn't public
    return host in ("127.0.0.1", "0.0.0.0", "::1", "[::1]") or "." not in host or host.startswith(("192.168.", "10."))


def saw_request(origin: Optional[str], host: Optional[str], proto: Optional[str]) -> None:
    """Remember the public address (a tunnel) the app is being used through, from a request's headers."""
    global _public_origin
    url = origin or (f"{(proto or 'https').split(',')[0].strip()}://{host}" if host else None)
    if url and url != "null" and not _local(url):
        _public_origin = url.rstrip("/")


def app_url() -> str:
    """APP_URL if it is set to a public address; else the public address the app was opened at;
    else APP_URL (localhost), so a text never carries a link only this computer can open."""
    if not _local(settings.APP_URL) or not _public_origin:
        return settings.APP_URL.rstrip("/")
    return _public_origin


def customer_link(ro_id: int, db: Session) -> str:
    """The address in texts. Set APP_URL to the public address (e.g. the tunnel) for the demo."""
    return f"{app_url()}/#/c/{token_for(ro_id, db)}"
