"""
Voice notes from the technician: speech in Hindi, Kannada, Tamil or English becomes a list of
parts the job needs.

1. Sarvam's speech-to-text (saaras) hears the clip twice, in parallel: once as said (the
   technician's own words, shown back to them) and once translated to English (what we read).
   The car's own part names go along as key terms, so "water pump" is heard as "water pump".
2. The English text is read for every part named in it: the AI first (it gets the car's part
   list), then keyword and spelling rules, which also know a few common words in Hindi,
   Kannada and Tamil script. Several parts in one sentence come back as several items.
   Guards (ai_guard): a transcript that talks to the model, or has a link, code or hidden
   characters, never goes to the AI (the rules read it, and `guard` says why); phone numbers,
   emails and VINs are taken out of what is sent; a part the AI names that the note gives no
   sign of, or an answer about another repair order, is dropped. The audio itself goes to
   Sarvam's speech-to-text as recorded: a recording can't be redacted.

Nothing is logged here: the technician approves the list (all at once or part by part) and the
approved parts go through POST /tech/report like a picked part.
"""
import difflib
import hashlib
import json
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

import httpx

from ai_guard import answer_problem, check_notes, supports
from config import settings
from llm import call_llm_named
from spot.note_reader import FUZZY_VOCAB, KEYWORD_MAP

SARVAM_STT_URL = "https://api.sarvam.ai/speech-to-text"
SARVAM_TRANSLATE_URL = "https://api.sarvam.ai/translate"
UI_TO_SARVAM = {"en": "en-IN", "hi": "hi-IN", "kn": "kn-IN", "ta": "ta-IN"}
LANGUAGES = {"unknown", "en-IN", "hi-IN", "kn-IN", "ta-IN"}
MAX_AUDIO_BYTES = 3_000_000  # ~30 s of compressed speech is far smaller; Sarvam's REST limit is 30 s

# The words technicians actually say, in the script Sarvam writes them in when it transcribes
# (most part names are English loan words). Used when the English translation is missing.
NATIVE_WORDS: Dict[str, str] = {
    # Hindi
    "वाटर पंप": "water pump", "पानी का पंप": "water pump", "पानी पंप": "water pump", "कूलेंट": "water pump",
    "ब्रेक पैड": "brake pads", "ब्रेक पैड्स": "brake pads", "रोटर": "brake rotors", "ब्रेक डिस्क": "brake rotors",
    "ऑयल फिल्टर": "oil filter", "तेल फिल्टर": "oil filter", "इंजन ऑयल": "engine oil", "इंजन तेल": "engine oil",
    "अल्टरनेटर": "alternator", "बैटरी": "battery", "स्ट्रट": "strut assembly", "शॉक": "strut assembly",
    # Kannada
    "ವಾಟರ್ ಪಂಪ್": "water pump", "ನೀರಿನ ಪಂಪ್": "water pump", "ಬ್ರೇಕ್ ಪ್ಯಾಡ್": "brake pads", "ರೋಟರ್": "brake rotors",
    "ಆಯಿಲ್ ಫಿಲ್ಟರ್": "oil filter", "ಎಂಜಿನ್ ಆಯಿಲ್": "engine oil", "ಆಲ್ಟರ್ನೇಟರ್": "alternator", "ಬ್ಯಾಟರಿ": "battery",
    "ಸ್ಟ್ರಟ್": "strut assembly", "ಶಾಕ್": "strut assembly",
    # Tamil
    "வாட்டர் பம்ப்": "water pump", "தண்ணீர் பம்ப்": "water pump", "பிரேக் பேட்": "brake pads", "ரோட்டர்": "brake rotors",
    "ஆயில் ஃபில்டர்": "oil filter", "ஆயில் பில்டர்": "oil filter", "என்ஜின் ஆயில்": "engine oil",
    "ஆல்டர்னேட்டர்": "alternator", "பேட்டரி": "battery", "ஸ்ட்ரட்": "strut assembly", "ஷாக்": "strut assembly",
}

# Words that sound like a part but here mean the opposite ("the battery is fine").
NEGATIONS = ("fine", "okay", "ok", "good", "no need", "not needed", "doesn't need", "does not need", "don't need")


class VoiceError(Exception):
    """Speech couldn't be turned into text; the message is safe to show the technician."""


# ------------------------------------------------------------------ speech to text

def sarvam_ready() -> bool:
    return bool(settings.SARVAM_API_KEY)


def _stt(audio: bytes, mime: str, mode: str, language: str, keyterms: List[str]) -> Dict[str, Any]:
    import sarvam_cache

    k = sarvam_cache.key(SARVAM_STT_URL, settings.SARVAM_STT_MODEL, mode, language, keyterms[:50], mime.split(";")[0],
                         hashlib.sha256(audio).hexdigest())
    # The same clip read before (the walkthrough's voice note): no credit spent
    return sarvam_cache.fetch("speech_to_text", k, lambda: _stt_call(audio, mime, mode, language, keyterms))


