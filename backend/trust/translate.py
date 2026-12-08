"""
The customer's text in the customer's language.

The manager reads and sends the English text. The customer gets it in the language they use
the app in (Hindi, Kannada or Tamil), made when the text is sent and saved on the message:

1. Sarvam Translate, then the language model, translate the English. A translation is used
   only if every time in the English (2:15 PM) is still in it.
2. If neither gives one, a fixed template in that language is filled in from the same facts.

A text that needs the customer's OK ends "Tap the link to approve, or choose Not now: <link>" in
the SMS. In the app the same line says to tap Approve, which is shown right under the message.
Older texts that end "Reply YES ..." are still read as asking. Each version is kept twice: `sms` (as texted) and `app` (as shown).
"""
import re
from datetime import datetime
from typing import Any, Dict, Optional

from ai_guard import redact_map, restore
from llm import call_llm

LANGS = ("hi", "kn", "ta")
LANG_NAMES = {"hi": "Hindi", "kn": "Kannada", "ta": "Tamil"}

YES_RE = re.compile(r"\s*(?:Reply YES\b(?:[^.]*?\bwith the ([^.]+?))?|Tap the link to approve, or choose Not now)"
                    r"\s*[.:]?\s*(https?://\S+)?\s*$", re.I)
CLOCK_RE = re.compile(r"\b\d{1,2}:\d{2}\b")

PART_NAMES = {
    "hi": {"water pump": "वाटर पंप", "brake pads": "ब्रेक पैड", "brake rotors": "ब्रेक रोटर", "oil filter": "ऑयल फ़िल्टर",
           "engine oil": "इंजन ऑयल", "alternator": "अल्टरनेटर", "battery": "बैटरी", "strut assembly": "स्ट्रट असेंबली"},
    "kn": {"water pump": "ವಾಟರ್ ಪಂಪ್", "brake pads": "ಬ್ರೇಕ್ ಪ್ಯಾಡ್", "brake rotors": "ಬ್ರೇಕ್ ರೋಟರ್", "oil filter": "ಆಯಿಲ್ ಫಿಲ್ಟರ್",
           "engine oil": "ಎಂಜಿನ್ ಆಯಿಲ್", "alternator": "ಆಲ್ಟರ್ನೇಟರ್", "battery": "ಬ್ಯಾಟರಿ", "strut assembly": "ಸ್ಟ್ರಟ್ ಅಸೆಂಬ್ಲಿ"},
    "ta": {"water pump": "வாட்டர் பம்ப்", "brake pads": "பிரேக் பேட்", "brake rotors": "பிரேக் ரோட்டர்", "oil filter": "ஆயில் ஃபில்டர்",
           "engine oil": "என்ஜின் ஆயில்", "alternator": "ஆல்டர்னேட்டர்", "battery": "பேட்டரி", "strut assembly": "ஸ்ட்ரட் அசெம்பிளி"},
}

# The same words as the Approve button in each language (frontend/src/roles/strings.js)
APPROVE = {"en": "Approve", "hi": "मंज़ूर करें", "kn": "ಅನುಮೋದಿಸಿ", "ta": "ஒப்புதல் அளி"}

# The SMS's closing line, with the "Not now" words of the app's button (frontend/src/roles/strings.js)
YES_LINE = {
    "en": "Tap the link to approve, or choose Not now",
    "hi": "मंज़ूरी देने के लिए लिंक पर टैप करें, या \"अभी नहीं\" चुनें",
    "kn": "ಅನುಮೋದಿಸಲು ಲಿಂಕ್ ಟ್ಯಾಪ್ ಮಾಡಿ, ಅಥವಾ \"ಈಗ ಬೇಡ\" ಆಯ್ಕೆಮಾಡಿ",
    "ta": "ஒப்புதல் அளிக்க இணைப்பைத் தட்டுங்கள், அல்லது \"இப்போது வேண்டாம்\" என்பதைத் தேர்ந்தெடுங்கள்",
}


def yes_line(lang: str, link: Optional[str]) -> str:
    line = YES_LINE.get(lang, YES_LINE["en"])
    return f"{line}: {link}" if link else f"{line}{'।' if lang == 'hi' else '.'}"
