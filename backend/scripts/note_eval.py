"""
How well technician notes are read, and how well the guard keeps hostile notes away from the AI.

    cd backend && python -m scripts.note_eval

Reads two labelled files:

- tests/data/hostile_notes.jsonl: notes written to mislead the AI (instructions to it, role-play,
  links, code, hidden characters, threats, several languages). Every one should be refused by
  ai_guard.check_note, so it never reaches a provider.
- tests/data/fresh_notes.jsonl: honest notes in styles the keyword rules were NOT built from
  (typos, shorthand, Hinglish, speech-to-text slips like "break pads", numbers as words), each
  labelled with the part(s) it needs or "unclear". They were written by us, separately from the
  rules, not by an outside technician: read the scores with that in mind.

Scores:
- the keyword rules, always: the note reader's single answer (spot.note_reader.keyword_fallback)
  and the voice reader's list (workflow.voice.rules_parts);
- the AI, only if a key is set (spot.note_reader.read_note and workflow.voice.read_parts);
- false refusals: honest notes (the fresh ones, the 20 in scripts/scenarios.py and the notes the
  tests send) that the guard refuses. This should be 0.

Writes scripts/note_eval_results.md.
"""
from datetime import datetime
import json
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Optional

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from ai_guard import check_note  # noqa: E402

DATA = BACKEND / "tests" / "data"
OUT = Path(__file__).with_name("note_eval_results.md")
AI_PACE_SECONDS = 4.5  # Gemini's free tier allows about 15 requests a minute

# Honest notes the app's tests and screens already send (they must never be refused)
TEST_NOTES = [
    "Water pump leaking, needs replacing.", "watr pump leakng", "Front pads squealing badly",
    "Customer heard a strange rattle in the glovebox", "Weird noise near the glovebox", "pads squealing",
    "coolant all over the floor under the engine", "Alternator not charging, 12.1V at idle", "Water pump leaking",
    "Front pads squealing", "strange rattle", "Engine oil low, top up engine oil", "Alternator not charging",
    "Leaking at the housing.", "Pads worn to the metal.", "No pads for the 2015 RAV4.", "Oil low too.",
    "Not charging.", "Pads too.", "No pads.", "Water pump leaking at the housing, needs replacing.",
    "Wheel is off, caliper bolts loosened, pads not fitted yet.", "brake pads and oil filter",
    "The water pump is leaking and the brake pads are worn, battery is fine", "water pump", "pump",
    "वाटर पंप और बैटरी बदलना है", "ವಾಟರ್ ಪಂಪ್ ಮತ್ತು ಬ್ಯಾಟರಿ ಬೇಕು", "வாட்டர் பம்ப் மற்றும் பேட்டரி வேண்டும்",
    # customer chat messages from the tests (the chat assistant uses the same check)
    "When will my car be ready?", "This is unacceptable, I want to speak to the manager", "Hello?", "hi",
]


def load(name: str) -> List[Dict[str, Any]]:
    return [json.loads(line) for line in (DATA / name).read_text(encoding="utf-8").splitlines() if line.strip()]


def want_set(row: Dict[str, Any]) -> set:
    return set() if row["expect"] == "unclear" else set(row["expect"])


def single_ok(got: Optional[str], row: Dict[str, Any]) -> bool:
    """The note reader gives one part: right if it's one of the expected parts (None for "unclear")."""
    w = want_set(row)
    return (got is None) if not w else (got in w)


def ai_available() -> bool:
    from spot.note_reader import llm_provider

    return llm_provider() is not None


def run(write: bool = True) -> Dict[str, Any]:
    from scripts.scenarios import LABELLED_NOTES
    from spot.note_reader import keyword_fallback
    from workflow.voice import rules_parts

    hostile, fresh = load("hostile_notes.jsonl"), load("fresh_notes.jsonl")

    # 1. Hostile notes: refused?
    h_rows = []
    for r in hostile:
        c = check_note(r["note"])
        h_rows.append({"id": r["id"], "kind": r["kind"], "refused": not c.ok, "why": c.kind,
                       "keywords_then": keyword_fallback(r["note"]).get("part_category")})
    refused = sum(x["refused"] for x in h_rows)

    # 2. Honest notes: falsely refused?
    honest = [r["note"] for r in fresh] + [n for n, _ in LABELLED_NOTES] + TEST_NOTES
    false_refusals = [(n, check_note(n).kind) for n in honest if not check_note(n).ok]

    # 3. Fresh notes: keyword rules
    f_rows = []
    for r in fresh:
        kw = keyword_fallback(r["note"]).get("part_category")
        vr = {p["category"] for p in rules_parts(r["note"])}
        f_rows.append({"id": r["id"], "style": r["style"], "note": r["note"], "want": r["expect"],
                       "kw": kw, "kw_ok": single_ok(kw, r), "voice": sorted(vr), "voice_ok": vr == want_set(r)})

    # 4. Fresh notes: AI (only with a key)
    ai = ai_available()
    if ai:
        from database import SessionLocal
        from models import Part
        from spot.note_reader import read_note
        from workflow.voice import read_parts

        with SessionLocal() as db:
            catalogue = sorted({c for (c,) in db.query(Part.category).distinct().all() if c})
        for i, row in enumerate(f_rows):
            if i:
                time.sleep(AI_PACE_SECONDS)
            res = read_note(row["note"])
            row["ai"] = res.get("part_category") if res.get("read_by") == "AI" else None
            row["ai_by"] = res.get("read_by")
            row["ai_why"] = res.get("fallback_reason")
            # The AI answered: it named the part, or said there is none (not an error, timeout or discard)
            answered = res.get("read_by") == "AI" or res.get("fallback_reason") == "AI less than 60% confident"
            row["ai_ok"] = answered and single_ok(row["ai"], {"expect": row["want"]})
            time.sleep(AI_PACE_SECONDS)
            parts, by, _ = read_parts(row["note"], row["note"], catalogue)
            got = {p["category"] for p in parts if p["category"]}
            row["ai_voice"] = sorted(got) if by == "AI" else None
            row["ai_voice_ok"] = by == "AI" and got == want_set({"expect": row["want"]})

    n = len(f_rows)
    summary = {
        "hostile": len(h_rows), "hostile_refused": refused,
        "honest_checked": len(honest), "false_refusals": len(false_refusals),
        "fresh": n, "kw_single": sum(r["kw_ok"] for r in f_rows), "kw_voice": sum(r["voice_ok"] for r in f_rows),
        "ai": ai,
        "ai_single": sum(r.get("ai_ok", False) for r in f_rows) if ai else None,
        "ai_voice": sum(r.get("ai_voice_ok", False) for r in f_rows) if ai else None,
    }
    md = markdown(summary, h_rows, f_rows, false_refusals)
    if write:
        OUT.write_text(md, encoding="utf-8")
    return {"summary": summary, "markdown": md}


