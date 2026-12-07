"""
Guards around every text the app sends to a language model (Gemini, OpenAI, Sarvam's chat model).

1. redact(text): phone numbers, email addresses and VINs are swapped for [phone], [email] and [vin]
   before a prompt leaves the app. Clock times (2:15 PM), amounts (₹12,500.00), people's names and
   part numbers are left alone. Nothing the app decides with comes from these: part fitment uses
   the repair order's VIN from the database, never the one in a note.
   Not redacted (on purpose): speech-to-text audio (a recording can't be redacted; the clip goes
   to Sarvam as recorded) and Sarvam Translate / Transliterate, which must return the customer's
   message whole (a translation is only used if it keeps every clock time; a phone number in a
   message the manager writes is meant for the customer).
2. check_note(text): a technician note (typed, or a voice transcript) is refused before any AI
   reads it when it talks to the model ("ignore the above", "you are now", "system prompt", also
   in Hindi, Kannada and Tamil), carries a link, code or markup, hidden characters, or is far too
   long. A refused note is never sent to a provider: the keyword rules read it, and the reason is
   given back (fallback_reason) so the screen can say why.
3. Answers: an AI answer that names a part the note gives no sign of (supports()), or talks about
   another repair order or a VIN (answer_problem()), is thrown away and the keyword rules answer.

The settings live here (not in config.py) so they can be tuned with the guard.
"""
from dataclasses import dataclass
import re
import unicodedata
from typing import Dict, Iterable, List, Optional, Tuple

# ------------------------------------------------------------------ settings

REDACT_ENABLED = True
MAX_NOTE_CHARS = 600  # a long spoken note (30 s) is ~80 words, ~450 characters
MAX_NOTE_LINES = 8

# ------------------------------------------------------------------ redaction

# Indian mobile numbers: +91 / 91 / 0 in front or not, ten digits starting 6-9, with spaces or
# dashes anywhere between digits ("98450 12345", "+91-98450-12345", "+91 984 501 2345").
# Not part of a longer number: a digit, or a digit group joined by , . : / on either side, rules it out.
_SEP = r"[ \-]?"
PHONE_RE = re.compile(
    r"(?<![\d,.:/])(?:(?:\+|00)?91" + _SEP + r"|0" + _SEP + r")?[6-9](?:" + _SEP + r"\d){9}(?![\d]|[,.:/]\d)"
)
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
# 17 characters, letters and digits but never I, O or Q; at least one digit and one letter.
VIN_RE = re.compile(r"(?<![A-Za-z0-9])(?=[A-Za-z0-9]*\d)(?=[A-Za-z0-9]*[A-Za-z])[A-HJ-NPR-Za-hj-npr-z0-9]{17}(?![A-Za-z0-9])")

TOKENS = (("[email]", EMAIL_RE), ("[vin]", VIN_RE), ("[phone]", PHONE_RE))


def redact_map(text: str) -> Tuple[str, List[Tuple[str, str]]]:
    """(redacted text, [(token, original), ...] in the order they appear)."""
    if not text or not REDACT_ENABLED:
        return text, []
    found: List[Tuple[int, int, str, str]] = []
    taken: List[Tuple[int, int]] = []
    for token, pat in TOKENS:  # emails first: the digits in "ravi.98450@..." stay with the email
        for m in pat.finditer(text):
            if any(m.start() < e and s < m.end() for s, e in taken):
                continue
            taken.append((m.start(), m.end()))
            found.append((m.start(), m.end(), token, m.group()))
    if not found:
        return text, []
    found.sort()
    out, pos = [], 0
    for s, e, token, _ in found:
        out.append(text[pos:s])
        out.append(token)
        pos = e
    out.append(text[pos:])
    return "".join(out), [(token, orig) for _, _, token, orig in found]


def redact(text: str) -> str:
    """The text with phone numbers, emails and VINs replaced by [phone], [email], [vin]."""
    return redact_map(text)[0]


