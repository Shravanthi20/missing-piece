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
    source: str = ""  # why this part is on the stall: "Tech note" or the job type


class StallOut(BaseModel):
    """Hand-over object from Spot to Source and Screen 1 (Stuck)."""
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
    note_category: Optional[str] = None
    needs_human_check: bool = False
    flagged_at: str = ""
    status: str = "open"
    created_at: Optional[datetime] = None
    # Extra context for Screen 1 (Stuck); Source only needs the fields above.
    store_id: int = 0
    store_name: str = ""
    job_type: str = ""
    customer_name: str = ""
    promised_at: Optional[datetime] = None
    idle_cost_per_hour: float = 125.0
    # Only on the POST /notes response
    processing_ms: Optional[int] = None
    evidence: Optional[str] = None
    fallback_reason: Optional[str] = None


class BayCard(BaseModel):
    bay_id: int
    bay: str
    status: str  # "blocked" | "working" | "booked" | "free"
    ro_id: Optional[int] = None
    job_type: Optional[str] = None
    customer_name: Optional[str] = None
    vehicle_label: Optional[str] = None
    tech_name: Optional[str] = None
    promised_at: Optional[datetime] = None
    stall_id: Optional[int] = None
    queue: List[int] = Field(default_factory=list)


class BoardOut(BaseModel):
    store_id: int
    store_name: str
    bays: List[BayCard]


class RepairOrderOut(BaseModel):
    id: int
    store_id: int
    bay: str
    job_type: str
    customer_name: str
    vehicle_label: str
    vin: str
    tech_name: str
    status: str
    scheduled_date: date_type
    promised_at: datetime
    duration_minutes: int


class SystemStatus(BaseModel):
    llm_enabled: bool
    llm_provider: Optional[str]
    llm_timeout_seconds: float
    database: str
    demo_mode: bool
    idle_bay_cost_per_hour: float


class LlmToggleIn(BaseModel):
    enabled: bool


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
    """Shared contract for Source -> Re-plan & 4."""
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
