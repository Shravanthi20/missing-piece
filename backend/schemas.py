from datetime import date as date_type, datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class NoteIn(BaseModel):
    ro_id: int
    note: str
    flagged_at: Optional[str] = None
    booked: bool = False  # from the check before a booked job, not a technician's report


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
    notes: List[dict[str, Any]] = Field(default_factory=list)  # every note on the job, oldest first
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
    started_at: Optional[datetime] = None  # on the shop clock: when the bay started waiting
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
    status: str  # "blocked" | "waiting" (part approved, on its way) | "working" | "booked" | "free"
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
    shop_now: Optional[datetime] = None  # the shop's clock (a demo started off-hours runs on 10:15 AM time)
    shop_clock_shifted: bool = False
    shop_offset_seconds: float = 0.0  # shop time minus real time
    shop_clock_paused: bool = False  # held by the guided walkthrough: moves only when a step moves it
    demo_epoch: str = ""  # changes on every demo reset: open screens reload when they see a new one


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
    # Extra detail for Screen 2 (Found) and the approval gate; the fields above are the contract.
    source_type: str = ""  # "sister_store" | "supplier"
    source_id: Optional[int] = None
    part_name: str = ""
    original_part_no: str = ""
    is_alternative: bool = False
    part_cost: float = 0.0
    delivery_cost: float = 0.0
    arrives_at: Optional[datetime] = None
    total_known: bool = True
    distance_km: Optional[float] = None
    available_qty: Optional[int] = None
    order_key: str = ""
    # A sister store's own risk of running short if it lends this one (lend_risk/model.py)
    lend_risk: Optional[Dict[str, Any]] = None
    # A supplier's own record (source/reliability.py): its quoted time, the buffer added, damaged or wrong deliveries
    quoted_eta_hours: Optional[float] = None
    reliability: Optional[Dict[str, Any]] = None
    reliability_note: str = ""
    risk_cost: float = 0.0
    # Express delivery for a fee, offered only when it pays for itself (source/options.py _worth_rushing)
    rush: bool = False
    rush_fee: Optional[float] = None
    rush_note: str = ""
    # The day re-planned as if this source were chosen ({missed, not_ready, late_minutes, pickup_at, ...});
    # #1 is the source whose day misses the fewest promises (source/why_not.py rank_by_day). None: can't be worked out.
    day: Optional[Dict[str, Any]] = None


class PartOptionsOut(BaseModel):
    """Ranked options for one missing part."""
    part_no: str
    part_name: str = ""
    category: str = ""
    options: List[OptionOut] = Field(default_factory=list)
    explanation_by: str = "template"  # "AI" | "template"
    empty_reason: Optional[str] = None  # set when no source has the part


class PlanOptionsOut(BaseModel):
    """GET /stalls/{id}/options. `options` is the primary missing part's ranked list."""
    plan_id: Optional[int] = None
    plan_status: str = "proposed"
    stall_id: int
    ro_id: int
    bay: str = ""
    store_id: int = 0
    store_name: str = ""
    vehicle_label: str = ""
    customer_name: str = ""
    promised_at: Optional[datetime] = None
    flagged_at: str = ""
    reference_time: Optional[datetime] = None
    idle_cost_per_hour: float = 125.0
    loaner_cost: float = 50.0
    options: List[OptionOut] = Field(default_factory=list)
    parts: List[PartOptionsOut] = Field(default_factory=list)
    chosen: List[dict[str, Any]] = Field(default_factory=list)
    pickup_at: Optional[datetime] = None  # set once the approval has re-planned the bays
    no_source: Optional[dict[str, Any]] = None  # some part has no source at all: the manager's choices


class ApprovePlanIn(BaseModel):
    manager_id: str = "Service manager"
    # The option the manager picked for the primary part (default: rank 1).
    option: Optional[dict[str, Any]] = None
    # Or one pick per missing part; any part left out gets its rank-1 option.
    options: Optional[List[dict[str, Any]]] = None


class ReservationOut(BaseModel):
    order_key: str
    part_no: str
    source: str
    status: str
    fell_back_from: Optional[str] = None  # set when the chosen source ran out and the next option was used


class ApproveOut(BaseModel):
    plan_id: int
    status: str
    approved_by: str
    already_approved: bool = False
    reservations: List[ReservationOut] = Field(default_factory=list)
    chosen: List[dict[str, Any]] = Field(default_factory=list)
    pending_steps: List[str] = Field(default_factory=list)
    replanned: bool = False
    pickup_at: Optional[datetime] = None  # the car's new pickup time from the re-plan
    changes: List[str] = Field(default_factory=list)
    # The text to the customer, drafted after the approval commits. Nothing is sent until the
    # manager reads it and presses Send (POST /messages).
    draft_text: Optional[str] = None
    drafted_by: Optional[str] = None  # "AI" or "template"
    # The car doesn't fit today: no text was sent; the manager chooses overtime or tomorrow first.
    decision_needed: bool = False
    held_reason: Optional[str] = None
    knock_on: List[str] = Field(default_factory=list)  # other customers this approval moved
    # New work: the parts are held (not shipped or ordered) until the customer approves it
    waiting_for_customer: bool = False


class OnTheWayOut(BaseModel):
    """GET /sourcing: an approved stall whose part is on its way."""
    stall: StallOut
    plan_id: Optional[int] = None
    approved_by: str = ""
    approved_at: Optional[str] = None
    arrives_at: Optional[datetime] = None  # when the last chosen part arrives; None if any time is unconfirmed
    pickup_at: Optional[datetime] = None  # the car's pickup time in the live bay plan
    chosen: List[dict[str, Any]] = Field(default_factory=list)
    held: bool = False  # new work held for the customer's answer: not shipped or ordered yet
