from typing import Any, Dict, Optional
import httpx
from sqlalchemy.orm import Session

from database import SessionLocal
from models import Part, Vehicle

NHTSA_URL = "https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVinValues/{vin}?format=json"


def _normalize_engine(displacement_l: str) -> str:
    val = (displacement_l or "").strip()
    if not val:
        return ""
    if not val.upper().endswith("L"):
        try:
            num = round(float(val), 1)
            return f"{num}L"
        except ValueError:
            return val
    return val


def decode_vin(vin: str, db: Optional[Session] = None) -> Dict[str, Any]:
    """
    Decode a VIN using the local vehicles cache first, falling back to NHTSA's
    free VIN decoder API, and persist newly decoded VINs in the vehicles table.
    """
    clean_vin = vin.strip().upper()
    own_session = db is None
    session = db or SessionLocal()
    try:
        cached = session.query(Vehicle).filter(Vehicle.vin == clean_vin).first()
        if cached:
            return {
                "vin": cached.vin,
                "Make": cached.make,
                "Model": cached.model,
                "ModelYear": cached.year,
                "DisplacementL": cached.engine,
            }

        url = NHTSA_URL.format(vin=clean_vin)
        with httpx.Client(timeout=5.0) as client:
            resp = client.get(url)
            resp.raise_for_status()
            data = resp.json()

        results = data.get("Results") or []
        if not results:
            raise ValueError(f"NHTSA returned no results for VIN {clean_vin}")

        row = results[0]
        make = (row.get("Make") or "").strip().title()
        model = (row.get("Model") or "").strip()
        year_raw = (row.get("ModelYear") or "").strip()
        engine = _normalize_engine(row.get("DisplacementL") or "")

        if not make or not model or not year_raw.isdigit():
            raise ValueError(f"Incomplete VIN decode data for {clean_vin}: {row}")

        year = int(year_raw)
        vehicle = Vehicle(
            vin=clean_vin,
            make=make,
            model=model,
            year=year,
            engine=engine or "2.5L",
        )
        session.add(vehicle)
        session.commit()

        return {
            "vin": clean_vin,
            "Make": vehicle.make,
            "Model": vehicle.model,
            "ModelYear": vehicle.year,
            "DisplacementL": vehicle.engine,
        }
    finally:
        if own_session:
            session.close()


def fit_part(vin: str, category: str, db: Optional[Session] = None) -> Optional[str]:
    """
    Find the part_no whose make, model, year range, and engine match the car's VIN.
    """
    own_session = db is None
    session = db or SessionLocal()
    try:
        try:
            vehicle = decode_vin(vin, db=session)
        except Exception:  # noqa: BLE001 - offline or bad VIN: no fit, a person checks
            session.rollback()
            return None
        make = vehicle["Make"]
        model = vehicle["Model"]
        year = int(vehicle["ModelYear"])
        engine = vehicle["DisplacementL"]

        part = (
            session.query(Part)
            .filter(
                Part.category.ilike(category.strip()),
                Part.make.ilike(make),
                Part.model.ilike(model),
                Part.year_from <= year,
                Part.year_to >= year,
                Part.engine.ilike(engine),
            )
            .first()
        )
        if part:
            return part.part_no

        # Fallback match without strict engine if engine string varies slightly
        part_no_engine = (
            session.query(Part)
            .filter(
                Part.category.ilike(category.strip()),
                Part.make.ilike(make),
                Part.model.ilike(model),
                Part.year_from <= year,
                Part.year_to >= year,
            )
            .first()
        )
        return part_no_engine.part_no if part_no_engine else None
    finally:
        if own_session:
            session.close()
