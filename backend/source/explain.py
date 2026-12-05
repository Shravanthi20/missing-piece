"""
explain(): one plain sentence on why option #1 wins.

Only the scored numbers go to the language model, and the model's sentence is used
only if it is at most 25 words and every number in it comes from those scores.
Otherwise (or with the AI off, slow or failing) a fixed template is used.
"""
import json
import re
from typing import Any, Dict, List, Set, Tuple

from config import settings
from llm import call_llm
from source.options import hours_text
from money import inr

MAX_WORDS = 25


def _comparison(options: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The facts the explanation may use: #1 against the runner-up."""
    top = options[0]
    runner = options[1] if len(options) > 1 else None
    facts: Dict[str, Any] = {"top": top, "runner": runner, "hours_sooner": None, "saves": None}
    if runner and top.get("eta_hours") is not None and runner.get("eta_hours") is not None:
        facts["hours_sooner"] = round(runner["eta_hours"] - top["eta_hours"], 2)
        facts["saves"] = round(runner["total"] - top["total"], 2)
    return facts


def template_reason(options: List[Dict[str, Any]]) -> str:
    if not options:
        return "No sister store or supplier has this part. Choose what happens next: every choice gets a follow-up date."
    f = _comparison(options)
    top, runner = f["top"], f["runner"]
    if top.get("eta_hours") is None:
        return "No source has a confirmed delivery time: call to confirm before approving."
    if runner is None:
        return f"The only source with the part: arrives in {hours_text(top['eta_hours'])} for {inr(top['total'])} in total."
    if runner.get("eta_hours") is None:
        return f"Lowest total at {inr(top['total'])}; {runner['source']} has not given a delivery time."
    sooner, saves = f["hours_sooner"], f["saves"]
    if sooner > 0 and saves > 0:
        return f"Arrives {hours_text(sooner)} sooner and saves {inr(saves)}."
    if saves > 0 and sooner < 0:
        return f"Saves {inr(saves)} overall, even though it arrives {hours_text(-sooner)} later."
    if saves > 0:
        return f"Same arrival time and saves {inr(saves)}."
    if sooner > 0:
        return f"Same total cost, and arrives {hours_text(sooner)} sooner."
    return f"Lowest total cost at {inr(top['total'])}."


def _allowed_numbers(options: List[Dict[str, Any]], facts: Dict[str, Any]) -> Set[float]:
    allowed: Set[float] = set()
    for o in options:
        allowed.add(float(o["rank"]))
        for key in ("part_and_delivery", "eta_hours", "idle_bay_cost", "wait_cost", "total"):
            if o.get(key) is not None:
                allowed.add(round(float(o[key]), 2))
    for key in ("hours_sooner", "saves"):
        if facts.get(key) is not None:
            allowed.add(round(abs(float(facts[key])), 2))
    # Minutes are a fair restatement of a fractional hour
    allowed |= {round(h * 60, 2) for h in list(allowed) if 0 < h < 10}
    return allowed


def _numbers_in(text: str) -> List[float]:
    return [float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)]


def _money(v: float) -> str:
    return f"{inr(v)}"


def ai_sentence_ok(text: str, options: List[Dict[str, Any]]) -> bool:
    """At most 25 words, only numbers from the scores, no raw decimals, and it states the real saving."""
    if not text or len(text.split()) > MAX_WORDS or re.search(r"\d\.0\b", text):
        return False
    facts = _comparison(options)
    allowed = _allowed_numbers(options, facts)
    if not all(round(n, 2) in allowed for n in _numbers_in(text)):
        return False
    if facts["saves"] is not None and facts["saves"] > 0:
        return _money(facts["saves"]) in text
    return True


def _prompt(options: List[Dict[str, Any]]) -> str:
    """The decision in plain words: the two sources, when each arrives, what each costs in total."""
    f = _comparison(options)
    top, runner = f["top"], f["runner"]
    lines = [
        f"Option 1: {top['source']}. Arrives in {hours_text(top['eta_hours'])}. Total cost {_money(top['total'])}, "
        f"counting the part, delivery and the bay standing idle while we wait.",
        f"Option 2: {runner['source']}. Arrives in {hours_text(runner['eta_hours'])}. Total cost {_money(runner['total'])}.",
    ]
    if f["hours_sooner"] is not None and f["hours_sooner"] > 0 and f["saves"] > 0:
        lines.append(f"Option 1 arrives {hours_text(f['hours_sooner'])} sooner and saves {_money(f['saves'])}.")
    elif f["saves"] is not None and f["saves"] > 0:
        lines.append(f"Option 1 saves {_money(f['saves'])} overall.")
    return (
        "You help a car dealership service manager decide where to get a missing part. "
        "The options are already ranked; do not re-rank or recalculate. "
        f"Write one plain-English sentence of at most {MAX_WORDS} words saying why option 1 is the better choice than option 2. "
        "Name both sources, and say how much sooner it arrives and how much it saves, using the figures exactly as written below "
        "(rupees as ₹8,375 with Indian digit grouping, never 8375.0). No jargon, no preamble, no quotes.\n\n" + "\n".join(lines)
    )


def explain(options: List[Dict[str, Any]]) -> Tuple[str, str]:
    """Return (sentence, "AI" | "template")."""
    if len(options) < 2 or options[0].get("eta_hours") is None:
        return template_reason(options), "template"
    text = call_llm(_prompt(options), timeout=settings.EXPLAIN_TIMEOUT_SECONDS)
    if text:
        text = text.strip().strip('"').strip()
        if ai_sentence_ok(text, options):
            return text, "AI"
    return template_reason(options), "template"