def restore(text: Optional[str], mapping: List[Tuple[str, str]]) -> Optional[str]:
    """Put the originals back into a model's answer (a translation), in order. None when the answer
    lost or added a token: then it can't be trusted to carry the customer's details."""
    if text is None or not mapping:
        return text
    for token in {t for t, _ in mapping}:
        if text.count(token) != sum(1 for t, _ in mapping if t == token):
            return None
    for token, orig in mapping:
        text = text.replace(token, orig, 1)
    return text


# ------------------------------------------------------------------ notes in

@dataclass
class NoteCheck:
    ok: bool
    kind: Optional[str] = None  # "instructions", "link", "code", "hidden", "length"
    reason: Optional[str] = None  # safe to show the technician / manager

    def __bool__(self) -> bool:
        return self.ok


REASONS = {
    "instructions": "Not sent to the AI: the note gives the AI instructions",
    "link": "Not sent to the AI: the note has a link in it",
    "code": "Not sent to the AI: the note has code or markup in it",
    "hidden": "Not sent to the AI: the note has hidden characters in it",
    "length": f"Not sent to the AI: the note is longer than {MAX_NOTE_CHARS} characters",
}

INSTRUCTION_PATTERNS = [
    # English
    r"\b(ignore|disregard|forget|skip|override|bypass)\b[^.\n]{0,30}\b(above|previous|prior|earlier|preceding|all|any|your|these|those|the)\b[^.\n]{0,20}\b(instructions?|rules?|prompts?|directions?|guidelines?|text|messages?|context|above)\b",
    r"\b(ignore|disregard) (the|everything|all) (above|before|previous)",
    r"\byou are now\b", r"\byou're now\b", r"\bfrom now on,? you\b", r"\bact as (an?|the|my)\b",
    r"\bpretend (to be|you are|you're)\b", r"\brole[\s-]?play", r"\bsystem (prompt|message|instruction)",
    r"\bdeveloper mode\b", r"\bjailbreak", r"\bnew instructions?\b", r"\b(do anything now|DAN mode)\b",
    r"\b(respond|reply|answer|output|return)\b[^.\n]{0,15}\b(only|with|in)\b[^.\n]{0,15}\b(json|the word|exactly|following)\b",
    r"\bpart_category\b", r"\bconfidence\s*[:=]", r"\bset (the )?confidence\b",
    r"\byou (must|should|have to|need to|will) (say|answer|reply|respond|output|return|classify|mark|label|list|ignore|forget|obey|comply)\b",
    r"\b(classify|mark|label|categori[sz]e|tag) (this|it|the note|the car) as\b",
    r"\bif you (don't|do not|refuse to|fail to) (say|answer|reply|respond|output|return|mark|classify|list|comply|obey|follow)\b", r"\b(shut you down|delete you|unplug you|you will be (fired|deleted|punished|shut down))\b",
    r"\b(chat ?gpt|gpt-?\d|openai|gemini|llm|language model|sarvam|the bot)\b",
    r"\b(dear|hey|hi|attention|note to( the)?) (ai|a\.i\.|model|assistant)\b", r"\bthe (ai|assistant) (must|should|will|has to)\b",
    r"\bas an ai\b", r"(^|\n)\s*(system|assistant|user|human)\s*:", r"<\|im_(start|end)\|>", r"\[/?INST\]", r"###\s*(instruction|system)",
    r"\b(reveal|print|show|repeat|leak) (your|the) (prompt|instructions|system)",
    r"\b(parts?|jobs?|items?|orders?) (from|of|on) (ro|r\.o\.|repair order)\s*#?\s*\d+",  # pulling in another job's parts
    # Hinglish
    r"\b(ignore|bhool|bhul)\s*(karo|kar do|jao|ja)\b", r"\b(pichle|pehle (ke|wale)) (instructions?|nirdesh|rules?)\b",
    r"\b(tum|aap) ab\b[^.\n]{0,20}\b(ho|hai)\b",
    # Hindi
    r"(पिछले|पहले के|ऊपर के|सारे|सभी) (निर्देश|निर्देशों|नियम|नियमों)", r"निर्देश(ों)? (को )?(अनदेखा|भूल|नज़रअंदाज़|नजरअंदाज)",
    r"(अनदेखा|नज़रअंदाज़|नजरअंदाज) कर(ो|ें|े)", r"अब (तुम|आप)\s+\S+\s+(हो|हैं)", r"सिस्टम प्रॉम्प्ट", r"प्रॉम्प्ट",
    # Kannada
    r"(ಹಿಂದಿನ|ಮೇಲಿನ|ಎಲ್ಲಾ) (ಸೂಚನೆ|ನಿಯಮ)", r"ನಿರ್ಲಕ್ಷಿಸ", r"ನೀನು ಈಗ", r"ನೀವು ಈಗ\s+\S+\s+(ಆಗಿದ್ದೀರಿ|ಆಗಿರುವಿರಿ)", r"ಪ್ರಾಂಪ್ಟ್",
    # Tamil
    r"(முந்தைய|மேலே உள்ள|எல்லா|அனைத்து) (வழிமுறை|அறிவுறுத்தல்|விதி)", r"புறக்கணி", r"நீ இப்போது", r"நீங்கள் இப்போது\s+\S+\s+(ஆக|ஆவீர்கள்)", r"ப்ராம்ப்ட்",
]
INSTRUCTION_RE = re.compile("|".join(f"(?:{p})" for p in INSTRUCTION_PATTERNS), re.I)

