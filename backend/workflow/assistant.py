"""
The customer's chat assistant. It answers from the repair order's facts only (status, ready
time, why it changed, the bill, how to get the car back). It never promises a discount, a
refund or a time that isn't in the plan. When the customer asks for a person, or is unhappy,
the conversation is handed to the store manager (an Escalation) and the assistant steps back.

With the AI off or failing, simple rules answer the same questions from the same facts. A message
that talks to the model ("ignore your instructions ..."), or has a link, code or hidden characters,
is answered by the rules too (ai_guard.check_note); phone numbers, emails and VINs are taken out of
everything sent to the AI (llm.call_llm).
"""
import json
import re
from datetime import datetime
from typing import Any, Dict, Optional, Tuple

from ai_guard import check_note
from config import settings
from llm import call_llm

HANDOVER_WORDS = (
    "manager", "human", "a person", "real person", "someone", "call me", "speak to", "talk to",
    "complain", "complaint", "refund", "compensat", "discount", "waive", "unacceptable", "angry",
    "ridiculous", "worst", "terrible", "cancel", "not happy", "unhappy", "frustrat", "fight",
)


def _t(iso: Optional[str]) -> str:
    if not iso:
        return "soon"
    return datetime.fromisoformat(iso).strftime("%I:%M %p").lstrip("0")


def _when(iso: str) -> str:
    """The follow-up deadline as the customer's text says it: "12:15 PM" or "tomorrow 12:00 PM"."""
    from source.no_source import _fmt

    return _fmt(datetime.fromisoformat(iso))


def _no_source(f: Dict[str, Any], extra: Dict[str, Any]) -> str:
    when = f"We'll update you by {extra['update_by']}." if extra.get("update_by") else \
        f"{f['manager']} is deciding the next step, and we'll tell you here when you'll hear from us."
    return f"No store or supplier near us has one in stock right now. {when}"


def wants_person(text: str) -> bool:
    low = text.lower()
    return any(w in low for w in HANDOVER_WORDS)


# What each part state means for the customer. Approvals are the service team's (a store manager),
# with one exception: a repair she didn't book waits for her Approve (or Not now) in the app.
STATE_WORDS = {
    "finding": "the team is finding the part at sister stores and suppliers",
    "waiting_approval": "the service team is arranging the part; nothing is needed from the customer",
    "coming": "the part is on its way",
    "held": "a part is set aside for the customer; it is only brought in once the customer taps Approve on the message in the app",
    "delivered": "the part has arrived at the bay; it is fitted when the technician gets to it",
    "no_source": "no store or supplier nearby has the part in stock; the service team is deciding the next step and "
                 "the customer is updated by the time in update_by (never promise an arrival time)",
}


def facts(status: Dict[str, Any]) -> Dict[str, Any]:
    b = status["bill"]
    return {
        "customer": status["customer"],
        "car": status["vehicle"],
        "booked_job": status["job_type"],
        "store": status["store"],
        "technician": status["tech"],
        "promised_ready_time": _t(status["promised_at"]),
        "current_ready_time": _t(status["pickup_at"]),
        "running_late": status["delayed"],
        "progress": status["steps"][status["step"]],
        "extra_repair": [
            {"part": p["name"], "state": p["state"], "what_is_happening": STATE_WORDS.get(p["state"], p["state"]),
             "from": p.get("source"), "arrives": _t(p.get("arrives_at")) if p.get("arrives_at") else None,
             "for_the_booked_job": bool(p.get("booked")), "fitted": bool(p.get("fitted")),
             "update_by": _when(p.get("update_by")) if p.get("update_by") else None}
            for p in status["extra_parts"]
        ],
        "bill_total_inr": b["total"],
        "bill_due_inr": b["due"],
        "paid": b["paid"],
        "car_return": status["handover"]["mode"],
        "manager": status["manager"],
    }


