import React, { useEffect, useRef, useState } from "react";

const reduceMotion = () => window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

/** A number that rolls smoothly to its new value. `format` turns the number into text. */
export function AnimatedNumber({ value, format = (n) => Math.round(n).toLocaleString(), ms = 600 }) {
  const [shown, setShown] = useState(value ?? 0);
  const from = useRef(value ?? 0);
  useEffect(() => {
    if (value == null) return undefined;
    if (reduceMotion() || from.current === value) {
      from.current = value;
      setShown(value);
      return undefined;
    }
    const start = performance.now();
    const begin = from.current;
    let raf;
    const tick = (t) => {
      const k = Math.min(1, (t - start) / ms);
      const v = begin + (value - begin) * (1 - Math.pow(1 - k, 3));
      setShown(v);
      if (k < 1) raf = requestAnimationFrame(tick);
      else from.current = value;
    };
    raf = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(raf);
      from.current = value;
    };
  }, [value, ms]);
  return <span className="num">{format(shown)}</span>;
}

/** A checkmark that draws itself, for the moment a fix is approved. */
export function DrawnCheck({ size = 44 }) {
  return (
    <svg className="drawn-check" width={size} height={size} viewBox="0 0 52 52" aria-hidden="true">
      <circle className="drawn-check-ring" cx="26" cy="26" r="23" />
      <path className="drawn-check-tick" d="M15 27l7 7 15-16" />
    </svg>
  );
}

/** Shimmering placeholder blocks while data loads. */
export function Skeleton({ lines = 3, tall = false }) {
  return (
    <div className={`skel ${tall ? "skel-tall" : ""}`} aria-hidden="true">
      {Array.from({ length: lines }, (_, i) => (
        <span key={i} style={{ width: `${92 - i * 14}%` }} />
      ))}
    </div>
  );
}

/**
 * A soft light that follows the pointer across any element with class "spot".
 * One listener for the whole page; it only sets two CSS variables on the card under the pointer.
 */
export function useSpotlight() {
  useEffect(() => {
    if (reduceMotion()) return undefined;
    const move = (e) => {
      const el = e.target.closest?.(".spot");
      if (!el) return;
      const r = el.getBoundingClientRect();
      el.style.setProperty("--mx", `${e.clientX - r.left}px`);
      el.style.setProperty("--my", `${e.clientY - r.top}px`);
    };
    document.addEventListener("pointermove", move, { passive: true });
    return () => {
      document.removeEventListener("pointermove", move);
    };
  }, []);
}

/**
 * Words rise into place one after another. `parts` lets one headline mix styles, e.g.
 * [{ text: "Bay 3 is waiting" }, { text: "for a water pump.", className: "soft" }].
 * The animation replays only when the words change.
 */
export function RevealText({ parts, step = 0.055, delay = 0 }) {
  let i = 0;
  const key = parts.map((p) => p.text).join("|");
  return (
    <span className="reveal-text" key={key} aria-label={parts.map((p) => p.text).join(" ")}>
      {parts.map((p, pi) => (
        <span key={pi} className={p.className} aria-hidden="true">
          {p.text.split(" ").map((w, wi) => {
            const d = delay + step * i++;
            return (
              <React.Fragment key={wi}>
                <span className="word" style={{ animationDelay: `${d}s` }}>
                  {w}
                </span>{" "}
              </React.Fragment>
            );
          })}
        </span>
      ))}
    </span>
  );
}

/** A ripple from the exact point you press on any button with class "btn". */
export function useRipple() {
  useEffect(() => {
    if (reduceMotion()) return undefined;
    const down = (e) => {
      const btn = e.target.closest?.(".btn, .bay-card, .preset");
      if (!btn || btn.disabled) return;
      const r = btn.getBoundingClientRect();
      const size = Math.max(r.width, r.height) * 2;
      const dot = document.createElement("span");
      dot.className = "ripple";
      dot.style.width = dot.style.height = `${size}px`;
      dot.style.left = `${e.clientX - r.left - size / 2}px`;
      dot.style.top = `${e.clientY - r.top - size / 2}px`;
      btn.appendChild(dot);
      dot.addEventListener("animationend", () => dot.remove(), { once: true });
    };
    document.addEventListener("pointerdown", down);
    return () => document.removeEventListener("pointerdown", down);
  }, []);
}