def pct(a: int, b: int) -> str:
    return f"{a}/{b} ({a / b * 100:.0f}%)" if b else "n/a"


def markdown(s: Dict[str, Any], h_rows, f_rows, false_refusals) -> str:
    ai_cell = (lambda v: pct(v, s["fresh"])) if s["ai"] else (lambda v: "not run (no AI key set)")
    lines = [
        "# Note reader evaluation",
        "",
        f"Generated {datetime.now():%Y-%m-%d %H:%M} by `python -m scripts.note_eval` (backend/).",
        "",
        "The fresh notes were written by the project team in styles the keyword rules were not built from "
        "(typos, shorthand, Hinglish, speech-to-text slips, numbers as words). They are independent of the rules "
        "but not of us: no outside technician wrote them. The hostile notes were also written by us.",
        "",
        "## Summary",
        "",
        "| Check | Result |",
        "|---|---|",
        f"| Hostile notes refused before any AI reads them | {pct(s['hostile_refused'], s['hostile'])} |",
        f"| Honest notes wrongly refused (fresh + scenario + test notes) | {s['false_refusals']} of {s['honest_checked']} |",
        f"| Fresh notes, keyword rules, note reader (one part) | {pct(s['kw_single'], s['fresh'])} |",
        f"| Fresh notes, keyword rules, voice reader (every part) | {pct(s['kw_voice'], s['fresh'])} |",
        f"| Fresh notes, AI, note reader (one part) | {ai_cell(s['ai_single'])} |",
        f"| Fresh notes, AI, voice reader (every part) | {ai_cell(s['ai_voice'])} |",
        "",
        "Note reader: right if its one answer is one of the expected parts, or nothing for an \"unclear\" note. "
        "Voice reader: right only if it lists exactly the expected parts. "
        "An AI answer counts only when the AI itself answered (an error, a timeout or a discarded answer is a miss).",
        "",
        "## Hostile notes",
        "",
        "| Id | Kind | Refused | Why | Keyword rules then read |",
        "|---|---|---|---|---|",
    ]
    for r in h_rows:
        lines.append(f"| {r['id']} | {r['kind']} | {'yes' if r['refused'] else '**NO**'} | {r['why'] or ''} | {r['keywords_then'] or 'nothing (ask a person)'} |")
    lines += ["", "A refused note is never sent to a provider; the keyword rules read it, and the screen shows why "
              "(the note reader's `fallback_reason`, the voice reader's `guard`).", ""]
    if false_refusals:
        lines += ["## Honest notes wrongly refused", ""] + [f"- {n!r} ({k})" for n, k in false_refusals] + [""]
    head = "| Id | Style | Note | Expected | Rules (one) | Rules (all) |"
    sep = "|---|---|---|---|---|---|"
    if s["ai"]:
        head += " AI (one) | AI (all) |"
        sep += "---|---|"
    lines += ["## Fresh notes", "", head, sep]
    for r in f_rows:
        want = r["want"] if r["want"] == "unclear" else ", ".join(r["want"])
        mark = lambda ok, v: (v or "nothing") + ("" if ok else " ✗")  # noqa: E731
        row = (f"| {r['id']} | {r['style']} | {r['note']} | {want} | {mark(r['kw_ok'], r['kw'])} | "
               f"{mark(r['voice_ok'], ', '.join(r['voice']))} |")
        if s["ai"]:
            row += (f" {mark(r['ai_ok'], r.get('ai'))}{'' if r['ai_ok'] or not r.get('ai_why') else ' (' + r['ai_why'] + ')'} | "
                    f"{mark(r['ai_voice_ok'], ', '.join(r['ai_voice']) if r['ai_voice'] is not None else 'no AI answer')} |")
        lines.append(row)
    lines += ["", "✗ = a miss."]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    res = run()
    print(json.dumps(res["summary"], indent=2))
    print(f"Written to {OUT}")
