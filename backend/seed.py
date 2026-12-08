"""Seed script for Missing Piece: 3 stores, 4 bays each, 7 technicians, 30 parts, 3 suppliers, 21 repair orders."""

from datetime import date, datetime, time, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from config import settings
import clock
from database import Base, SessionLocal, engine, ensure_columns
from models import (
    Alternative,
    Bay,
    JobPart,
    Part,
    RepairOrder,
    Stock,
    Store,
    Supplier,
    Technician,
    Vehicle,
)


STORY_ANCHOR = time(10, 15)  # the story's "now": Ravi flags the pump at 10:18


def demo_anchor(db: Optional[Session] = None) -> datetime:
    """
    T for the demo day: start the shop clock (DEMO_CLOCK, or 10:15 AM outside 8 AM-6 PM, or
    the real time) and round up to the next 15 minutes.
    """
    now = clock.start_day(db=db)
    return now + timedelta(minutes=(-now.minute) % 15)


def seed_database(db: Session, reset: bool = False) -> None:
    if reset:
        Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    ensure_columns()

    if db.query(Store).count() > 0:
        _ensure_users(db)
        return

    # 1. Stores (3 stores)
    stores = [
        Store(id=1, name="Store A - Downtown", distance_km=0.0),
        Store(id=2, name="Store B - Sister Store", distance_km=22.5),
        Store(id=3, name="Store C - Westside", distance_km=45.0),
    ]
    db.add_all(stores)
    db.flush()

    # 2. Bays (4 bays per store = 12 bays)
    bays = []
    bay_id = 1
    for store_id in (1, 2, 3):
        for b_num in range(1, 5):
            bays.append(Bay(id=bay_id, store_id=store_id, name=f"Bay {b_num}"))
            bay_id += 1
    db.add_all(bays)
    db.flush()

    # Story times move with the demo clock (see demo_anchor); shifts are stored as "HH:MM".
    anchor = demo_anchor(db)
    today = anchor.date()

    def shift(hr: int, mn: int = 0) -> str:
        t = anchor + (datetime.combine(today, time(hr, mn)) - datetime.combine(today, STORY_ANCHOR))
        return t.strftime("%H:%M")

    # 3. Technicians (6 technicians with skills & shifts)
    technicians = [
        Technician(
            id=1,
            store_id=1,
            name="Ravi",
            skills=["brake job", "water pump replacement", "oil change", "alternator replacement"],
            shift_start=shift(8, 0),
            shift_end=shift(17, 0),
        ),
        Technician(
            id=2,
            store_id=1,
            name="Maya",
            skills=["oil change", "battery replacement", "brake job"],
            shift_start=shift(8, 0),
            shift_end=shift(17, 0),
        ),
        Technician(
            id=3,
            store_id=1,
            name="Carlos",
            # battery replacement: Carlos is booked on Liam's battery job (RO #4523) today
            skills=["brake job", "suspension repair", "oil change", "battery replacement"],
            shift_start=shift(9, 0),
            shift_end=shift(18, 0),
        ),
        Technician(
            id=4,
            store_id=2,
            name="Elena",
            skills=["brake job", "water pump replacement", "oil change"],
            shift_start=shift(8, 0),
            shift_end=shift(17, 0),
        ),
        Technician(
            id=5,
            store_id=2,
            name="Marcus",
            skills=["oil change", "battery replacement", "alternator replacement"],
            shift_start=shift(8, 0),
            shift_end=shift(17, 0),
        ),
        Technician(
            id=6,
            store_id=3,
            name="Priya",
            skills=["brake job", "water pump replacement", "suspension repair"],
            shift_start=shift(8, 0),
            shift_end=shift(17, 0),
        ),
        # A 4th technician at Store A, so all four bays are busy in the morning: Bay 3 is the
        # only bay that can take waiting work while Sarah's part is on its way.
        Technician(
            id=7,
            store_id=1,
            name="Omar",
            skills=["suspension repair", "brake job"],
            shift_start=shift(8, 0),
            shift_end=shift(17, 0),
        ),
    ]
    db.add_all(technicians)
    db.flush()

    # 4. Pre-loaded demo VINs (works offline without NHTSA API)
    vehicles = [
        Vehicle(vin="2T3F1RFV5MW204521", make="Toyota", model="RAV4", year=2021, engine="2.5L"),
        Vehicle(vin="2T3BFREV8FW312018", make="Toyota", model="RAV4", year=2015, engine="2.5L"),
        Vehicle(vin="5J6RW2H89LA014210", make="Honda", model="CR-V", year=2020, engine="1.5L"),
        Vehicle(vin="1FTEW1EP5LFA10234", make="Ford", model="F-150", year=2020, engine="2.7L"),
        Vehicle(vin="4T1G11AK9MU512345", make="Toyota", model="Camry", year=2021, engine="2.5L"),
        Vehicle(vin="4S4BTANC5M3118822", make="Subaru", model="Outback", year=2021, engine="2.5L"),
        Vehicle(vin="4S4BTGND3M3175312", make="Subaru", model="Outback", year=2021, engine="2.5L"),  # Grace's car
    ]
    db.add_all(vehicles)
    db.flush()

    # 5. Job-to-parts map
    job_parts = [
        JobPart(job_type="brake job", part_category="brake pads", qty=1),
        JobPart(job_type="brake job", part_category="brake rotors", qty=1),
        JobPart(job_type="oil change", part_category="oil filter", qty=1),
        JobPart(job_type="oil change", part_category="engine oil", qty=1),
        JobPart(job_type="water pump replacement", part_category="water pump", qty=1),
        JobPart(job_type="alternator replacement", part_category="alternator", qty=1),
        JobPart(job_type="battery replacement", part_category="battery", qty=1),
        JobPart(job_type="suspension repair", part_category="strut assembly", qty=1),
    ]
    db.add_all(job_parts)
    db.flush()

    # 6. 30 Parts
    parts = [
        # Toyota RAV4 2019-2023 2.5L (Sarah's SUV)
        Part(part_no="TOY-WP-2021", category="water pump", name="Water Pump (2019-2023 RAV4 2.5L)", make="Toyota", model="RAV4", year_from=2019, year_to=2023, engine="2.5L"),
        Part(part_no="TOY-BP-2021", category="brake pads", name="Front Brake Pads (RAV4)", make="Toyota", model="RAV4", year_from=2019, year_to=2023, engine="2.5L"),
        Part(part_no="TOY-BR-2021", category="brake rotors", name="Front Brake Rotors (RAV4)", make="Toyota", model="RAV4", year_from=2019, year_to=2023, engine="2.5L"),
        Part(part_no="TOY-OF-2021", category="oil filter", name="OEM Oil Filter (RAV4)", make="Toyota", model="RAV4", year_from=2019, year_to=2023, engine="2.5L"),
        Part(part_no="TOY-EO-2021", category="engine oil", name="0W-16 Synthetic Oil 5Qt", make="Toyota", model="RAV4", year_from=2019, year_to=2023, engine="2.5L"),
        Part(part_no="TOY-ALT-2021", category="alternator", name="Alternator 130A (RAV4)", make="Toyota", model="RAV4", year_from=2019, year_to=2023, engine="2.5L"),
        Part(part_no="TOY-BAT-2021", category="battery", name="AGM Battery H5 (RAV4)", make="Toyota", model="RAV4", year_from=2019, year_to=2023, engine="2.5L"),
        Part(part_no="TOY-STR-2021", category="strut assembly", name="Front Strut Assembly (RAV4)", make="Toyota", model="RAV4", year_from=2019, year_to=2023, engine="2.5L"),
        # Toyota RAV4 2013-2018 2.5L (different year -> different part!)
        Part(part_no="TOY-WP-2015", category="water pump", name="Water Pump (2013-2018 RAV4 2.5L)", make="Toyota", model="RAV4", year_from=2013, year_to=2018, engine="2.5L"),
        Part(part_no="TOY-BP-2015", category="brake pads", name="Front Brake Pads (2013-2018 RAV4)", make="Toyota", model="RAV4", year_from=2013, year_to=2018, engine="2.5L"),
        Part(part_no="TOY-BR-2015", category="brake rotors", name="Front Brake Rotors (2013-2018 RAV4)", make="Toyota", model="RAV4", year_from=2013, year_to=2018, engine="2.5L"),
        # Honda CR-V 2017-2022 1.5L
        Part(part_no="HON-WP-2020", category="water pump", name="Water Pump (CR-V 1.5L)", make="Honda", model="CR-V", year_from=2017, year_to=2022, engine="1.5L"),
        Part(part_no="HON-BP-2020", category="brake pads", name="Ceramic Brake Pads (CR-V)", make="Honda", model="CR-V", year_from=2017, year_to=2022, engine="1.5L"),
        Part(part_no="HON-BR-2020", category="brake rotors", name="Brake Rotors (CR-V)", make="Honda", model="CR-V", year_from=2017, year_to=2022, engine="1.5L"),
        Part(part_no="HON-OF-2020", category="oil filter", name="Oil Filter (CR-V 1.5L)", make="Honda", model="CR-V", year_from=2017, year_to=2022, engine="1.5L"),
        Part(part_no="HON-EO-2020", category="engine oil", name="0W-20 Synthetic Oil 5Qt", make="Honda", model="CR-V", year_from=2017, year_to=2022, engine="1.5L"),
        Part(part_no="HON-ALT-2020", category="alternator", name="Alternator (CR-V 1.5L)", make="Honda", model="CR-V", year_from=2017, year_to=2022, engine="1.5L"),
        # Ford F-150 2018-2022 2.7L
        Part(part_no="FRD-WP-2020", category="water pump", name="Water Pump (F-150 2.7L)", make="Ford", model="F-150", year_from=2018, year_to=2022, engine="2.7L"),
        Part(part_no="FRD-BP-2020", category="brake pads", name="Heavy Duty Brake Pads (F-150)", make="Ford", model="F-150", year_from=2018, year_to=2022, engine="2.7L"),
        Part(part_no="FRD-BR-2020", category="brake rotors", name="Brake Rotors (F-150)", make="Ford", model="F-150", year_from=2018, year_to=2022, engine="2.7L"),
        Part(part_no="FRD-OF-2020", category="oil filter", name="Motorcraft Oil Filter (F-150)", make="Ford", model="F-150", year_from=2018, year_to=2022, engine="2.7L"),
        Part(part_no="FRD-EO-2020", category="engine oil", name="5W-30 Synthetic Blend 6Qt", make="Ford", model="F-150", year_from=2018, year_to=2022, engine="2.7L"),
        Part(part_no="FRD-BAT-2020", category="battery", name="Battery H6 (F-150)", make="Ford", model="F-150", year_from=2018, year_to=2022, engine="2.7L"),
        # Toyota Camry 2018-2023 2.5L
        Part(part_no="CAM-WP-2021", category="water pump", name="Water Pump (Camry 2.5L)", make="Toyota", model="Camry", year_from=2018, year_to=2023, engine="2.5L"),
        Part(part_no="CAM-BP-2021", category="brake pads", name="Brake Pads (Camry)", make="Toyota", model="Camry", year_from=2018, year_to=2023, engine="2.5L"),
        Part(part_no="CAM-BR-2021", category="brake rotors", name="Brake Rotors (Camry)", make="Toyota", model="Camry", year_from=2018, year_to=2023, engine="2.5L"),
        Part(part_no="CAM-OF-2021", category="oil filter", name="Oil Filter (Camry 2.5L)", make="Toyota", model="Camry", year_from=2018, year_to=2023, engine="2.5L"),
        # Subaru Outback 2020-2023 2.5L
        Part(part_no="SUB-WP-2021", category="water pump", name="Water Pump (Outback 2.5L)", make="Subaru", model="Outback", year_from=2020, year_to=2023, engine="2.5L"),
        Part(part_no="SUB-BP-2021", category="brake pads", name="Brake Pads (Outback)", make="Subaru", model="Outback", year_from=2020, year_to=2023, engine="2.5L"),
        Part(part_no="SUB-STR-2021", category="strut assembly", name="Front Strut Assembly (Outback)", make="Subaru", model="Outback", year_from=2020, year_to=2023, engine="2.5L"),
        Part(part_no="SUB-ALT-2021", category="alternator", name="Alternator (Outback 2.5L)", make="Subaru", model="Outback", year_from=2020, year_to=2023, engine="2.5L"),
    ]
    db.add_all(parts)
    db.flush()

    # Approved alternative example for Source
    db.add(Alternative(part_no="TOY-WP-2021", alt_part_no="CAM-WP-2021", approved=False))

    # 7. Stock across the 3 stores
    stock_rows = []
    # TOY-BP-2015: Noah's brake pads come from a sister store and the agent approves it alone
    store1_zero = {"TOY-WP-2021", "HON-ALT-2020", "FRD-BR-2020", "SUB-ALT-2021", "TOY-BP-2015"}
    # SUB-WP-2021: no store has the Outback's water pump and no supplier lists it, so finding it on
    # Olivia's car gives the "No source found" card (the walkthrough's afternoon)
    NOWHERE = {"SUB-WP-2021"}
    for p in parts:
        # Store 1
        qty1 = 0 if p.part_no in store1_zero else 4
        # Store 2 (the sister store has one TOY-WP-2021 left)
        qty2 = 1 if p.part_no == "TOY-WP-2021" else 3  # its last one: Store B's manager is asked first
        # Store 3 (sold out of TOY-WP-2021, so the sister store is the only transfer)
        qty3 = 0 if p.part_no == "TOY-WP-2021" else 2
        if p.part_no in NOWHERE:
            qty1 = qty2 = qty3 = 0
        stock_rows.append(Stock(store_id=1, part_no=p.part_no, qty=qty1, reserved=0))
        stock_rows.append(Stock(store_id=2, part_no=p.part_no, qty=qty2, reserved=0))
        stock_rows.append(Stock(store_id=3, part_no=p.part_no, qty=qty3, reserved=0))
    db.add_all(stock_rows)
    db.flush()

    # 8. Suppliers (3 suppliers)
    suppliers = [
        Supplier(id=1, name="Supplier A", part_no="TOY-WP-2021", price=4000.0, delivery_cost=500.0, eta_hours=4.0),
        Supplier(id=2, name="Supplier B", part_no="TOY-WP-2021", price=4375.0, delivery_cost=625.0, eta_hours=None),
        Supplier(id=3, name="Supplier C", part_no="HON-ALT-2020", price=6000.0, delivery_cost=375.0, eta_hours=3.0,
                 rush_eta_hours=1.0, rush_fee=1800.0, return_days=14),
        Supplier(id=4, name="Supplier A", part_no="FRD-BR-2020", price=2750.0, delivery_cost=375.0, eta_hours=2.5,
                 rush_eta_hours=1.0, rush_fee=1000.0),
    ]
    db.add_all(suppliers)
    db.flush()

    # 8b. The last 60 days of deliveries, so supplier reliability has a record to learn from (source/reliability.py):
    # Supplier A is on time 9 times in 10; Supplier C was late 3 times in 6 and once sent a damaged alternator.
    from models import Delivery

    def delivered(source, part_no, days_ago, late_hours=0.0, problem=None):
        promised = datetime.utcnow() - timedelta(days=days_ago)
        db.add(Delivery(source=source, source_type="supplier", part_no=part_no, promised_at=promised,
                        arrived_at=promised + timedelta(hours=late_hours), problem=problem, created_at=promised))

    for d in (4, 9, 13, 18, 24, 30, 37, 43, 51):
        delivered("Supplier A", "TOY-WP-2021" if d % 2 else "FRD-BR-2020", d)
    delivered("Supplier A", "TOY-WP-2021", 56, late_hours=0.5)
    for d, late, problem in ((6, 2.0, None), (15, 0.0, None), (22, 1.5, None), (33, 0.0, "damaged"), (41, 2.5, None), (55, 0.0, None)):
        delivered("Supplier C", "HON-ALT-2020", d, late, problem)
    for d, late in ((11, 3.0), (26, 0.0), (39, 3.0), (52, 0.0)):
        delivered("Supplier B", "TOY-WP-2021", d, late)

    # 9. 20 Repair Orders (including RO #4521 Sarah's SUV in Bay 3, today's waiting jobs, and tomorrow's bookings)
    today = anchor.date()
    tomorrow = today + timedelta(days=1)


    def at(hr: int, mn: int = 0) -> datetime:
        """A story time today (e.g. 13:00), moved so that 10:15 in the story is T."""
        return anchor + (datetime.combine(today, time(hr, mn)) - datetime.combine(today, STORY_ANCHOR))

    def dt(d: date, hr: int, mn: int = 0) -> datetime:
        return datetime.combine(d, time(hr, mn))

    repair_orders = [
        # Hero RO #4521: Sarah's SUV in Bay 3 (Store 1, Bay 3 = bay_id 3, Ravi = tech_id 1)
        RepairOrder(
            id=4521,
            vin="2T3F1RFV5MW204521",
            store_id=1,
            bay_id=3,
            tech_id=1,
            job_type="brake job",
            customer_name="Sarah",
            status="in_progress",
            scheduled_date=today,
            promised_at=at(13, 0),
            duration_minutes=120,
        ),
        # Today's other Store 1 ROs (including waiting oil change for Bay 3 re-plan)
        RepairOrder(id=4522, vin="5J6RW2H89LA014210", store_id=1, bay_id=1, tech_id=2, job_type="oil change", customer_name="David", status="scheduled", scheduled_date=today, promised_at=at(12, 0), duration_minutes=60),
        RepairOrder(id=4523, vin="1FTEW1EP5LFA10234", store_id=1, bay_id=2, tech_id=3, job_type="battery replacement", customer_name="Liam", status="in_progress", scheduled_date=today, promised_at=at(11, 30), duration_minutes=45),
        RepairOrder(id=4524, vin="4T1G11AK9MU512345", store_id=1, bay_id=4, tech_id=2, job_type="oil change", customer_name="Emma", status="scheduled", scheduled_date=today, promised_at=at(14, 0), duration_minutes=60),
        RepairOrder(id=4525, vin="2T3BFREV8FW312018", store_id=1, bay_id=1, tech_id=1, job_type="brake job", customer_name="Noah", status="scheduled", scheduled_date=today, promised_at=at(17, 30), duration_minutes=90, starts_at=at(15, 30)),
        RepairOrder(id=4526, vin="4S4BTANC5M3118822", store_id=1, bay_id=2, tech_id=3, job_type="brake job", customer_name="Olivia", status="scheduled", scheduled_date=today, promised_at=at(16, 0), duration_minutes=90),
        # Bay 4 is busy all morning: Grace's suspension repair with Omar, under way since 10:00 (story time).
        RepairOrder(id=4541, vin="4S4BTGND3M3175312", store_id=1, bay_id=4, tech_id=7, job_type="suspension repair", customer_name="Grace", status="in_progress", scheduled_date=today, promised_at=at(13, 0), duration_minutes=180),
        RepairOrder(id=4527, vin="5J6RW2H89LA014210", store_id=1, bay_id=4, tech_id=2, job_type="oil change", customer_name="Ava", status="completed", scheduled_date=today, promised_at=at(9, 30), duration_minutes=60),
        # Tomorrow's bookings at Store 1 (night_check will flag RO #4528 & #4529!)
        RepairOrder(id=4528, vin="5J6RW2H89LA014210", store_id=1, bay_id=1, tech_id=1, job_type="alternator replacement", customer_name="Ethan", status="scheduled", scheduled_date=tomorrow, promised_at=dt(tomorrow, 11, 0), duration_minutes=90),
        RepairOrder(id=4529, vin="1FTEW1EP5LFA10234", store_id=1, bay_id=2, tech_id=3, job_type="brake job", customer_name="Sophia", status="scheduled", scheduled_date=tomorrow, promised_at=dt(tomorrow, 12, 0), duration_minutes=90),
        RepairOrder(id=4530, vin="2T3F1RFV5MW204521", store_id=1, bay_id=3, tech_id=2, job_type="oil change", customer_name="Mason", status="scheduled", scheduled_date=tomorrow, promised_at=dt(tomorrow, 10, 30), duration_minutes=60),
        RepairOrder(id=4531, vin="4T1G11AK9MU512345", store_id=1, bay_id=4, tech_id=1, job_type="brake job", customer_name="Isabella", status="scheduled", scheduled_date=tomorrow, promised_at=dt(tomorrow, 14, 0), duration_minutes=90),
        RepairOrder(id=4532, vin="4S4BTANC5M3118822", store_id=1, bay_id=1, tech_id=1, job_type="alternator replacement", customer_name="Lucas", status="scheduled", scheduled_date=tomorrow, promised_at=dt(tomorrow, 15, 0), duration_minutes=90),
        # Store 2 ROs
        RepairOrder(id=4533, vin="2T3F1RFV5MW204521", store_id=2, bay_id=5, tech_id=4, job_type="brake job", customer_name="Mia", status="scheduled", scheduled_date=today, promised_at=at(13, 0), duration_minutes=90),
        RepairOrder(id=4534, vin="5J6RW2H89LA014210", store_id=2, bay_id=6, tech_id=5, job_type="oil change", customer_name="Jacob", status="scheduled", scheduled_date=today, promised_at=at(11, 0), duration_minutes=60),
        RepairOrder(id=4535, vin="1FTEW1EP5LFA10234", store_id=2, bay_id=7, tech_id=4, job_type="water pump replacement", customer_name="Amelia", status="scheduled", scheduled_date=tomorrow, promised_at=dt(tomorrow, 14, 0), duration_minutes=120),
        RepairOrder(id=4536, vin="4T1G11AK9MU512345", store_id=2, bay_id=8, tech_id=5, job_type="battery replacement", customer_name="Harper", status="scheduled", scheduled_date=tomorrow, promised_at=dt(tomorrow, 10, 0), duration_minutes=45),
        # Store 3 ROs
        RepairOrder(id=4537, vin="4S4BTANC5M3118822", store_id=3, bay_id=9, tech_id=6, job_type="brake job", customer_name="Evelyn", status="scheduled", scheduled_date=today, promised_at=at(12, 30), duration_minutes=90),
        RepairOrder(id=4538, vin="2T3BFREV8FW312018", store_id=3, bay_id=10, tech_id=6, job_type="water pump replacement", customer_name="Daniel", status="scheduled", scheduled_date=today, promised_at=at(15, 0), duration_minutes=120),
        RepairOrder(id=4539, vin="5J6RW2H89LA014210", store_id=3, bay_id=11, tech_id=6, job_type="brake job", customer_name="Ella", status="scheduled", scheduled_date=tomorrow, promised_at=dt(tomorrow, 13, 0), duration_minutes=90),
        RepairOrder(id=4540, vin="1FTEW1EP5LFA10234", store_id=3, bay_id=12, tech_id=6, job_type="brake job", customer_name="Henry", status="scheduled", scheduled_date=tomorrow, promised_at=dt(tomorrow, 16, 0), duration_minutes=90),
    ]
    db.add_all(repair_orders)
    db.flush()

    # 10. Last month's stalls at Store A (resolved), so the stocking tips have history to learn from.
    from models import Stall

    history = [("TOY-WP-2021", "water pump", d) for d in (3, 9, 16, 24)]
    history += [("HON-ALT-2020", "alternator", d) for d in (5, 12, 27)]
    history += [("FRD-BR-2020", "brake rotors", d) for d in (8, 21)]
    history += [("SUB-ALT-2021", "alternator", 14)]
    for pno, cat, days_ago in history:
        db.add(
            Stall(
                ro_id=4527,
                note=f"{cat} needed, none on the shelf",
                notes=[],
                missing=[pno],
                held=[],
                read_by="keywords",
                note_category=cat,
                status="resolved",
                flagged_at="10:00 AM",
                created_at=datetime.utcnow() - timedelta(days=days_ago),
            )
        )
    db.commit()
    _ensure_users(db)


def _ensure_users(db: Session) -> None:
    from workflow.people import ensure_users
    from workflow.reports import seed_history

    ensure_users(db)
    seed_history(db)


if __name__ == "__main__":
    with SessionLocal() as session:
        seed_database(session, reset=True)
        print("Seeded Missing Piece database successfully (3 stores, 12 bays, 7 techs, 30 parts, 21 ROs).")