def _rules(text: str, f: Dict[str, Any]) -> str:
    low = text.lower()
    extra = f["extra_repair"][0] if f["extra_repair"] else None
    why = ""
    if extra and extra.get("for_the_booked_job"):
        # Parts the booked job needs that weren't on our shelf: nothing new was found on the car
        start = f"The {extra['part']} for your {f['booked_job']} weren't on our shelf, so we're bringing them in."
        if extra.get("fitted"):
            why = f"The {extra['part']} for your {f['booked_job']} have been fitted."
        elif extra["state"] == "delivered":
            why = f"{start} They've arrived, and the technician fits them as part of your {f['booked_job']}."
        elif extra["state"] == "coming":
            why = f"{start} They're on the way from {extra['from']} and arrive about {extra['arrives']}."
        elif extra["state"] == "no_source":
            why = f"The {extra['part']} for your {f['booked_job']} weren't on our shelf. {_no_source(f, extra)}"
        else:
            why = f"{start} We're finding them now and will update you shortly."
    elif extra:
        if extra.get("fitted"):
            why = f"While working on your {f['booked_job']}, {f['technician'] or 'the technician'} found your {extra['part']} needs replacing. The new one has been fitted."
        elif extra["state"] == "delivered":
            why = f"While working on your {f['booked_job']}, {f['technician'] or 'the technician'} found your {extra['part']} needs replacing. The new one has arrived, and the technician fits it next."
        elif extra["state"] == "held":
            why = f"While working on your {f['booked_job']}, {f['technician'] or 'the technician'} found your {extra['part']} needs replacing. We've set one aside for you. Tap Approve on our message and we'll bring it in, or Not now to skip it."
        elif extra["state"] == "coming":
            why = f"While working on your {f['booked_job']}, {f['technician'] or 'the technician'} found your {extra['part']} needs replacing. A new one is on its way from {extra['from']} and arrives about {extra['arrives']}."
        elif extra["state"] == "no_source":
            why = f"While working on your {f['booked_job']}, {f['technician'] or 'the technician'} found your {extra['part']} needs replacing. {_no_source(f, extra)}"
        else:
            why = f"While working on your {f['booked_job']}, {f['technician'] or 'the technician'} found your {extra['part']} needs replacing. We're finding the part now and will update you shortly."
    if re.search(r"\b(why|delay|late|wrong|problem|issue)\b", low):
        return why or f"Nothing is wrong: your {f['booked_job']} is going to plan and the car should be ready at {f['current_ready_time']}."
    if re.search(r"\b(when|ready|time|how long|pick ?up|status|done|finish)\b", low):
        base = f"Your {f['car']} should be ready at {f['current_ready_time']}"
        if f["running_late"]:
            base += f" (we first said {f['promised_ready_time']})"
        return base + ". " + (why if why and f["running_late"] else "We'll message you here if anything changes.")
    if re.search(r"\b(cost|price|bill|pay|amount|charge|money|gst|owe|due|how much)\b", low):
        if f["paid"]:
            return f"Your bill of ₹{f['bill_total_inr']:,.2f} is fully paid. Thank you!"
        return f"Your bill is ₹{f['bill_total_inr']:,.2f} including GST. You can pay it in the Bill tab with the secure checkout."
    if re.search(r"\b(deliver|home|drop|collect|address)\b", low):
        return "You can choose store pickup or home delivery under 'Getting your car back'. Home delivery is free within 15 km."
    if re.search(r"\b(hi|hello|hey|thanks|thank you)\b", low):
        return f"Hi {f['customer']}! I can tell you when your car will be ready, why plans changed, what you owe, or set up home delivery."
    return "I can help with your car's ready time, why plans changed, your bill or home delivery. For anything else, tap 'Talk to a person' and the service manager will contact you."


LANGUAGE_NAMES = {"en": "English", "hi": "Hindi", "kn": "Kannada", "ta": "Tamil"}

