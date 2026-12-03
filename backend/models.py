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
