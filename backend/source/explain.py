"""
explain(): one plain sentence on why option #1 wins.

Only the scored numbers go to the language model, and the model's sentence is used
only if it is at most 25 words and every number in it comes from those scores.
Otherwise (or with the AI off, slow or failing) a fixed template is used.
"""
import json
import re
from typing import Any, Dict, List, Set, Tuple

from llm import call_llm
from source.options import hours_text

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
        return "No sister store or supplier has this part: a person needs to source it."
    f = _comparison(options)
    top, runner = f["top"], f["runner"]
    if top.get("eta_hours") is None:
        return "No source has a confirmed delivery time: call to confirm before approving."
    if runner is None:
        return f"The only source with the part: arrives in {hours_text(top['eta_hours'])} for ${top['total']:,.0f} in total."
    if runner.get("eta_hours") is None:
        return f"Lowest total at ${top['total']:,.0f}; {runner['source']} has not given a delivery time."
    sooner, saves = f["hours_sooner"], f["saves"]
    if sooner > 0 and saves > 0:
        return f"Arrives {hours_text(sooner)} sooner and saves ${saves:,.0f}."
    if saves > 0 and sooner < 0:
        return f"Saves ${saves:,.0f} overall, even though it arrives {hours_text(-sooner)} later."
    if saves > 0:
        return f"Same arrival time and saves ${saves:,.0f}."
    if sooner > 0:
        return f"Same total cost, and arrives {hours_text(sooner)} sooner."
    return f"Lowest total cost at ${top['total']:,.0f}."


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


def ai_sentence_ok(text: str, options: List[Dict[str, Any]]) -> bool:
    if not text or len(text.split()) > MAX_WORDS:
        return False
    allowed = _allowed_numbers(options, _comparison(options))
    return all(round(n, 2) in allowed for n in _numbers_in(text))


def _prompt(options: List[Dict[str, Any]]) -> str:
    facts = _comparison(options)
    rows = [
        {
            "rank": o["rank"],
            "source": o["source"],
            "eta_hours": o.get("eta_hours"),
            "part_and_delivery": o["part_and_delivery"],
            "idle_bay_cost": o["idle_bay_cost"],
            "wait_cost": o["wait_cost"],
            "total": o["total"],
        }
        for o in options[:3]
    ]
    return (
        "You explain a parts-sourcing decision to a car dealership service manager. "
        "Options are already ranked by total cost; do not re-rank or recompute anything. "
        f"In one sentence of at most {MAX_WORDS} words, say why rank 1 wins. "
        "Use only numbers that appear below, written exactly as given. No preamble.\n\n"
        f"Options: {json.dumps(rows)}"
        + (
            f"\nRank 1 arrives {facts['hours_sooner']} hours sooner than rank 2 and saves {facts['saves']} dollars."
            if facts["hours_sooner"] is not None
            else "\nRank 2 has no confirmed delivery time."
        )
    )


def explain(options: List[Dict[str, Any]]) -> Tuple[str, str]:
    """Return (sentence, "AI" | "template")."""
    if len(options) < 2 or options[0].get("eta_hours") is None:
        return template_reason(options), "template"
    text = call_llm(_prompt(options))
    if text:
        text = text.strip().strip('"').strip()
        if ai_sentence_ok(text, options):
            return text, "AI"
    return template_reason(options), "template"
