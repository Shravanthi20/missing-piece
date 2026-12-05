"""
reserve(): claim a part for a repair order exactly once.

In one transaction:
  1. SELECT ... FROM stock WHERE store_id = ? AND part_no = ? FOR UPDATE   (row lock)
  2. If this order_key already has an active reservation, return it (retry / double tap); a
     released one is claimed again like a new one.
  3. If qty - reserved < 1, raise OutOfStock so the caller tries the next option.
  4. INSERT INTO reservations ... ON CONFLICT (order_key) DO NOTHING, then reserved + 1.

A second request for the last part waits on the row lock, then sees nothing left.
Supplier orders have no stock row to lock; the UNIQUE order_key alone stops repeats.
PostgreSQL honours FOR UPDATE; SQLite ignores it but serialises writers anyway.
"""
from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.orm import Session

from database import SessionLocal
from models import Reservation, Stock


# A reservation in one of these still holds its unit (or its supplier order)
ACTIVE = ("reserved", "ordered", "held", "received")


class OutOfStock(Exception):
    """The source store has no unreserved unit of this part left."""


def _insert_ignore_conflict(db: Session, values: dict) -> int:
    dialect = db.get_bind().dialect.name
    insert = postgresql.insert if dialect == "postgresql" else sqlite.insert
    stmt = insert(Reservation).values(**values).on_conflict_do_nothing(index_elements=["order_key"])
    return db.execute(stmt).rowcount


def reserve(
    part_no: str,
    store_id: Optional[int],
    ro_id: int,
    order_key: str,
    source: str = "",
    db: Optional[Session] = None,
    commit: bool = True,
) -> Reservation:
    """
    Reserve one `part_no` at `store_id` (a sister store) for `ro_id`, or place a supplier
    order when `store_id` is None. Idempotent on `order_key`.

    With commit=False the caller owns the transaction (used by the approval gate so the
    plan's status change and the reservation commit together).
    """
    own_session = db is None
    session = db or SessionLocal()
    try:
        stock = None
        if store_id is not None:
            stock = session.execute(
                select(Stock)
                .where(Stock.store_id == store_id, Stock.part_no == part_no)
                .with_for_update()
            ).scalar_one_or_none()

        existing = session.query(Reservation).filter(Reservation.order_key == order_key).first()
        if existing and existing.status in ACTIVE:
            if commit:
                session.commit()
                session.refresh(existing)
            return existing

        if store_id is not None and (stock is None or stock.qty - stock.reserved < 1):
            if commit:
                session.rollback()
            raise OutOfStock(f"{part_no} is out of stock at store {store_id}")

        if existing:
            # Released, cancelled or returned earlier (e.g. the customer said not now, then yes):
            # claim it again for real, so the store's reserved count stays right
            existing.status = "reserved" if store_id is not None else "ordered"
            if store_id is not None:
                session.execute(
                    update(Stock)
                    .where(Stock.store_id == store_id, Stock.part_no == part_no)
                    .values(reserved=Stock.reserved + 1)
                )
            if commit:
                session.commit()
                session.refresh(existing)
            return existing


        inserted = _insert_ignore_conflict(
            session,
            {
                "ro_id": ro_id,
                "part_no": part_no,
                "source": source or (f"store-{store_id}" if store_id is not None else "supplier"),
                "order_key": order_key,
                "status": "reserved" if store_id is not None else "ordered",
            },
        )
        if inserted and store_id is not None:
            session.execute(
                update(Stock)
                .where(Stock.store_id == store_id, Stock.part_no == part_no)
                .values(reserved=Stock.reserved + 1)
            )
        reservation = session.query(Reservation).filter(Reservation.order_key == order_key).one()
        if commit:
            session.commit()
            session.refresh(reservation)
        return reservation
    except OutOfStock:
        raise
    except Exception:
        if commit:
            session.rollback()
        raise
    finally:
        if own_session:
            session.close()
