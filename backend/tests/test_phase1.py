import os
import sys
from datetime import date, timedelta

# Ensure backend/ is on sys.path and use an isolated SQLite test DB
BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

os.environ["DATABASE_URL"] = "sqlite:///./test_phase1.db"
os.environ["LLM_ENABLED"] = "false"

import pytest
from fastapi.testclient import TestClient

from config import settings
from database import Base, engine, SessionLocal
from main import app
from seed import seed_database
from spot.night_check import night_check
from spot.note_reader import read_note
from spot.parts_map import parts_for_job
from spot.stock_check import check_stock
from spot.vin import decode_vin, fit_part


@pytest.fixture(autouse=True)
def reset_db():
    settings.LLM_ENABLED = False
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_database(db, reset=False)
    yield


def test_parts_for_job():
    with SessionLocal() as db:
        cats = parts_for_job("brake job", db=db)
        assert "brake pads" in cats
        assert "brake rotors" in cats


def test_vin_decode_and_fit_part_year_difference():
    with SessionLocal() as db:
        sarah_vin = "2T3F1RFV5MW204521"  # 2021 RAV4 2.5L
        older_vin = "2T3BFREV8FW312018"  # 2015 RAV4 2.5L

        v1 = decode_vin(sarah_vin, db=db)
        assert v1["Make"] == "Toyota"
        assert v1["Model"] == "RAV4"
        assert v1["ModelYear"] == 2021

        p_2021 = fit_part(sarah_vin, "water pump", db=db)
        p_2015 = fit_part(older_vin, "water pump", db=db)

        assert p_2021 == "TOY-WP-2021"
        assert p_2015 == "TOY-WP-2015"
        assert p_2021 != p_2015


def test_check_stock_partial_availability():
    with SessionLocal() as db:
        res = check_stock(1, ["TOY-WP-2021", "TOY-BP-2021", "TOY-BR-2021"], db=db)
        assert res["missing"] == ["TOY-WP-2021"]
        assert set(res["held"]) == {"TOY-BP-2021", "TOY-BR-2021"}


def test_note_reader_variants():
    with SessionLocal() as db:
        # 1. Ravi's exact note
        r1 = read_note("Water pump leaking, needs replacing.", db=db)
        assert r1["part_category"] == "water pump"

        # 2. Misspelt note
        r2 = read_note("watr pump leakng", db=db)
        assert r2["part_category"] == "water pump"

        # 3. AI switched off (LLM_ENABLED=False)
        settings.LLM_ENABLED = False
        r3 = read_note("Front pads squealing badly", db=db)
        assert r3["part_category"] == "brake pads"
        assert r3["read_by"] == "keywords"

        # 4. Unrecognisable note
        r4 = read_note("Customer heard a strange rattle in the glovebox", db=db)
        assert r4["part_category"] is None
        assert r4["read_by"] == "unrecognized"


def test_api_notes_stalls_and_night_check():
    with TestClient(app) as client:
        # Post Ravi's note for RO #4521
        resp = client.post(
            "/notes",
            json={
                "ro_id": 4521,
                "note": "Water pump leaking, needs replacing.",
                "flagged_at": "10:18 AM",
            },
        )
        assert resp.status_code == 200
        stall = resp.json()
        assert stall["ro_id"] == 4521
        assert stall["bay"] == "Bay 3"
        assert stall["missing"] == ["TOY-WP-2021"]
        assert set(stall["held"]) == {"TOY-BP-2021", "TOY-BR-2021"}
        assert stall["flagged_at"] == "10:18 AM"

        # Post unrecognisable note on RO #4522
        resp_unrec = client.post(
            "/notes",
            json={
                "ro_id": 4522,
                "note": "Weird noise near the glovebox",
            },
        )
        assert resp_unrec.status_code == 200
        unrec_stall = resp_unrec.json()
        assert unrec_stall["needs_human_check"] is True
        assert any(p["status"] == "needs a person to check" for p in unrec_stall["parts_detail"])

        # Run night-before check for tomorrow
        tomorrow = (date.today() + timedelta(days=1)).isoformat()
        resp_night = client.post("/checks/night", json={"date": tomorrow})
        assert resp_night.status_code == 200
        night_data = resp_night.json()
        assert night_data["warnings_count"] >= 2

        # GET /stalls returns both open stalls and night warnings
        resp_stalls = client.get("/stalls")
        assert resp_stalls.status_code == 200
        stalls_data = resp_stalls.json()
        assert len(stalls_data["stalls"]) == 2
        assert len(stalls_data["night_warnings"]) >= 2
