from datetime import datetime, date
from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    Text,
)
from database import Base


class Store(Base):
    __tablename__ = "stores"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(Text, nullable=False)
    distance_km = Column(Float, nullable=False, default=0.0)


class Bay(Base):
    __tablename__ = "bays"

    id = Column(Integer, primary_key=True, index=True)
    store_id = Column(Integer, ForeignKey("stores.id"), nullable=False)
    name = Column(Text, nullable=False)


class Technician(Base):
    __tablename__ = "technicians"

    id = Column(Integer, primary_key=True, index=True)
    store_id = Column(Integer, ForeignKey("stores.id"), nullable=False)
    name = Column(Text, nullable=False)
    skills = Column(JSON, nullable=False, default=list)
    shift_start = Column(Text, nullable=False)
    shift_end = Column(Text, nullable=False)


class Vehicle(Base):
    __tablename__ = "vehicles"

    vin = Column(Text, primary_key=True, index=True)
    make = Column(Text, nullable=False)
    model = Column(Text, nullable=False)
    year = Column(Integer, nullable=False)
    engine = Column(Text, nullable=False)


class RepairOrder(Base):
    __tablename__ = "repair_orders"

    id = Column(Integer, primary_key=True, index=True)
    vin = Column(Text, ForeignKey("vehicles.vin"), nullable=False)
    store_id = Column(Integer, ForeignKey("stores.id"), nullable=False)
    bay_id = Column(Integer, ForeignKey("bays.id"), nullable=True)
    tech_id = Column(Integer, ForeignKey("technicians.id"), nullable=True)
    job_type = Column(Text, nullable=False, default="brake job")
    customer_name = Column(Text, nullable=False, default="Customer")
    status = Column(Text, nullable=False, default="scheduled")
    scheduled_date = Column(Date, nullable=False, default=date.today)
    promised_at = Column(DateTime, nullable=False)
    duration_minutes = Column(Integer, nullable=False, default=90)


class JobPart(Base):
    __tablename__ = "job_parts"

    id = Column(Integer, primary_key=True, index=True)
    job_type = Column(Text, nullable=False, index=True)
    part_category = Column(Text, nullable=False)
    qty = Column(Integer, nullable=False, default=1)


class Part(Base):
    __tablename__ = "parts"

    part_no = Column(Text, primary_key=True, index=True)
    category = Column(Text, nullable=False, index=True)
    name = Column(Text, nullable=False, default="")
    make = Column(Text, nullable=False)
    model = Column(Text, nullable=False)
    year_from = Column(Integer, nullable=False)
    year_to = Column(Integer, nullable=False)
    engine = Column(Text, nullable=False)


class Stock(Base):
    __tablename__ = "stock"

    store_id = Column(Integer, ForeignKey("stores.id"), primary_key=True)
    part_no = Column(Text, ForeignKey("parts.part_no"), primary_key=True)
    qty = Column(Integer, nullable=False, default=0)
    reserved = Column(Integer, nullable=False, default=0)


class Supplier(Base):
    __tablename__ = "suppliers"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(Text, nullable=False)
    part_no = Column(Text, ForeignKey("parts.part_no"), nullable=False)
    price = Column(Float, nullable=False)
    delivery_cost = Column(Float, nullable=False, default=0.0)
    eta_hours = Column(Float, nullable=True)


class Reservation(Base):
    __tablename__ = "reservations"

    id = Column(Integer, primary_key=True, index=True)
    ro_id = Column(Integer, ForeignKey("repair_orders.id"), nullable=False)
    part_no = Column(Text, ForeignKey("parts.part_no"), nullable=False)
    source = Column(Text, nullable=False)
    order_key = Column(Text, nullable=False, unique=True)
    status = Column(Text, nullable=False, default="reserved")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class Plan(Base):
    __tablename__ = "plans"

    id = Column(Integer, primary_key=True, index=True)
    ro_id = Column(Integer, ForeignKey("repair_orders.id"), nullable=False)
    options = Column(JSON, nullable=False, default=list)
    chosen_option = Column(JSON, nullable=True)
    status = Column(Text, nullable=False, default="proposed")
    schedule = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class AuditLog(Base):
    __tablename__ = "audit_log"

    id = Column(Integer, primary_key=True, index=True)
    time = Column(DateTime, nullable=False, default=datetime.utcnow)
    actor = Column(Text, nullable=False)
    action = Column(Text, nullable=False)
    input = Column(JSON, nullable=True)
    reason = Column(Text, nullable=True)


