import os
import sys
from datetime import timedelta

# Ensure backend/ is on sys.path and use an isolated SQLite test DB
BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

os.environ["DATABASE_URL"] = "sqlite:///./test_spot.db"
os.environ["LLM_ENABLED"] = "false"

import pytest
from fastapi.testclient import TestClient

import clock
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
        tomorrow = (clock._real_now().date() + timedelta(days=1)).isoformat()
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


def test_ai_timeout_falls_back_to_keywords(monkeypatch):
    """A slow AI must not hold the request: after the timeout the keyword rules answer."""
    import time as _time

    import spot.note_reader as nr

    def slow_gemini(note, db):
        _time.sleep(2.0)
        return {"part_category": "battery", "confidence": 0.99, "read_by": "AI"}

    monkeypatch.setattr(settings, "LLM_ENABLED", True)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(settings, "LLM_TIMEOUT_SECONDS", 0.3)
    monkeypatch.setattr(nr, "_call_gemini", slow_gemini)

    started = _time.perf_counter()
    res = read_note("Water pump leaking, needs replacing.")
    elapsed = _time.perf_counter() - started

    assert elapsed < 1.0
    assert res["part_category"] == "water pump"
    assert res["read_by"] == "keywords"
    assert "longer than" in res["fallback_reason"]


def test_ai_low_confidence_and_error_fall_back(monkeypatch):
    import spot.note_reader as nr

    monkeypatch.setattr(settings, "LLM_ENABLED", True)
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-key")

    monkeypatch.setattr(
        nr, "_call_gemini", lambda note, db: {"part_category": "battery", "confidence": 0.4, "read_by": "AI"}
    )
    low = read_note("pads squealing")
    assert low["read_by"] == "keywords" and low["part_category"] == "brake pads"

    def boom(note, db):
        raise RuntimeError("AI down")

    monkeypatch.setattr(nr, "_call_gemini", boom)
    err = read_note("pads squealing")
    assert err["read_by"] == "keywords" and "RuntimeError" in err["fallback_reason"]

    monkeypatch.setattr(
        nr, "_call_gemini", lambda note, db: {"part_category": "Water Pump", "confidence": 0.93, "read_by": "AI"}
    )
    ok = read_note("coolant all over the floor under the engine")
    assert ok["read_by"] == "AI" and ok["part_category"] == "water pump"


def test_repost_updates_the_same_stall_and_tags_sources():
    with TestClient(app) as client:
        first = client.post("/notes", json={"ro_id": 4521, "note": "watr pump leakng"}).json()
        second = client.post("/notes", json={"ro_id": 4521, "note": "Water pump leaking, needs replacing."}).json()
        assert first["id"] == second["id"]
        assert second["processing_ms"] is not None
        assert second["note_category"] == "water pump"

        detail = {p["part_no"]: p for p in second["parts_detail"]}
        assert detail["TOY-WP-2021"]["source"] == "Tech note"
        assert detail["TOY-WP-2021"]["status"] == "0 in stock"
        assert detail["TOY-BP-2021"]["status"] == "In stock · held"
        assert detail["TOY-BP-2021"]["available_qty"] == 4
        assert second["parts_detail"][0]["part_no"] == "TOY-WP-2021"

        stalls = client.get("/stalls").json()["stalls"]
        assert len(stalls) == 1


def test_unknown_ro_and_empty_note():
    with TestClient(app) as client:
        assert client.post("/notes", json={"ro_id": 9999, "note": "water pump"}).status_code == 404
        assert client.post("/notes", json={"ro_id": 4521, "note": "   "}).status_code == 422


def test_unknown_vin_offline_needs_a_person(monkeypatch):
    """A VIN we can't decode (no internet / bad VIN) must not crash: a person checks it."""
    import spot.vin as vin_mod

    def no_network(*args, **kwargs):
        raise OSError("offline")

    monkeypatch.setattr(vin_mod.httpx, "Client", no_network)
    # Demo VINs are cached in the vehicles table, so they still fit offline
    assert fit_part("2T3F1RFV5MW204521", "water pump") == "TOY-WP-2021"
    assert fit_part("1HGBH41JXMN109186", "water pump") is None


def test_board_dismiss_and_system_toggle():
    with TestClient(app) as client:
        board = client.get("/board", params={"store_id": 1}).json()
        assert board["store_name"].startswith("Store A")
        assert len(board["bays"]) == 4
        bay3 = next(b for b in board["bays"] if b["bay"] == "Bay 3")
        assert bay3["status"] == "working" and bay3["ro_id"] == 4521

        stall = client.post("/notes", json={"ro_id": 4521, "note": "Water pump leaking"}).json()
        bay3 = next(b for b in client.get("/board").json()["bays"] if b["bay"] == "Bay 3")
        assert bay3["status"] == "blocked" and bay3["stall_id"] == stall["id"]

        ros = client.get("/repair-orders", params={"store_id": 1}).json()
        assert any(r["id"] == 4521 and r["customer_name"] == "Sarah" for r in ros)

        assert client.post(f"/stalls/{stall['id']}/dismiss").json()["status"] == "dismissed"
        assert client.get("/stalls").json()["stalls"] == []

        status = client.post("/system/llm", json={"enabled": False}).json()
        assert status["llm_enabled"] is False and status["llm_provider"] is None
        assert client.get("/system/status").json()["database"] == "sqlite"