def _stt_call(audio: bytes, mime: str, mode: str, language: str, keyterms: List[str]) -> Dict[str, Any]:
    data = {"model": settings.SARVAM_STT_MODEL, "mode": mode, "language_code": language}
    if keyterms:
        data["keyterms"] = json.dumps(keyterms[:50])
    files = {"file": ("note." + ("webm" if "webm" in mime else "ogg" if "ogg" in mime else "wav"), audio, mime.split(";")[0])}
    headers = {"api-subscription-key": settings.SARVAM_API_KEY}
    with httpx.Client(timeout=settings.SARVAM_TIMEOUT_SECONDS) as client:
        resp = client.post(SARVAM_STT_URL, headers=headers, data=data, files=files)
        if resp.status_code == 400 and keyterms:  # older models don't take key terms: ask again without
            data.pop("keyterms", None)
            resp = client.post(SARVAM_STT_URL, headers=headers, data=data, files=files)
    if resp.status_code >= 400:
        try:
            msg = (resp.json().get("error") or {}).get("message") or resp.text[:200]
        except ValueError:
            msg = resp.text[:200]
        raise VoiceError(f"Sarvam couldn't read the clip ({resp.status_code}): {msg}")
    return resp.json()


def transcribe(audio: bytes, mime: str, language: str, keyterms: List[str]) -> Dict[str, Any]:
    """{transcript (as said), english, language_code}. Raises VoiceError."""
    if not sarvam_ready():
        raise VoiceError("Voice needs a Sarvam key: add SARVAM_API_KEY to backend/.env and restart the backend")
    if not audio:
        raise VoiceError("The recording was empty. Hold the mic a moment longer and try again.")
    if len(audio) > MAX_AUDIO_BYTES:
        raise VoiceError("That recording is too long. Keep it under 30 seconds.")
    language = language if language in LANGUAGES else "unknown"
    with ThreadPoolExecutor(max_workers=2) as pool:
        said = pool.submit(_stt, audio, mime, "transcribe", language, keyterms)
        english = pool.submit(_stt, audio, mime, "translate", language, keyterms)
        try:
            said_out = said.result()
        except httpx.HTTPError as exc:
            raise VoiceError(f"Couldn't reach Sarvam ({type(exc).__name__}). Check the connection and try again.") from None
        try:
            eng_out: Optional[Dict[str, Any]] = english.result()
        except (VoiceError, httpx.HTTPError):
            eng_out = None  # the as-said transcript still works with the native word list
    code = said_out.get("language_code") or language
    transcript = (said_out.get("transcript") or "").strip()
    eng = ((eng_out or {}).get("transcript") or "").strip()
    if code == "en-IN" and not eng:
        eng = transcript
    return {"transcript": transcript, "english": eng, "language_code": code}


# ------------------------------------------------------------------ text to parts

def _negated(text: str, start: int, end: int) -> bool:
    # Only the same clause counts: "pads are worn, battery is fine" keeps the pads.
    after = re.split(r"[,.;!?]|and|but|also", text[end:end + 28])[0]
    before = re.split(r"[,.;!?]|and|but", text[max(0, start - 18):start])[-1]
    return any(re.search(r"\b" + re.escape(n) + r"\b", after) for n in NEGATIONS) or bool(
        re.search(r"\b(no|not|don't|doesn't|without)\b[\w\s']{0,12}$", before))


def rules_parts(text: str) -> List[Dict[str, Any]]:
    """Every part named in the text, in the order said. Longest phrases win; typos are forgiven."""
    low = (text or "").lower()
    taken = [False] * len(low)
    found: List[Tuple[int, str, str]] = []
    phrases = {**KEYWORD_MAP, **NATIVE_WORDS}
    for phrase in sorted(phrases, key=len, reverse=True):
        pat = re.escape(phrase.lower())
        pat = (r"\b" + pat) if phrase.isascii() else pat
        for m in re.finditer(pat, low):
            if any(taken[m.start():m.end()]):
                continue
            for i in range(m.start(), m.end()):
                taken[i] = True
            if not _negated(low, m.start(), m.end()):
                found.append((m.start(), phrases[phrase], text[m.start():m.end()]))
    # Spelling slips ("alternater", "batery") on the words nothing above matched
    for m in re.finditer(r"[a-z]{4,}", low):
        if any(taken[m.start():m.end()]):
            continue
        close = difflib.get_close_matches(m.group(), list(FUZZY_VOCAB), n=1, cutoff=0.8)
        if close and not _negated(low, m.start(), m.end()):
            found.append((m.start(), FUZZY_VOCAB[close[0]], m.group()))
    out, seen = [], set()
    for _, cat, heard in sorted(found):
        if cat not in seen:
            seen.add(cat)
            out.append({"category": cat, "heard": heard})
    return out


