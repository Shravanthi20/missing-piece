"""
The customer's bill: the booked job, any extra repair the technician found (once it is
approved), the manager's adjustments, and GST. Prices are in rupees for the Razorpay test
checkout; the internal cost model (idle bay hours, loaners) is never billed to the customer.
"""
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from config import settings
from models import BillAdjustment, Part, Payment, Plan, RepairOrder
from spot.parts_map import parts_for_job

JOB_PRICES = {
    "oil change": 2499.0,
    "brake job": 7999.0,
    "battery replacement": 6499.0,
    "suspension repair": 14999.0,
    "alternator replacement": 18999.0,
    "water pump replacement": 11999.0,
}
ADDED_REPAIR_PRICES = {
    "water pump": 11999.0,
    "alternator": 18999.0,
    "brake rotors": 5499.0,
    "brake pads": 3499.0,
    "battery": 6499.0,
    "strut assembly": 9999.0,
    "oil filter": 499.0,
    "engine oil": 1999.0,
}
DEFAULT_JOB_PRICE = 4999.0
DEFAULT_ADDED_PRICE = 3999.0


def _title(s: str) -> str:
    return s[:1].upper() + s[1:] if s else s


def bill(ro: RepairOrder, db: Session) -> Dict[str, Any]:
    lines: List[Dict[str, Any]] = [
        {"label": _title(ro.job_type), "amount": JOB_PRICES.get(ro.job_type, DEFAULT_JOB_PRICE), "kind": "job",
         "job_type": ro.job_type}
    ]
    booked = set(parts_for_job(ro.job_type, db=db))
    seen = set()
    for plan in db.query(Plan).filter(Plan.ro_id == ro.id, Plan.status == "approved").all():
        if (plan.chosen_option or {}).get("held"):
            continue  # offered, not agreed: it joins the bill when the customer approves
        for c in (plan.chosen_option or {}).get("options", []):
            part = db.query(Part).filter(Part.part_no == c.get("part_no")).first()
            cat = part.category if part else ""
            if not cat or cat in booked or cat in seen:
                continue  # parts of the booked job are already in its price
            seen.add(cat)
            lines.append({"label": f"{_title(cat)} replacement (found during service)",
                          "amount": ADDED_REPAIR_PRICES.get(cat, DEFAULT_ADDED_PRICE), "kind": "added", "category": cat})
    from models import Stall
    from trust.holds import agreed, shelf_extras

    stall = (db.query(Stall).filter(Stall.ro_id == ro.id, Stall.status.in_(("open", "sourced", "clear")))
             .order_by(Stall.id.desc()).first())
    yes = agreed(ro.id, db)
    for part in db.query(Part).filter(Part.part_no.in_(shelf_extras(ro, stall, db))).all():
        if part.category in yes and part.category not in seen:  # found work from our shelf, once she said yes
            seen.add(part.category)
            lines.append({"label": f"{_title(part.category)} replacement (found during service)",
                          "amount": ADDED_REPAIR_PRICES.get(part.category, DEFAULT_ADDED_PRICE), "kind": "added",
                          "category": part.category})
    # A part the car is booked back in for (it went home without it) is billed once it's fitted, not
    # when it arrives: until then the car is at home and the work isn't done
    from source import rebook
    from workflow.views import fitted

    later = rebook.state(ro.id, db)
    if later:
        done = fitted(ro.id, db)
        waiting = {p.category for p in db.query(Part).filter(Part.part_no.in_(later.get("part_nos") or [])).all()
                   if p.part_no not in done}
        lines = [l for l in lines if not (l["kind"] == "added" and l.get("category") in waiting)]
    adjustments = db.query(BillAdjustment).filter(BillAdjustment.ro_id == ro.id).order_by(BillAdjustment.id).all()
    for a in adjustments:
        lines.append({"label": a.reason, "amount": a.amount, "kind": "adjustment", "by": a.by,
                      "at": a.created_at.isoformat()})
    subtotal = round(max(0.0, sum(l["amount"] for l in lines)), 2)
    tax = round(subtotal * settings.BILL_TAX_RATE, 2)
    total = round(subtotal + tax, 2)
    payments = db.query(Payment).filter(Payment.ro_id == ro.id, Payment.status == "paid").order_by(Payment.id).all()
    paid_amount = round(sum(p.amount_paise for p in payments) / 100, 2)
    due = round(max(0.0, total - paid_amount), 2)
    last = payments[-1] if payments else None
    method = None
    if last:
        from models import AuditLog

        for row in db.query(AuditLog).filter(AuditLog.action == "payment_received").all():
            if (row.input or {}).get("payment_id") == last.provider_payment_id:
                method = (row.input or {}).get("method")
    return {
        "ro_id": ro.id,
        "currency": settings.BILL_CURRENCY,
        "lines": lines,
        "subtotal": subtotal,
        "tax_rate": settings.BILL_TAX_RATE,
        "tax": tax,
        "total": total,
        "paid_amount": paid_amount,
        "due": due,
        # A discount after the customer paid: the store owes the difference back.
        "refund_due": round(max(0.0, paid_amount - total), 2),
        "paid": bool(payments) and due == 0,
        "paid_at": last.paid_at.isoformat() if last and last.paid_at else None,
        "payment_id": last.provider_payment_id if last else None,
        "payment_method": method,
    }
