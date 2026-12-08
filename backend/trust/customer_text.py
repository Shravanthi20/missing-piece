"""
The text to the customer about a new pickup time.

The language model drafts it from the facts (old and new pickup time, the part, the car).
It is used only if it keeps every time exactly as given, mentions the new time and asks the
customer to approve (the closing CONSENT line); otherwise, or with the AI off, a fixed template is used.
"""
import re
from datetime import datetime
from typing import Optional, Tuple

from llm import call_llm

MAX_WORDS = 60
# The closing line of a text that needs the customer's OK; the link to the app is added when it is sent
CONSENT = "Tap the link to approve, or choose Not now."
TIME_RE = re.compile(r"\b(\d{1,2}:\d{2})\s?([AaPp])\.?[Mm]\.?")


def _fmt(dt: datetime) -> str:
    return dt.strftime("%I:%M %p").lstrip("0")


def template_text(customer: str, vehicle: str, part: str, pickup: datetime, promised: datetime) -> str:
    late = pickup > promised
    return (
        f"Hi {customer}, while working on your {vehicle} we found it also needs a new {part}. "
        f"We can have one here today, and your car will be ready at {_fmt(pickup)}"
        + (f" instead of {_fmt(promised)}. Sorry for the delay" if late else "")
        + f". {CONSENT}"
    )


def on_time_text(customer: str, vehicle: str, part: str, arrival: Optional[datetime], pickup: datetime) -> str:
    """Sent by the agent after it approves a fix alone: what is happening, and that nothing changes."""
    arrives = f", arriving about {_fmt(arrival)}" if arrival else ""
    return (f"Hi {customer}, an update on your {vehicle}: we're bringing in the {part}{arrives}. "
            f"Your car will be ready at {_fmt(pickup)}, on time.")


def tomorrow_text(customer: str, vehicle: str, part: str, ready: datetime) -> str:
    """The text after the manager books the work for tomorrow. Only the facts the customer needs."""
    return (
        f"Hi {customer}, while working on your {vehicle} we found it also needs a new {part}. We've ordered it, "
        f"and your car will be ready tomorrow at {_fmt(ready)}. We're sorry for the delay. "
        f"{CONSENT}"
    )


def draft_tomorrow(entry: dict, ready: datetime) -> Tuple[str, str]:
    return tomorrow_text(entry["customer"], entry.get("vehicle") or "car", first_name_part(entry.get("extra")), ready), "template"


def not_today_text(customer: str, vehicle: str, part: str) -> str:
    return (
        f"Hi {customer}, while working on your {vehicle} we found it also needs a new {part}. We've ordered it, "
        f"but your car won't be ready today. We'll call you first thing tomorrow with a pickup time, and we're sorry "
        f"for the delay. {CONSENT}"
    )


def _times_in(text: str) -> set:
    return {f"{h} {ap.upper()}M" for h, ap in TIME_RE.findall(text)}


def text_ok(text: str, pickup: datetime, promised: datetime) -> bool:
    if not text or len(text.split()) > MAX_WORDS or not text.rstrip().endswith(CONSENT):
        return False
    allowed = {_fmt(pickup), _fmt(promised)}
    found = _times_in(text)
    return _fmt(pickup) in found and found <= allowed


def draft_text(
    customer: str, vehicle: str, part: str, pickup: datetime, promised: datetime
) -> Tuple[str, str]:
    """Return (text, "AI" | "template")."""
    late = pickup > promised
    prompt = (
        "Write one short, warm text message (at most 45 words) from a car dealership's service desk. "
        f"Customer: {customer}. Car: {vehicle}. During a booked repair the technician found the car also needs "
        f"a new {part}; we can have the part here today (it is set aside, not yet sent, until the customer agrees; do not say it is on its way or ordered). New pickup time if she agrees: {_fmt(pickup)}. "
        + (f"Originally promised: {_fmt(promised)}; apologise briefly for the delay. " if late else "It is still on time. ")
        + f"Write the times exactly as given. End with exactly: {CONSENT} No emojis, no sign-off."
    )
    text = call_llm(prompt)
    if text:
        text = text.strip().strip('"').strip()
        if text_ok(text, pickup, promised):
            return text, "AI"
    return template_text(customer, vehicle, part, pickup, promised), "template"


