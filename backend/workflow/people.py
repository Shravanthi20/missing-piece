"""
Demo sign-ins. Each person is a row in `users` with a fixed id, so a link such as
#/manager/201 keeps working after the demo data is reset:

  101-199  technicians (100 + technician id)
  201-299  store managers (200 + store id). The manager of a store approves fixes for the
           store's own cars, and is asked when another store wants their last unit of a part.
  ro id    customers (one per repair order, e.g. 4521 = Sarah)

Staff send their id in the X-User-Id header (a demo directory: in ARC the person would come from
the dealership's own sign-in). Customers are never signed in by repair order number: only by the
random token in their private link (workflow/links.py), sent as X-Customer-Token.
"""
from typing import Optional

from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from database import get_db
from models import RepairOrder, Store, Technician, User

MANAGERS = {1: "Neha Kapoor", 2: "Arjun Mehta", 3: "Kavya Rao"}


def store_label(store: Optional[Store]) -> str:
    return (store.name if store else "").split(" - ")[0] or "the store"


def ensure_users(db: Session) -> None:
    """Create the demo directory from the seeded stores, technicians and repair orders (idempotent)."""
    have = {u.id for u in db.query(User.id).all()}
    for t in db.query(Technician).all():
        if 100 + t.id not in have:
            db.add(User(id=100 + t.id, name=t.name, role="technician", title="Technician", store_id=t.store_id, tech_id=t.id))
    for s in db.query(Store).all():
        if 200 + s.id not in have:
            db.add(User(id=200 + s.id, name=MANAGERS.get(s.id, f"Manager {s.id}"), role="manager",
                        title=f"Service manager · {store_label(s)}", store_id=s.id))
    for ro in db.query(RepairOrder).filter(RepairOrder.status != "completed").all():
        if ro.id not in have:
            db.add(User(id=ro.id, name=ro.customer_name, role="customer", title=f"RO #{ro.id}", store_id=ro.store_id, ro_id=ro.id))
    db.commit()


def manager_of(store_id: int, db: Session) -> Optional[User]:
    return db.query(User).filter(User.role == "manager", User.store_id == store_id).first()


def current_user(x_user_id: Optional[int] = Header(default=None), x_customer_token: Optional[str] = Header(default=None),
                 db: Session = Depends(get_db)) -> User:
    if x_customer_token:
        # A customer, from the private link in their text
        from workflow.links import ro_for

        ro_id = ro_for(x_customer_token, db)
        user = db.query(User).filter(User.role == "customer", User.ro_id == ro_id).first() if ro_id else None
        if user is None:
            raise HTTPException(status_code=401, detail="This link doesn't work any more. Please use the link in your latest text.")
        return user
    if x_user_id is None:
        raise HTTPException(status_code=401, detail="Sign in first")
    user = db.query(User).filter(User.id == x_user_id).first()
    if user is None:
        raise HTTPException(status_code=401, detail="Unknown user; sign in again")
    if user.role == "customer":
        # Never by repair order number: anyone could change 4521 to 4522
        raise HTTPException(status_code=401, detail="Open your car from the link in your text")
    return user


def require(user: User, role: str) -> User:
    if user.role != role:
        raise HTTPException(status_code=403, detail=f"Only a {role} can do this")
    return user


def can_see_ro(user: User, ro: RepairOrder) -> None:
    """Customers see their own repair order; managers and technicians see their store's."""
    ok = (user.role == "customer" and user.ro_id == ro.id) or (user.role in ("manager", "technician") and user.store_id == ro.store_id)
    if not ok:
        raise HTTPException(status_code=403, detail="That repair order belongs to someone else")