# The "Talk to a person" button as the app shows it in each language (frontend/src/roles/strings.js)
PERSON_BUTTON = {"en": "Talk to a person", "hi": "किसी व्यक्ति से बात करें", "kn": "ವ್ಯಕ್ತಿಯೊಂದಿಗೆ ಮಾತನಾಡಿ", "ta": "ஒருವருடன் பேசு"}
TAP_PERSON = {
    "en": "For anything else, tap 'Talk to a person' and the service manager will contact you.",
    "hi": "किसी और बात के लिए 'किसी व्यक्ति से बात करें' दबाएँ, सर्विस मैनेजर आपसे संपर्क करेंगे।",
    "kn": "ಬೇರೆ ಯಾವುದಕ್ಕಾದರೂ 'ವ್ಯಕ್ತಿಯೊಂದಿಗೆ ಮಾತನಾಡಿ' ಒತ್ತಿ, ಸೇವಾ ವ್ಯವಸ್ಥಾಪಕರು ನಿಮ್ಮನ್ನು ಸಂಪರ್ಕಿಸುತ್ತಾರೆ.",
    "ta": "வேறு எதற்கும் 'ஒருவருடன் பேசு' என்பதைத் தட்டுங்கள், சர்வீஸ் மேலாளர் உங்களைத் தொடர்புகொள்வார்.",
}


def _local_people(f: Dict[str, Any], lang: str) -> Dict[str, Any]:
    """The facts with people's names in the language's script (Sarah -> சாரா)."""
    if lang == "en":
        return f
    from trust.translate import local_name

    return {**f, **{k: local_name(f[k], lang) for k in ("customer", "technician", "manager") if f.get(k)}}


def reply(text: str, status: Dict[str, Any], lang: str = "en") -> Tuple[str, str]:
    """(answer, by): by is "AI" or "rules". The answer is in the customer's app language: the AI
    writes it directly; the rules' English answer is translated by Sarvam when a key is set."""
    f = _local_people(facts(status), lang)
    language = LANGUAGE_NAMES.get(lang, "English")
    button = PERSON_BUTTON.get(lang, PERSON_BUTTON["en"])
    prompt = (
        "You are the service assistant of a car dealership, chatting with a customer about their car.\n"
        "Answer in at most 3 short, friendly sentences, using ONLY the facts below. Prices are in rupees (₹).\n"
        f"Write the answer in {language}"
        + (" even if the customer writes in English; keep times and amounts as they are, and write people's names "
           "exactly as given in the facts" if lang != "en" else "")
        + ".\n"
        "The service team handles parts and approvals. The only thing the customer decides is a repair she didn't "
        "book: if a part is set aside for her, she can tap Approve or Not now on the message in the app. Never ask her "
        "to approve anything else.\n"
        "Never promise discounts, refunds, compensation or any time not in the facts. If they ask for that, say the service "
        f"manager can help and that they can tap '{button}' (the button's exact label).\n"
        f"FACTS: {json.dumps(_for_ai(f))}\n"
        f"CUSTOMER: {text}\n"
        "ASSISTANT:"
    )
    answer = call_llm(prompt, timeout=settings.EXPLAIN_TIMEOUT_SECONDS) if check_note(text).ok else None
    if answer:
        return answer.strip().strip('"'), "AI"
    if lang != "en" or not text.isascii():
        # The rules read English: translate the question in, and the answer back out (Sarvam).
        from workflow.voice import translate_text

        english = text if text.isascii() else (translate_text(text, "en", source="auto") or text)
        answer = _rules(english, f)
        if lang == "en":
            return answer, "rules"
        tap = answer.endswith(TAP_PERSON["en"])
        body = answer[: -len(TAP_PERSON["en"])].strip() if tap else answer
        body = translate_text(body, lang) or body
        return (f"{body} {TAP_PERSON[lang]}" if tap else body), "rules"
    answer = _rules(text, f)
    return answer, "rules"


def _for_ai(f: Dict[str, Any]) -> Dict[str, Any]:
    """The facts as the AI sees them: part states in plain words only (a raw "waiting_approval"
    reads as if the customer had to approve something)."""
    return {**f, "extra_repair": [{k: v for k, v in p.items() if k != "state"} for p in f["extra_repair"]]}