APP_LINE = {
    "en": "Tap {approve} below to go ahead with the {part}.",
    "hi": "{part} का काम शुरू करने के लिए नीचे \"{approve}\" दबाएँ।",
    "kn": "{part} ಕೆಲಸ ಮುಂದುವರಿಸಲು ಕೆಳಗಿನ \"{approve}\" ಒತ್ತಿ.",
    "ta": "{part} வேலையைத் தொடர கீழே உள்ள \"{approve}\" பொத்தானைத் தட்டுங்கள்.",
}

# A reminder ends with a link to the customer app instead of a YES line
LINK_RE = re.compile(r"\s*See details and approve: (\S+)\s*$")
LINK_LINE = {
    "en": "See details and approve: {link}",
    "hi": "पूरी जानकारी देखें और मंज़ूरी दें: {link}",
    "kn": "ವಿವರಗಳನ್ನು ನೋಡಿ ಮತ್ತು ಅನುಮೋದಿಸಿ: {link}",
    "ta": "விவரங்களைப் பார்த்து ஒப்புதல் அளிக்கவும்: {link}",
}

# Message bodies without the YES line, one per kind of text (trust/customer_text.py has the English)
TEMPLATES: Dict[str, Dict[str, str]] = {
    "hi": {
        "first_late": "नमस्ते {customer}, आपकी {vehicle} पर काम करते समय हमने पाया कि इसमें एक नया {part} भी लगना है। "
                      "हम उसे आज ही यहाँ मँगवा सकते हैं, और आपकी कार {promised} की जगह {pickup} तक तैयार होगी। देरी के लिए क्षमा करें।",
        "first": "नमस्ते {customer}, आपकी {vehicle} पर काम करते समय हमने पाया कि इसमें एक नया {part} भी लगना है। "
                 "हम उसे आज ही यहाँ मँगवा सकते हैं, और आपकी कार {pickup} तक तैयार होगी।",
        "tomorrow": "नमस्ते {customer}, आपकी {vehicle} पर काम करते समय हमने पाया कि इसमें एक नया {part} भी लगना है। "
                    "हमने उसे ऑर्डर कर दिया है, और आपकी कार कल {pickup} तक तैयार होगी। देरी के लिए हमें खेद है।",
        "not_today": "नमस्ते {customer}, आपकी {vehicle} पर काम करते समय हमने पाया कि इसमें एक नया {part} भी लगना है। "
                     "हमने उसे ऑर्डर कर दिया है, लेकिन आपकी कार आज तैयार नहीं होगी। कल सुबह सबसे पहले हम आपको कॉल करके "
                     "पिकअप का समय बताएँगे। देरी के लिए हमें खेद है।",
        "update_later": "नमस्ते {customer}, आपकी {vehicle} के बारे में अपडेट: अब यह {told} की जगह {pickup} तक तैयार होगी। "
                        "ज़्यादा इंतज़ार के लिए क्षमा करें।",
        "ready": "नमस्ते {customer}, आपकी {vehicle} तैयार है। आप इसे अभी ले जा सकते हैं।",
        "waiting_for_part": "नमस्ते {customer}, आपकी {vehicle} पर आज का काम पूरा हो गया है। आपके कहे अनुसार {part} लगने तक "
                            "यह हमारे पास रहेगी, और हम आपको रोज़ बताएँगे।",
        "update_sooner": "नमस्ते {customer}, आपकी {vehicle} के बारे में अच्छी खबर: यह अब {pickup} तक तैयार हो जाएगी, "
                         "हमारे बताए {told} से पहले।",
        "declined_sooner": "नमस्ते {customer}, बताने के लिए धन्यवाद। {part} के बिना आपकी {vehicle} {pickup} तक तैयार होगी, "
                           "हमारे बताए {told} से पहले।",
        "nudge": "नमस्ते {customer}, आपकी {vehicle} के बारे में एक याद दिलाना: नया {part} लगाने और आपकी कार का काम जारी "
                 "रखने के लिए हमें आपकी मंज़ूरी चाहिए।",
        "on_time": "नमस्ते {customer}, आपकी {vehicle} के बारे में जानकारी: इसका {part} रास्ते में है और लगभग {arrival} तक "
                   "पहुँचेगा। आपकी कार {pickup} तक, समय पर तैयार होगी।",
    },
    "kn": {
        "first_late": "ನಮಸ್ಕಾರ {customer}, ನಿಮ್ಮ {vehicle} ಮೇಲೆ ಕೆಲಸ ಮಾಡುವಾಗ ಅದಕ್ಕೆ ಹೊಸ {part} ಕೂಡ ಬೇಕೆಂದು ಕಂಡುಬಂದಿದೆ. "
                      "ಅದನ್ನು ಇಂದೇ ಇಲ್ಲಿ ತರಿಸಬಹುದು, ಮತ್ತು ನಿಮ್ಮ ಕಾರು {promised} ಬದಲು {pickup}ಕ್ಕೆ ಸಿದ್ಧವಾಗುತ್ತದೆ. ವಿಳಂಬಕ್ಕೆ ಕ್ಷಮಿಸಿ.",
        "first": "ನಮಸ್ಕಾರ {customer}, ನಿಮ್ಮ {vehicle} ಮೇಲೆ ಕೆಲಸ ಮಾಡುವಾಗ ಅದಕ್ಕೆ ಹೊಸ {part} ಕೂಡ ಬೇಕೆಂದು ಕಂಡುಬಂದಿದೆ. "
                 "ಅದನ್ನು ಇಂದೇ ಇಲ್ಲಿ ತರಿಸಬಹುದು, ಮತ್ತು ನಿಮ್ಮ ಕಾರು {pickup}ಕ್ಕೆ ಸಿದ್ಧವಾಗುತ್ತದೆ.",
        "tomorrow": "ನಮಸ್ಕಾರ {customer}, ನಿಮ್ಮ {vehicle} ಮೇಲೆ ಕೆಲಸ ಮಾಡುವಾಗ ಅದಕ್ಕೆ ಹೊಸ {part} ಕೂಡ ಬೇಕೆಂದು ಕಂಡುಬಂದಿದೆ. "
                    "ನಾವು ಅದನ್ನು ಆರ್ಡರ್ ಮಾಡಿದ್ದೇವೆ, ಮತ್ತು ನಿಮ್ಮ ಕಾರು ನಾಳೆ {pickup}ಕ್ಕೆ ಸಿದ್ಧವಾಗುತ್ತದೆ. ವಿಳಂಬಕ್ಕೆ ಕ್ಷಮಿಸಿ.",
        "not_today": "ನಮಸ್ಕಾರ {customer}, ನಿಮ್ಮ {vehicle} ಮೇಲೆ ಕೆಲಸ ಮಾಡುವಾಗ ಅದಕ್ಕೆ ಹೊಸ {part} ಕೂಡ ಬೇಕೆಂದು ಕಂಡುಬಂದಿದೆ. "
                     "ನಾವು ಅದನ್ನು ಆರ್ಡರ್ ಮಾಡಿದ್ದೇವೆ, ಆದರೆ ನಿಮ್ಮ ಕಾರು ಇಂದು ಸಿದ್ಧವಾಗುವುದಿಲ್ಲ. ನಾಳೆ ಬೆಳಿಗ್ಗೆ ಮೊದಲು ನಿಮಗೆ ಕರೆ ಮಾಡಿ "
                     "ಪಿಕಪ್ ಸಮಯ ತಿಳಿಸುತ್ತೇವೆ. ವಿಳಂಬಕ್ಕೆ ಕ್ಷಮಿಸಿ.",
        "update_later": "ನಮಸ್ಕಾರ {customer}, ನಿಮ್ಮ {vehicle} ಕುರಿತು ಅಪ್‌ಡೇಟ್: ಅದು ಈಗ {told} ಬದಲು {pickup}ಕ್ಕೆ ಸಿದ್ಧವಾಗುತ್ತದೆ. "
                        "ಹೆಚ್ಚುವರಿ ಕಾಯುವಿಕೆಗೆ ಕ್ಷಮಿಸಿ.",
        "ready": "ನಮಸ್ಕಾರ {customer}, ನಿಮ್ಮ {vehicle} ಸಿದ್ಧವಾಗಿದೆ. ನೀವು ಈಗಲೇ ಅದನ್ನು ತೆಗೆದುಕೊಂಡು ಹೋಗಬಹುದು.",
        "waiting_for_part": "ನಮಸ್ಕಾರ {customer}, ನಿಮ್ಮ {vehicle} ಮೇಲಿನ ಇಂದಿನ ಕೆಲಸ ಮುಗಿದಿದೆ. ನೀವು ಹೇಳಿದಂತೆ {part} ಅಳವಡಿಸುವವರೆಗೆ "
                            "ಅದು ನಮ್ಮಲ್ಲೇ ಇರುತ್ತದೆ, ಮತ್ತು ಪ್ರತಿದಿನ ನಿಮಗೆ ತಿಳಿಸುತ್ತೇವೆ.",
        "update_sooner": "ನಮಸ್ಕಾರ {customer}, ನಿಮ್ಮ {vehicle} ಕುರಿತು ಒಳ್ಳೆಯ ಸುದ್ದಿ: ಅದು ನಾವು ಹೇಳಿದ {told}ಕ್ಕಿಂತ ಮೊದಲೇ, "
                         "{pickup}ಕ್ಕೆ ಸಿದ್ಧವಾಗುತ್ತದೆ.",
        "declined_sooner": "ನಮಸ್ಕಾರ {customer}, ತಿಳಿಸಿದ್ದಕ್ಕೆ ಧನ್ಯವಾದಗಳು. {part} ಇಲ್ಲದೆ ನಿಮ್ಮ {vehicle} ನಾವು ಹೇಳಿದ {told}ಕ್ಕಿಂತ "
                           "ಮೊದಲೇ, {pickup}ಕ್ಕೆ ಸಿದ್ಧವಾಗುತ್ತದೆ.",
        "nudge": "ನಮಸ್ಕಾರ {customer}, ನಿಮ್ಮ {vehicle} ಕುರಿತು ಒಂದು ಜ್ಞಾಪನೆ: ಹೊಸ {part} ಅಳವಡಿಸಿ ನಿಮ್ಮ ಕಾರಿನ ಕೆಲಸ ಮುಂದುವರಿಸಲು "
                 "ನಿಮ್ಮ ಒಪ್ಪಿಗೆ ಬೇಕು.",
        "on_time": "ನಮಸ್ಕಾರ {customer}, ನಿಮ್ಮ {vehicle} ಕುರಿತು ಮಾಹಿತಿ: ಅದರ {part} ಬರುತ್ತಿದೆ, ಸುಮಾರು {arrival}ಕ್ಕೆ ತಲುಪುತ್ತದೆ. "
                   "ನಿಮ್ಮ ಕಾರು {pickup}ಕ್ಕೆ, ಸಮಯಕ್ಕೆ ಸರಿಯಾಗಿ ಸಿದ್ಧವಾಗುತ್ತದೆ.",
    },
    "ta": {
        "first_late": "வணக்கம் {customer}, உங்கள் {vehicle} காரில் வேலை செய்யும்போது புதிய {part} தேவை என்று கண்டறிந்தோம். "
                      "அதை இன்றே இங்கு வரவழைக்க முடியும், உங்கள் கார் {promised}க்கு பதிலாக {pickup}க்கு தயாராகும். தாமதத்திற்கு மன்னிக்கவும்.",
        "first": "வணக்கம் {customer}, உங்கள் {vehicle} காரில் வேலை செய்யும்போது புதிய {part} தேவை என்று கண்டறிந்தோம். "
                 "அதை இன்றே இங்கு வரவழைக்க முடியும், உங்கள் கார் {pickup}க்கு தயாராகும்.",
        "tomorrow": "வணக்கம் {customer}, உங்கள் {vehicle} காரில் வேலை செய்யும்போது புதிய {part} தேவை என்று கண்டறிந்தோம். "
                    "அதை ஆர்டர் செய்துவிட்டோம், உங்கள் கார் நாளை {pickup}க்கு தயாராகும். தாமதத்திற்கு மன்னிக்கவும்.",
        "not_today": "வணக்கம் {customer}, உங்கள் {vehicle} காரில் வேலை செய்யும்போது புதிய {part} தேவை என்று கண்டறிந்தோம். "
                     "அதை ஆர்டர் செய்துவிட்டோம், ஆனால் உங்கள் கார் இன்று தயாராகாது. நாளை காலை முதல் வேலையாக உங்களை அழைத்து "
                     "பிக்அப் நேரத்தைச் சொல்வோம். தாமதத்திற்கு மன்னிக்கவும்.",
        "update_later": "வணக்கம் {customer}, உங்கள் {vehicle} பற்றிய புதுப்பிப்பு: அது இப்போது {told}க்கு பதிலாக {pickup}க்கு தயாராகும். "
                        "கூடுதல் காத்திருப்புக்கு மன்னிக்கவும்.",
        "ready": "வணக்கம் {customer}, உங்கள் {vehicle} தயாராக உள்ளது. நீங்கள் இப்போதே அதை எடுத்துச் செல்லலாம்.",
        "waiting_for_part": "வணக்கம் {customer}, உங்கள் {vehicle} காரில் இன்றைய வேலை முடிந்தது. நீங்கள் கேட்டபடி {part} "
                            "பொருத்தும் வரை அது எங்களிடம் இருக்கும், தினமும் உங்களுக்குத் தெரிவிப்போம்.",
        "update_sooner": "வணக்கம் {customer}, உங்கள் {vehicle} பற்றி நல்ல செய்தி: நாங்கள் சொன்ன {told}ஐ விட முன்னதாக, "
                         "{pickup}க்கே தயாராகிவிடும்.",
        "declined_sooner": "வணக்கம் {customer}, தெரிவித்ததற்கு நன்றி. {part} இல்லாமல் உங்கள் {vehicle} நாங்கள் சொன்ன {told}ஐ "
                           "விட முன்னதாக, {pickup}க்கு தயாராகும்.",
        "nudge": "வணக்கம் {customer}, உங்கள் {vehicle} பற்றி ஒரு நினைவூட்டல்: புதிய {part} பொருத்தி உங்கள் கார் வேலையைத் "
                 "தொடர உங்கள் ஒப்புதல் தேவை.",
        "on_time": "வணக்கம் {customer}, உங்கள் {vehicle} பற்றிய தகவல்: அதற்கான {part} வந்துகொண்டிருக்கிறது, சுமார் {arrival}க்கு "
                   "வந்து சேரும். உங்கள் கார் {pickup}க்கு, சொன்ன நேரத்தில் தயாராகும்.",
    },
}


