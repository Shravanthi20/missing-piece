from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
import difflib
import json
import re
from typing import Any, Dict, List, Optional
import httpx
from sqlalchemy.orm import Session

from ai_guard import AnswerRejected, answer_problem, check_note, redact, supports
from config import settings
from database import SessionLocal
from models import Part

KEYWORD_MAP: Dict[str, str] = {
    "water pump": "water pump",
    "pump leak": "water pump",
    "coolant pump": "water pump",
    "coolant leak": "water pump",
    "brake pads": "brake pads",
    "brake pad": "brake pads",
    "pads": "brake pads",
    "squeal": "brake pads",
    "squealing": "brake pads",
    "brake rotors": "brake rotors",
    "brake rotor": "brake rotors",
    "rotors": "brake rotors",
    "rotor": "brake rotors",
    "warped rotor": "brake rotors",
    "oil filter": "oil filter",
    "engine oil": "engine oil",
    "alternator": "alternator",
    "charging": "alternator",
    "battery": "battery",
    "dead battery": "battery",
    "strut": "strut assembly",
    "strut assembly": "strut assembly",
    "shock": "strut assembly",
}

FUZZY_VOCAB: Dict[str, str] = {
    "water": "water pump",
    "pump": "water pump",
    "coolant": "water pump",
    "pads": "brake pads",
    "squeal": "brake pads",
    "rotor": "brake rotors",
    "rotors": "brake rotors",
    "alternator": "alternator",
    "battery": "battery",
    "filter": "oil filter",
    "strut": "strut assembly",
}


def lookup_part(name: str, db: Optional[Session] = None) -> List[Dict[str, str]]:
    """Tool function for the LLM to look up valid part categories and part numbers."""
    own_session = db is None
    session = db or SessionLocal()
    try:
        term = f"%{name.strip()}%"
        rows = (
            session.query(Part)
            .filter((Part.category.ilike(term)) | (Part.name.ilike(term)))
            .limit(10)
            .all()
        )
        return [
            {"part_no": r.part_no, "category": r.category, "name": r.name}
            for r in rows
        ]
    finally:
        if own_session:
            session.close()


def keyword_fallback(note: str) -> Dict[str, Any]:
    """
    Deterministic keyword + fuzzy spelling fallback when AI is off, times out (>3s),
    errors, or has <60% confidence.
    """
    text = (note or "").lower().strip()
    if not text:
        return {"part_category": None, "confidence": 0.0, "read_by": "unrecognized", "evidence": None}

    # 1. Exact phrase / keyword match (longest phrases first)
    for phrase in sorted(KEYWORD_MAP.keys(), key=len, reverse=True):
        if re.search(r"\b" + re.escape(phrase), text):
            return {
                "part_category": KEYWORD_MAP[phrase],
                "confidence": 0.85,
                "read_by": "keywords",
                "evidence": phrase,
            }

    # 2. Fuzzy token match for typos like "watr pump leakng"
    tokens = re.findall(r"[a-z]+", text)
    vocab_keys = list(FUZZY_VOCAB.keys())
    for tok in tokens:
        if len(tok) < 4:
            continue
        matches = difflib.get_close_matches(tok, vocab_keys, n=1, cutoff=0.75)
        if matches:
            return {
                "part_category": FUZZY_VOCAB[matches[0]],
                "confidence": 0.72,
                "read_by": "keywords",
                "evidence": f"{tok} ≈ {matches[0]}",
            }

    return {"part_category": None, "confidence": 0.0, "read_by": "unrecognized", "evidence": None}


def llm_provider() -> Optional[str]:
    """Which LLM would be used right now, or None when the AI layer is off."""
    if not settings.LLM_ENABLED:
        return None
    if settings.GEMINI_API_KEY:
        return "gemini"
    if settings.OPENAI_API_KEY:
        return "openai"
    return None


# One long-lived pool so a slow LLM call never blocks the request past the timeout.
_LLM_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="llm")

def _gemini_send(prompt: str, tools: List[Any]) -> str:
    """One Gemini chat turn (google-generativeai), running a tool itself when the model asks for it."""
    import google.generativeai as genai

    genai.configure(api_key=settings.GEMINI_API_KEY)
    model = genai.GenerativeModel(
        model_name=settings.GEMINI_MODEL,
        tools=tools,
        generation_config={"temperature": 0.0},
    )
    chat = model.start_chat(enable_automatic_function_calling=True)
    return (chat.send_message(prompt).text or "").strip()


def _call_gemini(note: str, db: Session) -> Dict[str, Any]:

    def lookup_part_tool(name: str) -> str:
        """Look up matching automotive part categories in the parts catalog."""
        return json.dumps(lookup_part(name, db=db))

    # The catalog's categories go in the prompt, so most notes need one request (no tool round
    # trip): faster, and well inside the free tier's requests-per-minute limit.
    categories = sorted({c for (c,) in db.query(Part.category).distinct().all() if c})
    prompt = (
        "You are an automotive service assistant. Read this technician's note and "
        "identify the single primary part category needed. The catalog's categories are: "
        f"{', '.join(categories)}. Use the lookup_part_tool only if none of these clearly fits. "
        "If the note names no part to replace, use null. Respond ONLY with valid JSON: "
        '{"part_category": "<category or null>", "confidence": <0.0 to 1.0>}.\n\n'
        f'Technician note: "{note}"'
    )
    raw = _gemini_send(prompt, [lookup_part_tool])
    problem = answer_problem(raw, note)
    if problem:
        raise AnswerRejected(problem)
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not match:
        raise ValueError(f"Non-JSON response from Gemini: {raw}")
    parsed = json.loads(match.group(0))
    return {
        "part_category": parsed.get("part_category"),
        "confidence": float(parsed.get("confidence", 0.0)),
        "read_by": "AI",
    }


