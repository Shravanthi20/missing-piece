"""
The private link a customer opens from a text: #/c/<token>, where the token is random (10
characters, about 50 bits), never the repair order number, so nobody can reach another car by
changing a digit. Customers are signed in by this token only (X-Customer-Token).
"""
import json
import secrets
from typing import Optional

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
    db.add(AppState(key=f"link_of:{ro_id}", value=json.dumps(token)))
    db.add(AppState(key=f"link:{token}", value=json.dumps(ro_id)))
    db.flush()
    return token


def ro_for(token: str, db: Session) -> Optional[int]:
    return _get(f"link:{token}", db) if token else None


def customer_link(ro_id: int, db: Session) -> str:
    """The address in texts. Set APP_URL to the public address (e.g. the tunnel) for the demo."""
    return f"{settings.APP_URL.rstrip('/')}/#/c/{token_for(ro_id, db)}"