def _fmt(dt: datetime) -> str:
    return dt.strftime("%I:%M %p").lstrip("0")


def part_name(category: str, lang: str) -> str:
    return PART_NAMES.get(lang, {}).get((category or "").lower(), category or "part")


def split_yes(text: str) -> tuple:
    """(body, asks_yes, part): the text without its closing line asking for the OK (part only if the line names it)."""
    m = YES_RE.search(text or "")
    if not m:
        return (text or "").strip(), False, None
    return text[:m.start()].rstrip(), True, (m.group(1) or "").strip().lower() or None


def consent_link(text: str) -> Optional[str]:
    """The link after the closing "Tap the link to approve" line, if it has one."""
    m = YES_RE.search(text or "")
    return m.group(2) if m else None


def with_link(text: str, link: str) -> str:
    """A text that asks for the OK, with the customer's link after its closing line (once)."""
    m = YES_RE.search(text or "")
    if not m or m.group(2) or m.group(0).strip().lower().startswith("reply yes"):
        return text
    return f"{text[:m.start()].rstrip()} {yes_line('en', link)}"


def facts(customer: str, vehicle: str, part: str, pickup: Optional[datetime], promised: Optional[datetime],
          told: Optional[str], today) -> Dict[str, Any]:
    """What the text says, enough to fill a template in any language."""
    if pickup is None:
        kind = "not_today"
    elif pickup.date() > today:
        kind = "tomorrow"
    elif told and told != "not today" and told != _fmt(pickup):
        try:
            sooner = pickup.time() < datetime.strptime(told, "%I:%M %p").time()
        except ValueError:  # "tomorrow 10:00 AM": today is always sooner
            sooner = told.startswith("tomorrow")
        kind = "update_sooner" if sooner else "update_later"
    else:
        kind = "first_late" if promised and pickup > promised else "first"
    return {"kind": kind, "customer": customer, "vehicle": vehicle, "part": part,
            "pickup": _fmt(pickup) if pickup else None, "promised": _fmt(promised) if promised else None, "told": told}