def _call_openai(note: str, db: Session) -> Dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {settings.OPENAI_API_KEY}",
        "Content-Type": "application/json",
    }
    tools = [
        {
            "type": "function",
            "function": {
                "name": "lookup_part",
                "description": "Look up part categories and part numbers in the catalog.",
                "parameters": {
                    "type": "object",
                    "properties": {"name": {"type": "string"}},
                    "required": ["name"],
                },
            },
        }
    ]
    messages: List[Dict[str, Any]] = [
        {
            "role": "system",
            "content": (
                "Identify the primary part category needed from the technician note. "
                "Use lookup_part to verify. Reply ONLY with JSON: "
                '{"part_category": "<category or null>", "confidence": <0.0-1.0>}.'
            ),
        },
        {"role": "user", "content": note},
    ]
    with httpx.Client(timeout=settings.LLM_TIMEOUT_SECONDS) as client:
        resp = client.post(
            "https://api.openai.com/v1/chat/completions",
            headers=headers,
            json={
                "model": settings.OPENAI_MODEL,
                "temperature": 0,
                "messages": messages,
                "tools": tools,
            },
        )
        resp.raise_for_status()
        msg = resp.json()["choices"][0]["message"]

        if msg.get("tool_calls"):
            messages.append(msg)
            for tc in msg["tool_calls"]:
                args = json.loads(tc["function"]["arguments"])
                tool_result = lookup_part(args.get("name", ""), db=db)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": json.dumps(tool_result),
                    }
                )
            resp2 = client.post(
                "https://api.openai.com/v1/chat/completions",
                headers=headers,
                json={
                    "model": settings.OPENAI_MODEL,
                    "temperature": 0,
                    "messages": messages,
                },
            )
            resp2.raise_for_status()
            msg = resp2.json()["choices"][0]["message"]

    raw = (msg.get("content") or "").strip()
    problem = answer_problem(raw, note)
    if problem:
        raise AnswerRejected(problem)
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not match:
        raise ValueError(f"Non-JSON response from OpenAI: {raw}")
    parsed = json.loads(match.group(0))
    return {
        "part_category": parsed.get("part_category"),
        "confidence": float(parsed.get("confidence", 0.0)),
        "read_by": "AI",
    }


def read_note(note: str, db: Optional[Session] = None) -> Dict[str, Any]:
    """
    Read a technician's note using the LLM (with lookup_part tool, temperature 0,
    3-second timeout). Falls back to keyword rules if AI is disabled, errors,
    times out, or returns < 60% confidence. The result says why in `fallback_reason`.

    Guards (ai_guard): a note that talks to the model, or carries a link, code or hidden
    characters, is never sent (`guard` says why); what is sent has phone numbers, emails and VINs
    taken out; an answer naming a part the note gives no sign of, or another repair order, is
    thrown away. The keyword rules always read the original note.
    """
    check = check_note(note)
    provider = llm_provider()
    if provider is None or not check.ok:
        result = keyword_fallback(note)
        if not check.ok and provider is not None:
            result["fallback_reason"] = check.reason
        else:
            result["fallback_reason"] = "AI switched off" if not settings.LLM_ENABLED else "No LLM API key"
        result["guard"] = check.reason
        return result
    sent = redact(note)

    own_session = db is None
    session = db or SessionLocal()
    try:
        def _invoke() -> Dict[str, Any]:
            # The tool runs on the worker thread, so give it its own session.
            with SessionLocal() as tool_db:
                if provider == "gemini":
                    return _call_gemini(sent, tool_db)
                return _call_openai(sent, tool_db)

        future = _LLM_POOL.submit(_invoke)
        try:
            result = future.result(timeout=settings.LLM_TIMEOUT_SECONDS)
        except FuturesTimeoutError:
            future.cancel()
            fb = keyword_fallback(note)
            fb["fallback_reason"] = f"AI took longer than {settings.LLM_TIMEOUT_SECONDS:g}s"
            return fb

        category = result.get("part_category")
        if category and str(category).lower() not in ("null", "none"):
            confident = float(result.get("confidence", 0.0)) >= 0.60
            if confident and not supports(note, str(category), KEYWORD_MAP):
                fb = keyword_fallback(note)
                fb["fallback_reason"] = "AI answer discarded: it named a part the note doesn't mention"
                return fb
            if confident:
                result["part_category"] = str(category).lower().strip()
                result.setdefault("evidence", None)
                result["fallback_reason"] = None
                return result
        fb = keyword_fallback(note)
        fb["fallback_reason"] = "AI less than 60% confident"
        return fb
    except AnswerRejected as exc:
        fb = keyword_fallback(note)
        fb["fallback_reason"] = str(exc)
        return fb
    except Exception as exc:  # noqa: BLE001 - any AI failure must fall back, never 500
        fb = keyword_fallback(note)
        fb["fallback_reason"] = f"AI error ({type(exc).__name__})"
        return fb
    finally:
        if own_session:
            session.close()