class Stall(Base):
    __tablename__ = "stalls"

    id = Column(Integer, primary_key=True, index=True)
    ro_id = Column(Integer, ForeignKey("repair_orders.id"), nullable=False)
    note = Column(Text, nullable=False, default="")
    missing = Column(JSON, nullable=False, default=list)
    held = Column(JSON, nullable=False, default=list)
    read_by = Column(Text, nullable=False, default="AI")
    confidence = Column(Float, nullable=True)
    note_category = Column(Text, nullable=True)
    notes = Column(JSON, nullable=True)  # every note on this job: [{text, flagged_at, category}]
    status = Column(Text, nullable=False, default="open")
    flagged_at = Column(Text, nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class AppState(Base):
    """Small key/value settings the app keeps between restarts (e.g. the demo clock offset)."""

    __tablename__ = "app_state"

    key = Column(Text, primary_key=True)
    value = Column(Text, nullable=False)


class Schedule(Base):
    """One re-plan of a store's day (Re-plan). The newest row per store is the live plan."""

    __tablename__ = "schedules"

    id = Column(Integer, primary_key=True, index=True)
    store_id = Column(Integer, ForeignKey("stores.id"), nullable=False, index=True)
    reason = Column(Text, nullable=False)
    schedule = Column(JSON, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class Alternative(Base):
    __tablename__ = "alternatives"

    id = Column(Integer, primary_key=True, index=True)
    part_no = Column(Text, ForeignKey("parts.part_no"), nullable=False)
    alt_part_no = Column(Text, ForeignKey("parts.part_no"), nullable=False)
    approved = Column(Boolean, nullable=False, default=True)


class Message(Base):
    __tablename__ = "messages"

    id = Column(Integer, primary_key=True, index=True)
    ro_id = Column(Integer, ForeignKey("repair_orders.id"), nullable=False)
    text = Column(Text, nullable=False)
    sent_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    lang = Column(Text, nullable=True)  # the customer's app language when it was sent
    translations = Column(JSON, nullable=True)  # {lang: {sms, app, by, asks}}, see trust/translate.py
    facts = Column(JSON, nullable=True)  # what the text says, to fill a template in another language


class NightWarning(Base):
    __tablename__ = "night_warnings"

    id = Column(Integer, primary_key=True, index=True)
    check_date = Column(Date, nullable=False, index=True)
    ro_id = Column(Integer, ForeignKey("repair_orders.id"), nullable=False)
    vin = Column(Text, nullable=False)
    job_type = Column(Text, nullable=False)
    missing_parts = Column(JSON, nullable=False, default=list)
    held_parts = Column(JSON, nullable=False, default=list)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


# ---------------------------------------------------------------------------
# People and their work: who uses the app, what waits for a manager, and what
# the customer sees (chat, bill, payment, how they get the car back).
# ---------------------------------------------------------------------------


class User(Base):
    """A demo sign-in: a technician, a store manager or a customer (one per repair order)."""

    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    name = Column(Text, nullable=False)
    role = Column(Text, nullable=False, index=True)  # technician | manager | customer
    title = Column(Text, nullable=False, default="")
    store_id = Column(Integer, ForeignKey("stores.id"), nullable=True)
    tech_id = Column(Integer, ForeignKey("technicians.id"), nullable=True)
    ro_id = Column(Integer, ForeignKey("repair_orders.id"), nullable=True)


class ApprovalRequest(Base):
    """
    Something the agent may not do on its own. kind "plan": the fix makes a customer late or later
    than promised, is new work they haven't agreed to, or has an unknown delivery time, so the
    car's own store manager decides.
    kind "last_unit": the best source is another store's last unit, so that store's manager decides.
    """

    __tablename__ = "approval_requests"

    id = Column(Integer, primary_key=True, index=True)
    kind = Column(Text, nullable=False)
    status = Column(Text, nullable=False, default="pending", index=True)  # pending | approved | rejected | closed
    store_id = Column(Integer, ForeignKey("stores.id"), nullable=False, index=True)  # whose manager decides
    ro_id = Column(Integer, ForeignKey("repair_orders.id"), nullable=False, index=True)
    plan_id = Column(Integer, ForeignKey("plans.id"), nullable=True)
    stall_id = Column(Integer, ForeignKey("stalls.id"), nullable=True)
    part_no = Column(Text, nullable=True)
    source_store_id = Column(Integer, nullable=True)
    picks = Column(JSON, nullable=False, default=list)  # the options the agent proposes
    reasons = Column(JSON, nullable=False, default=list)  # why a person has to decide
    impact = Column(JSON, nullable=True)  # pickup times before and after
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    decided_by = Column(Text, nullable=True)
    decided_at = Column(DateTime, nullable=True)
    note = Column(Text, nullable=True)


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id = Column(Integer, primary_key=True, index=True)
    ro_id = Column(Integer, ForeignKey("repair_orders.id"), nullable=False, index=True)
    sender = Column(Text, nullable=False)  # customer | bot | manager | system
    author = Column(Text, nullable=False, default="")
    text = Column(Text, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class Escalation(Base):
    """A customer conversation the assistant handed to the store manager."""

    __tablename__ = "escalations"

    id = Column(Integer, primary_key=True, index=True)
    ro_id = Column(Integer, ForeignKey("repair_orders.id"), nullable=False, index=True)
    store_id = Column(Integer, ForeignKey("stores.id"), nullable=False, index=True)
    status = Column(Text, nullable=False, default="open")  # open | resolved
    reason = Column(Text, nullable=False, default="")
    opened_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    resolved_at = Column(DateTime, nullable=True)
    resolved_by = Column(Text, nullable=True)
    note = Column(Text, nullable=True)


class BillAdjustment(Base):
    """A manager's change to what the customer pays (a goodwill discount, a waived charge)."""

    __tablename__ = "bill_adjustments"

    id = Column(Integer, primary_key=True, index=True)
    ro_id = Column(Integer, ForeignKey("repair_orders.id"), nullable=False, index=True)
    amount = Column(Float, nullable=False)  # negative = discount
    reason = Column(Text, nullable=False)
    by = Column(Text, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class Payment(Base):
    __tablename__ = "payments"

    id = Column(Integer, primary_key=True, index=True)
    ro_id = Column(Integer, ForeignKey("repair_orders.id"), nullable=False, index=True)
    amount_paise = Column(Integer, nullable=False)
    currency = Column(Text, nullable=False, default="INR")
    provider_order_id = Column(Text, nullable=False, unique=True)
    provider_payment_id = Column(Text, nullable=True)
    status = Column(Text, nullable=False, default="created")  # created | paid | failed
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    paid_at = Column(DateTime, nullable=True)


class Handover(Base):
    """How the customer gets the car back: collect at the store or home delivery."""

    __tablename__ = "handovers"

    ro_id = Column(Integer, ForeignKey("repair_orders.id"), primary_key=True)
    mode = Column(Text, nullable=False, default="store")  # store | home
    address = Column(Text, nullable=True)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class OpsEvent(Base):
    """
    One thing that happened at a store on a past day, for the manager's reports: a part that
    wasn't on the shelf, a part borrowed from or lent to a sister store, a supplier order, who
    approved the fix, a customer asking for a person. Today's numbers come from the live tables;
    this table holds the days before (seeded with a month of realistic history for the demo).
    """
    __tablename__ = "ops_events"

    id = Column(Integer, primary_key=True, index=True)
    day = Column(Date, nullable=False, index=True)
    store_id = Column(Integer, ForeignKey("stores.id"), nullable=False, index=True)
    # stockout | borrowed | lent | supplier_order | auto_approved | manager_approved | rejected | escalation
    kind = Column(Text, nullable=False)
    category = Column(Text, nullable=True)  # part category
    other_store_id = Column(Integer, nullable=True)  # borrowed from / lent to
    minutes = Column(Float, nullable=True)  # stockout: minutes from the note to a confirmed part