def ready_text(customer: str, vehicle: str) -> str:
    """The work is finished: the car can be picked up."""
    return f"Hi {customer}, your {vehicle} is ready. You can pick it up now."


def waiting_for_part_text(customer: str, vehicle: str, part: str) -> str:
    """Today's work is finished, but the car stays (as she asked) until a part is here and fitted."""
    return (f"Hi {customer}, today's work on your {vehicle} is done. It stays with us until the {part} is fitted, "
            "as you asked, and we'll update you every day.")


def update_text(customer: str, vehicle: str, pickup: datetime, told: str) -> str:
    """
    A later text, when the customer was already told a time: only what changed. The part was
    already explained and agreed, so it isn't announced again and no OK is asked for.
    """
    new = _fmt(pickup)
    told_dt = None
    try:
        told_dt = datetime.strptime(told, "%I:%M %p").replace(year=pickup.year, month=pickup.month, day=pickup.day)
    except ValueError:  # "tomorrow 10:00 AM": moving to today is always sooner
        pass
    sooner = told_dt is not None and pickup < told_dt or told.startswith("tomorrow")
    if sooner:
        return f"Hi {customer}, good news about your {vehicle}: it will now be ready at {new}, earlier than the {told} we gave you."
    return f"Hi {customer}, an update on your {vehicle}: it will now be ready at {new}, not {told}. Sorry for the extra wait."


def declined_text(customer: str, what: str, job: str, pickup: datetime, told: str) -> str:
    """Earlier only because a found repair was turned down: plain, not "good news"."""
    return (f"Hi {customer}, thanks for letting us know. Without the {what}, your {job} is done at {_fmt(pickup)}, "
            f"earlier than the {told} we gave you.")


def is_update(told: Optional[dict], pickup: datetime) -> bool:
    """The customer was already told a real time, and it is a different one."""
    t = (told or {}).get("told")
    return bool(t) and t != "not today" and t != _fmt(pickup)


def first_name_part(extra) -> str:
    return (extra[0] if extra else "part") if isinstance(extra, list) else (extra or "part")


def draft_for_job(job: dict, told: Optional[dict] = None) -> Tuple[str, str]:
    """
    Draft from a job in the live plan (see replan.service). `told` is what the customer was last
    texted (replan.service.told_pickup); if that was a different time, the text is a short update.
    """
    pickup = datetime.fromisoformat(job["pickup_at"])
    told = told if told is not None else job.get("told")
    if is_update(told, pickup):
        return update_text(job["customer"], job.get("vehicle") or "car", pickup, told["told"]), "template"
    return draft_text(
        job["customer"],
        job.get("vehicle") or "car",
        first_name_part(job.get("extra")),
        datetime.fromisoformat(job["pickup_at"]),
        datetime.fromisoformat(job["promised_at"]),
    )


def unscheduled_entry(schedule: dict, ro_id: int) -> Optional[dict]:
    return next((u for u in schedule.get("unscheduled", []) if u["ro_id"] == ro_id), None)


def draft_not_today(entry: dict) -> Tuple[str, str]:
    return not_today_text(entry["customer"], entry.get("vehicle") or "car", first_name_part(entry.get("extra"))), "template"


def pickup_job(schedule: dict, ro_id: int) -> Optional[dict]:
    """The job in the plan that sets this repair order's pickup time (its last job)."""
    jobs = [j for j in schedule.get("jobs", []) if j["ro_id"] == ro_id and j.get("pickup_at")]
    return max(jobs, key=lambda j: j["pickup_at"]) if jobs else None
