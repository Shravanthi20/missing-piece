from datetime import date as date_type, datetime
from typing import Any, List, Optional
from pydantic import BaseModel, Field


class NoteIn(BaseModel):
    ro_id: int
    note: str
    flagged_at: Optional[str] = None


class PartStatusItem(BaseModel):
    part_no: str
    category: str
    name: str
    status: str  # "0 in stock" | "In stock · held" | "needs a person to check"
    available_qty: int = 0


class StallOut(BaseModel):
    """Hand-over object from Phase 1 (Spot) to Phase 2 (Source) and Screen 1 (Stuck)."""
    id: int
    ro_id: int
    bay: str
    vin: str
    vehicle_label: str = ""
    tech_name: str = ""
    note: str = ""
    missing: List[str] = Field(default_factory=list)
    held: List[str] = Field(default_factory=list)
    parts_detail: List[PartStatusItem] = Field(default_factory=list)
    read_by: str = "AI"
    confidence: Optional[float] = None
    needs_human_check: bool = False
    flagged_at: str = ""
    status: str = "open"
    created_at: Optional[datetime] = None


class NightWarningOut(BaseModel):
    id: int
    check_date: date_type
    ro_id: int
    vin: str
    vehicle_label: str = ""
    bay: str = ""
    job_type: str
    missing_parts: List[str] = Field(default_factory=list)
    held_parts: List[str] = Field(default_factory=list)
    missing_detail: List[PartStatusItem] = Field(default_factory=list)


class StallsResponse(BaseModel):
    stalls: List[StallOut]
    night_warnings: List[NightWarningOut]


class NightCheckIn(BaseModel):
    date: Optional[date_type] = None


class NightCheckOut(BaseModel):
    check_date: date_type
    warnings_count: int
    warnings: List[NightWarningOut]


class OptionOut(BaseModel):
    """Shared contract for Phase 2 (Source) -> Phase 3 & 4."""
    rank: int
    source: str
    part_no: str
    part_and_delivery: float
    eta_hours: Optional[float] = None
    idle_bay_cost: float
    wait_cost: float
    total: float
    reason: str
    flags: List[str] = Field(default_factory=list)


class ApprovePlanIn(BaseModel):
    manager_id: str = "manager-1"
    option: Optional[dict[str, Any]] = None