def from_template(f: Dict[str, Any], lang: str) -> Optional[str]:
    tpl = TEMPLATES.get(lang, {}).get((f or {}).get("kind", ""))
    if not tpl:
        return None
    return tpl.format(customer=f["customer"], vehicle=f["vehicle"], part=part_name(f["part"], lang),
                      pickup=f.get("pickup") or "", promised=f.get("promised") or "", told=f.get("told") or "",
                      arrival=f.get("arrival") or "")


def _keeps_times(english: str, local: Optional[str]) -> bool:
    return bool(local) and set(CLOCK_RE.findall(english)) <= set(CLOCK_RE.findall(local))


def _ai_translate(text: str, lang: str) -> Optional[str]:
    # Phone numbers, emails and VINs don't go to the model: it sees [phone] etc. and they are put
    # back in its translation (no translation if it dropped or added one). Times, names and
    # amounts are sent as written: the translation must keep every time (_keeps_times).
    sent, held = redact_map(text)
    prompt = (
        f"Translate this text message from a car service desk into {LANG_NAMES[lang]}, in a warm, polite tone. "
        "Keep every time exactly as written (for example 2:15 PM), and keep names and car models as they are. "
        + ("Keep the placeholders [phone], [email] and [vin] exactly as written. " if held else "")
        + f"Reply with the translation only.\n\n{sent}"
    )
    out = call_llm(prompt, timeout=8)
    return restore(out.strip().strip('"').strip(), held) if out else None