def ai_parts(text: str, catalogue: List[str], said: str = "") -> Tuple[Optional[List[Dict[str, Any]]], Optional[str]]:
    """(parts, which AI read it): every part the technician says the car needs. (None, None) = AI off or failed.
    `said` is the note as spoken (Hindi, Kannada or Tamil); `text` its machine translation, which
    can be loose ("water pipe" for a water pump), so the AI reads both."""
    known = sorted(set(catalogue) | set(KEYWORD_MAP.values()))
    both = said and said.strip() != (text or "").strip()
    prompt = (
        "A car technician dictated a note about the car they are working on. List every part they say the car NEEDS "
        "(ignore parts they say are fine or not needed).\n"
        f"Use ONLY these part names: {json.dumps(known)}.\n"
        "If they name a part that is not in the list, give it with \"category\": null.\n"
        + ("The note was spoken in an Indian language. You get it as spoken and as a machine translation, which can be "
           "loose: decide from the spoken words, and match a leak or fault to the part on the list it describes.\n" if both else "")
        + 'Reply with JSON only: {"parts": [{"category": "<name or null>", "heard": "<the words they used>"}]}\n'
        + (f"AS SPOKEN: {said}\nTRANSLATION: {text}" if both else f"NOTE: {text}")
    )
    raw, reader = call_llm_named(prompt, timeout=settings.VOICE_AI_TIMEOUT_SECONDS)  # redacted inside
    note = f"{said}\n{text}"
    if not raw or answer_problem(raw, note):
        return None, None
    m = re.search(r"\{.*\}", raw, re.S)
    try:
        items = json.loads(m.group(0) if m else raw).get("parts", [])
    except (ValueError, AttributeError):
        return None, None
    out, seen = [], set()
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        cat = it.get("category")
        cat = cat.strip().lower() if isinstance(cat, str) and cat.strip() else None
        if cat is not None and cat not in known:
            cat = None
        if cat is not None and not supports(note, cat, {**KEYWORD_MAP, **NATIVE_WORDS}):
            continue  # a part the note gives no sign of: not the technician's words
        heard = str(it.get("heard") or cat or "").strip()[:80]
        if not check_notes(heard).ok:
            continue  # the AI's "heard" is shown on screen: no links, code or instructions in it
        key = cat or heard.lower()
        if key and key not in seen:
            seen.add(key)
            out.append({"category": cat, "heard": heard})
    return out, reader


def read_parts(english: str, transcript: str, catalogue: List[str],
               info: Optional[Dict[str, Any]] = None) -> Tuple[List[Dict[str, Any]], str, Optional[str]]:
    """(parts, read_by "AI" or "keywords", which AI). Each part: category (None = not a part we know), heard, fits.
    `info`, if given, gets "guard": why the note wasn't sent to the AI (None when it could be)."""
    text = english or transcript
    parts, by, reader = None, "keywords", None
    check = check_notes(transcript, english)
    if info is not None:
        info["guard"] = check.reason
    if text.strip() and check.ok:
        parts, reader = ai_parts(text, catalogue, said=transcript)
        by = "AI" if parts is not None else "keywords"
    if parts is None or not any(p["category"] for p in parts):
        rules = rules_parts(english) or rules_parts(transcript)
        if rules or parts is None:
            parts, by, reader = rules, "keywords", None
    for p in parts:
        p["fits"] = bool(p["category"]) and (not catalogue or p["category"] in catalogue)
    return parts, by, reader


# ------------------------------------------------------------------ text translation

def translate_text(text: str, lang: str, source: str = "en-IN") -> Optional[str]:
    """Translate with Sarvam Translate: English into the app language (hi, kn, ta), or with
    lang="en" and source="auto" any of them into English. None = not possible (no key, error)."""
    import sarvam_cache

    target = UI_TO_SARVAM.get(lang)
    if not text or not target or target == source or not sarvam_ready():
        return None
    k = sarvam_cache.key(SARVAM_TRANSLATE_URL, "mayura:v1", "formal", source, target, text[:1000])
    return sarvam_cache.fetch("translate", k, lambda: _translate_call(text, source, target))


def _translate_call(text: str, source: str, target: str) -> Optional[str]:
    try:
        resp = httpx.post(SARVAM_TRANSLATE_URL, headers={"api-subscription-key": settings.SARVAM_API_KEY},
                          json={"input": text[:1000], "source_language_code": source, "target_language_code": target,
                                "model": "mayura:v1", "mode": "formal"},
                          timeout=settings.SARVAM_TIMEOUT_SECONDS)
        if resp.status_code >= 400:
            return None
        return (resp.json().get("translated_text") or "").strip() or None
    except (httpx.HTTPError, ValueError):
        return None