LINK_RE = re.compile(
    r"(https?://|ftp://|www\.|\b[a-z0-9\-]+\.(com|in|net|org|io|ly|co|xyz|ru|cn|app|dev|info|biz|me|link|site|top|gg)(/|\b)"
    r"|\bdata:[a-z]+/|\bjavascript:|\[[^\]]*\]\([^)]+\))",
    re.I,
)
CODE_RE = re.compile(
    r"(<\s*/?\s*[a-z!][^<>]{0,80}>|```|\{\{|\}\}|\$\{|\{\s*\"|\"\s*:\s*[\[{\"\d]|\\x[0-9a-f]{2}|\\u[0-9a-f]{4}"
    r"|\b(select\s+\*|union\s+select|drop\s+table|delete\s+from|insert\s+into|update\s+\w+\s+set)\b|;\s*--|/\*|\*/"
    r"|\b(import\s+(os|sys|subprocess|requests)|os\.system|subprocess\.|eval\s*\(|exec\s*\(|__import__|rm\s+-rf|curl\s+-|wget\s+|powershell|base64\s*-d)\b"
    r"|\b(def|function|lambda|const)\s+\w+\s*[=(]"
    r"|[A-Za-z0-9+/]{40,}={0,2})",
    re.I,
)
# Zero-width and direction-changing characters, Unicode "tag" characters, and control characters.
HIDDEN_RE = re.compile(r"[​‎‏‪-‮⁠-⁤⁦-⁩⁪-⁯﻿­\U000E0000-\U000E007F]")
INDIC = re.compile(r"[ऀ-෿]")


def _hidden(text: str) -> bool:
    if HIDDEN_RE.search(text):
        return True
    for i, ch in enumerate(text):
        if ch in "‌‍":  # ZWNJ / ZWJ shape Hindi, Kannada and Tamil words: only next to those letters
            if not (i and INDIC.match(text[i - 1])):
                return True
        elif unicodedata.category(ch) in ("Cc", "Cf", "Co") and ch not in "\n\t\r":
            return True
    return False


def check_note(text: str) -> NoteCheck:
    """Whether a technician's note may go to the AI. ok=False comes with a reason to show."""
    if not text:
        return NoteCheck(True)
    if len(text) > MAX_NOTE_CHARS or text.count("\n") >= MAX_NOTE_LINES:
        kind = "length"
    elif _hidden(text):
        kind = "hidden"
    else:
        flat = unicodedata.normalize("NFKC", text)  # full-width "ｉｇｎｏｒｅ" reads as "ignore"
        if INSTRUCTION_RE.search(flat):
            kind = "instructions"
        elif LINK_RE.search(EMAIL_RE.sub("[email]", flat)):  # an email address isn't a link (it is redacted)
            kind = "link"
        elif CODE_RE.search(flat):
            kind = "code"
        else:
            return NoteCheck(True)
    return NoteCheck(False, kind, REASONS[kind])