_CACHE: Dict[tuple, tuple] = {}  # (English body, lang) -> a checked translation, so preview and send agree


def translate_body(body: str, lang: str, f: Optional[Dict[str, Any]]) -> tuple:
    """(local body, by): by is "AI" for a checked translation, "template" otherwise, None if neither."""
    from workflow.voice import translate_text

    if (body, lang) in _CACHE:
        return _CACHE[(body, lang)]
    for attempt in (lambda: translate_text(body, lang), lambda: _ai_translate(body, lang)):
        try:
            local = attempt()
        except Exception:  # noqa: BLE001 - a failed translation falls through to the next way
            local = None
        if _keeps_times(body, local):
            _CACHE[(body, lang)] = (local, "AI")
            return local, "AI"
    local = from_template(f, lang) if f else None
    return (local, "template") if local else (None, None)


def versions(text_en: str, lang: str, f: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """{sms, app, by} in `lang` (English when lang is "en"); None if no translation can be made."""
    m = LINK_RE.search(text_en or "")
    link = m.group(1) if m else None
    body, asks, named = split_yes(text_en[:m.start()] if m else text_en)
    ok_link = consent_link(text_en)
    said = re.search(r"\bneeds a new ([^.,;]+?)[.,;]", body)
    known = (f or {}).get("part")
    part = named or (known if known and known != "part" else None) or (said.group(1).strip().lower() if said else "part")
    if lang == "en":
        local, by = body, "original"
    elif lang in LANGS:
        local, by = translate_body(body, lang, {**f, "part": part} if f else None)
        if local is None:
            return None
    else:
        return None
    if link:
        local = f"{local} {LINK_LINE[lang].format(link=link)}"
    if not asks:
        return {"sms": local, "app": local, "by": by, "asks": False}
    p = part_name(part, lang)
    return {"sms": f"{local} {yes_line(lang, ok_link)}",
            "app": f"{local} {APP_LINE[lang].format(part=p, approve=APPROVE[lang])}", "by": by, "asks": True}


# ------------------------------------------------------------------ saved per repair order

def _get(key: str, db) -> Optional[str]:
    from models import AppState

    row = db.query(AppState).filter(AppState.key == key).first()
    return row.value if row else None


def _set(key: str, value: str, db) -> None:
    from models import AppState

    row = db.query(AppState).filter(AppState.key == key).first()
    if row:
        row.value = value
    else:
        db.add(AppState(key=key, value=value))
    db.flush()


def customer_lang(ro_id: int, db) -> str:
    return _get(f"customer_lang:{ro_id}", db) or "en"


def set_customer_lang(ro_id: int, lang: str, db) -> None:
    if lang in ("en",) + LANGS and customer_lang(ro_id, db) != lang:
        _set(f"customer_lang:{ro_id}", lang, db)


def repair_ok(ro_id: int, db) -> Optional[str]:
    """When the customer tapped Approve for the found repair (shop time, ISO), or None."""
    return _get(f"repair_ok:{ro_id}", db)


def set_repair_ok(ro_id: int, at_iso: str, db) -> None:
    _set(f"repair_ok:{ro_id}", at_iso, db)


def message_facts(ro, pickup_iso: Optional[str], told: Optional[str], db) -> Dict[str, Any]:
    import clock
    from workflow.views import part_states, vehicle_label

    extra = [p for p in part_states(ro, db)["parts"] if p["state"] != "on_shelf"]
    part = (extra[0].get("category") or extra[0].get("name")) if extra else "part"
    pickup = datetime.fromisoformat(pickup_iso) if pickup_iso else None
    return facts(ro.customer_name, vehicle_label(ro, db), (part or "part").lower(), pickup, ro.promised_at,
                 told, clock.now().date())


def local_for(m, lang: str, db) -> Optional[Dict[str, Any]]:
    """The message in `lang`, made once and saved on the message."""
    saved = dict(m.translations or {})
    if lang in saved:
        return saved[lang]
    v = versions(m.text, lang, m.facts)
    if v is not None and lang != "en":
        saved[lang] = v
        m.translations = saved
        db.flush()
    return v


# ------------------------------------------------------------------ screen text

_SCREEN: Dict[tuple, Optional[str]] = {}  # (text, lang) -> translation, or None when it couldn't be made


def _screen_one(text: str, lang: str) -> Optional[str]:
    from workflow.voice import translate_text

    key = (text, lang)
    if key in _SCREEN:
        return _SCREEN[key]
    try:
        out = translate_text(text, lang)
    except Exception:  # noqa: BLE001 - an untranslated line stays in English
        out = None
    if out is None:
        return None  # not remembered: tried again next time
    _SCREEN[key] = out if _keeps_times(text, out) else None
    return _SCREEN[key]


def translate_many(texts, lang: str):
    """Lines the backend wrote in English (plans, logs, notes), translated for the screen. Each
    comes back translated, or None to keep the English (no key, an error, or a time that changed)."""
    from concurrent.futures import ThreadPoolExecutor

    if lang not in LANGS or not texts:
        return [None] * len(texts or [])
    with ThreadPoolExecutor(max_workers=6) as pool:
        return list(pool.map(lambda t: _screen_one(t, lang), texts))


# ------------------------------------------------------------------ people's names

SARVAM_TRANSLITERATE_URL = "https://api.sarvam.ai/transliterate"
NAME_RE = re.compile(r"^[A-Z][a-z]+(?: [A-Z][a-z]+)*$")  # "Sarah", "Neha Kapoor" (not "Walk-in · Camry")
_NAMES: Dict[tuple, str] = {}


def local_name(name: str, lang: str) -> str:
    """A person's name in the app language's script (Sarah -> சாரா), or as written if it can't be."""
    from config import settings
    import httpx

    if lang not in LANGS or not name or not NAME_RE.match(name) or not settings.SARVAM_API_KEY:
        return name
    key = (name, lang)
    if key not in _NAMES:
        import sarvam_cache

        def ask() -> str:
            resp = httpx.post(SARVAM_TRANSLITERATE_URL, headers={"api-subscription-key": settings.SARVAM_API_KEY},
                              json={"input": name, "source_language_code": "en-IN", "target_language_code": f"{lang}-IN"},
                              timeout=settings.SARVAM_TIMEOUT_SECONDS)
            return (resp.json().get("transliterated_text") or "").strip() if resp.status_code < 400 else ""

        k = sarvam_cache.key(SARVAM_TRANSLITERATE_URL, "en-IN", f"{lang}-IN", name)
        try:
            out = sarvam_cache.fetch("transliterate", k, ask)
        except (httpx.HTTPError, ValueError):
            return name  # not remembered: tried again next time
        _NAMES[key] = out or name
    return _NAMES[key]


def people_names(lang: str, db) -> Dict[str, str]:
    """Every person the apps show (customers, technicians, managers) with their name in `lang`."""
    from concurrent.futures import ThreadPoolExecutor
    from models import User

    names = sorted({n for (n,) in db.query(User.name).all() if NAME_RE.match(n or "")})
    if lang not in LANGS:
        return {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        local = list(pool.map(lambda n: local_name(n, lang), names))
    return {n: l for n, l in zip(names, local) if l != n}
