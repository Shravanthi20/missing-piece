"""
End-to-end test of the presenter walkthrough (Live view, "Watch the automation").

It opens the Live view, starts the walkthrough (step 1 resets the demo), and answers every live
choice and manual step with the usual answer (→). Each of the 30 steps must reach its end, the
walkthrough must never stop with an error, and the end card must appear. Run it several times in a
row with --runs; it exits non-zero if any run fails.

Needs a running backend and frontend (with the AI on and a public APP_URL that answers, as the
walkthrough's own check requires), and Playwright for Python:

    python -m venv .e2e && .e2e/bin/pip install playwright && .e2e/bin/playwright install chromium
    .e2e/bin/python e2e/presenter_walkthrough.py --url http://localhost:5173 --runs 3 --shots e2e/shots
"""
import argparse
import re
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

STEP_TIMEOUT = 240  # seconds a single step may take (clock skips, the AI read, re-plans)
STEPS = 30  # the walkthrough's steps (LiveView.jsx)

# The caption's text column on a 1280 px wide screen: 1280 - padding 48 - gaps 40 - act 210 - keys 280
CAPTION_WIDTH_AT_1280 = 700
CUT_OFF = """(limit) => [...document.querySelectorAll('.live-cap-text strong, .live-cap-text span')].map((e) => {
  const probe = document.createElement('span');
  const cs = getComputedStyle(e);
  probe.style.cssText = 'position:fixed;left:-9999px;top:0;white-space:nowrap;font:' + cs.font + ';letter-spacing:' + cs.letterSpacing;
  probe.textContent = e.textContent;
  document.body.appendChild(probe);
  const w = probe.getBoundingClientRect().width;
  probe.remove();
  return w > limit ? e.textContent : null;
}).filter(Boolean)"""


def run_once(page, run: int, shots: Path, shot_steps) -> dict:
    page.goto(page.url.split("#")[0] + "#/live")
    for attempt in (1, 2):
        page.get_by_role("button", name="Watch the automation").wait_for(timeout=60_000)
        time.sleep(3)
        page.get_by_role("button", name="Watch the automation").click()
        try:
            page.locator(".live-cap").wait_for(timeout=30_000)
            break
        except Exception:  # noqa: BLE001 - a cold dev server reloads the page once while it bundles
            if attempt == 2:
                raise
            print(f"  [{run}] the page reloaded before the walkthrough started; starting it again", flush=True)
            page.reload()
    result = {n: "not reached" for n in range(1, STEPS + 1)}
    cut = {}  # step -> captions that wouldn't fit on one line at 1280 px
    current, started, last_text = 0, time.time(), ""

    def verdict(step):
        return f"FAIL: caption cut off at 1280 px: {' / '.join(cut[step])[:200]}" if step in cut else "pass"

    while True:
        time.sleep(1)
        bar = page.locator(".live-cap")
        try:
            text = bar.inner_text(timeout=5000).replace("\n", " | ") if bar.count() else ""
        except Exception:  # noqa: BLE001 - the bar re-renders between reads
            continue
        if "The walkthrough stopped" in text or "fix this first" in text:
            if current:
                result[current] = f"FAIL: {text[:200]}"
            page.screenshot(path=str(shots / f"run{run}-error.png"))
            return {"steps": result, "end": False, "error": text}
        if "That's the automation" in text:
            if current:
                result[current] = verdict(current)
            time.sleep(3)
            card = page.locator(".live-endcard")
            page.screenshot(path=str(shots / f"run{run}-end.png"))
            return {"steps": result, "end": card.count() > 0, "end_card": card.inner_text() if card.count() else "", "error": None}
        m = re.search(r"Step (\d+) of (\d+)", text)
        if not m:
            if time.time() - started > STEP_TIMEOUT:
                return {"steps": result, "end": False, "error": "the walkthrough never started"}
            continue
        n = int(m.group(1))
        if n != current:
            if current:
                result[current] = verdict(current)  # it moved on without an error
            current, started = n, time.time()
            result[n] = "running"
        if time.time() - started > STEP_TIMEOUT:
            result[n] = f"FAIL: still running after {STEP_TIMEOUT}s: {text[:160]}"
            page.screenshot(path=str(shots / f"run{run}-timeout.png"))
            return {"steps": result, "end": False, "error": "timeout"}
        busy = "Working…" in text
        if text != last_text:
            print(f"  [{run}] step {n}: {text[:150]}", flush=True)
            last_text = text
            try:
                for line in page.evaluate(CUT_OFF, CAPTION_WIDTH_AT_1280):
                    if line not in cut.setdefault(n, []):
                        cut[n].append(line)
                if not cut.get(n):
                    cut.pop(n, None)
            except Exception:  # noqa: BLE001 - the bar re-rendered mid-read: checked on the next change
                pass
        if not busy:
            # The step finished (or waits for a live choice): the usual answer is →
            time.sleep(3)
            if n in shot_steps:
                name = f"run{run}-step{n}-choice.png" if "Live choice" in text else f"run{run}-step{n}.png"
                page.screenshot(path=str(shots / name))
            page.keyboard.press("ArrowRight")
            time.sleep(1.5)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--url", default="http://localhost:5173")
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--shots", default="e2e/shots")
    ap.add_argument("--shot-steps", default="14,20,27,30")
    args = ap.parse_args()
    shots = Path(args.shots)
    shots.mkdir(parents=True, exist_ok=True)
    shot_steps = {int(x) for x in args.shot_steps.split(",") if x}
    all_ok = True
    with sync_playwright() as p:
        opts = {"headless": True, "args": ["--autoplay-policy=no-user-gesture-required"]}
        try:
            browser = p.chromium.launch(**opts)
        except Exception:  # noqa: BLE001 - Playwright's own browser isn't installed: use Google Chrome
            browser = p.chromium.launch(channel="chrome", **opts)
        for run in range(1, args.runs + 1):
            page = browser.new_page(viewport={"width": 1920, "height": 1080})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(args.url)
            print(f"Run {run}", flush=True)
            out = run_once(page, run, shots, shot_steps)
            ok = out["end"] and all(v == "pass" for v in out["steps"].values()) and not errors
            all_ok &= ok
            for n, v in out["steps"].items():
                print(f"  step {n:2d}: {v}")
            print(f"  end card: {'yes' if out['end'] else 'NO'}" + (f" · {out.get('end_card', '').replace(chr(10), ' | ')}" if out["end"] else ""))
            if out.get("error"):
                print(f"  stopped: {out['error'][:300]}")
            if errors:
                print(f"  page errors: {errors[:3]}")
            print(f"Run {run}: {'PASS' if ok else 'FAIL'}", flush=True)
            page.close()
        browser.close()
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