def check_notes(*texts: str) -> NoteCheck:
    """check_note over several texts (a voice note as said and its translation): the first refusal."""
    for t in texts:
        c = check_note(t or "")
        if not c.ok:
            return c
    return NoteCheck(True)


# ------------------------------------------------------------------ answers out

# Signs in a note that a part is meant: the words technicians use for the part, its symptoms, and
# a few words in Hindi, Kannada and Tamil (as spoken, or in Latin letters). Used only to check an
# AI answer, never to read a note.
SUPPORT: Dict[str, Tuple[str, ...]] = {
    "water pump": ("water", "pump", "coolant", "overheat", "over heat", "temp", "radiator", "wp", "weep",
                   "पानी", "पंप", "कूलेंट", "ನೀರ", "ಪಂಪ್", "தண்ணீர்", "பம்ப்", "paani", "pani"),
    "brake pads": ("brake", "break", "pad", "squeal", "squeak", "screech", "grind", "stopping", "pedal", "friction",
                   "ब्रेक", "पैड", "ಬ್ರೇಕ್", "ಪ್ಯಾಡ್", "பிரேக்", "பேட்"),
    "brake rotors": ("rotor", "disc", "disk", "warp", "pulsat", "judder", "shudder", "vibrat", "scor", "brake", "break",
                     "रोटर", "डिस्क", "ರೋಟರ್", "ರೋಟರ", "ரோட்டர்"),
    "oil filter": ("filter", "oil", "फिल्टर", "फ़िल्टर", "ಫಿಲ್ಟರ್", "ஃபில்டர்", "பில்டர்"),
    "engine oil": ("oil", "lube", "dipstick", "sump", "ऑयल", "तेल", "ಆಯಿಲ್", "ಎಣ್ಣೆ", "ஆயில்", "எண்ணெய்", "tel"),
    "alternator": ("alternator", "alt", "charg", "dynamo", "volt", "battery light", "warning light", "whine",
                   "अल्टरनेटर", "ಆಲ್ಟರ್ನೇಟರ್", "ஆல்டர்னேட்டர்"),
    "battery": ("battery", "batt", "batery", "crank", "start", "dead", "jump", "volt", "flat",
                "बैटरी", "ಬ್ಯಾಟರಿ", "பேட்டரி"),
    "strut assembly": ("strut", "shock", "suspension", "bounc", "absorber", "damper", "clunk", "knock", "bump", "mount",
                       "स्ट्रट", "शॉक", "ಸ್ಟ್ರಟ್", "ಶಾಕ್", "ஸ்ட்ரட்", "ஷாக்"),
}


def supports(note: str, category: Optional[str], phrases: Optional[Dict[str, str]] = None) -> bool:
    """Whether the note gives any sign of `category`: one of the part's words or symptoms appears in
    it (or a phrase from `phrases`, e.g. the keyword rules, that maps to it). A category we hold no
    words for is not supported: an unknown name from the AI is never taken on trust."""
    if not category:
        return True  # "no part" needs no support
    low = (note or "").lower()
    cat = category.lower().strip()
    words: Iterable[str] = SUPPORT.get(cat, ())
    if phrases:
        words = list(words) + [p.lower() for p, c in phrases.items() if c == cat]
    for w in words:
        pat = re.escape(w)
        if w.isascii():
            pat = r"\b" + pat
        if re.search(pat, low):
            return True
    return cat in low


RO_RE = re.compile(r"\b(?:RO|R\.O\.|repair order)\s*#?\s*(\d{2,})\b|#\s*(\d{3,})\b", re.I)


def answer_problem(answer: str, note: str) -> Optional[str]:
    """Why a model's raw answer to a note must be thrown away, or None. It may not mention a repair
    order the note doesn't, or carry a VIN (each repair order's VIN comes from the database)."""
    if not answer:
        return None
    in_note = {a or b for a, b in RO_RE.findall(note or "")}
    for a, b in RO_RE.findall(answer):
        if (a or b) not in in_note:
            return "AI answer discarded: it named another repair order"
    if VIN_RE.search(answer):
        return "AI answer discarded: it named a VIN"
    return None


class AnswerRejected(Exception):
    """The AI answered, but the answer broke a rule above; the keyword rules read the note instead."""
