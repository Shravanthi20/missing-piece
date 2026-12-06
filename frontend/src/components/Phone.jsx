import React, { useCallback, useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { fmtTime } from "../api.js";
import { useShopClock } from "../shopClock.js";
import { chime } from "./sound.js";
import { Logo } from "./Art.jsx";

/**
 * Phone pieces: the status bar on the device frames (the shop's demo time, signal, battery), and
 * slide-down notification banners inside the phone apps, as a real phone shows them.
 */

/** How far the shop clock is from this computer's, in ms (the demo can move it ahead). */
export function useShopOffset() {
  return useShopClock().getTime() - Date.now();
}

/** The shop clock, demo time included: the one clock every screen shares (see shopClock.js). */
export { useShopClock };

/** The top of a phone: the time on the left, a camera notch, signal and battery on the right. */
export function StatusBar() {
  const time = fmtTime(useShopClock()).replace(/\s?[AP]M$/i, "");
  return (
    <div className="statusbar" aria-hidden="true">
      <span className="sb-time">{time}</span>
      <span className="sb-notch" />
      <span className="sb-right">
        <svg width="17" height="11" viewBox="0 0 17 11">
          <rect x="0" y="7" width="3" height="4" rx="1" />
          <rect x="4.5" y="5" width="3" height="6" rx="1" />
          <rect x="9" y="2.5" width="3" height="8.5" rx="1" />
          <rect x="13.5" y="0" width="3" height="11" rx="1" />
        </svg>
        <svg width="15" height="11" viewBox="0 0 15 11">
          <path d="M7.5 2.2c2.2 0 4.2.9 5.7 2.3l1.3-1.3A9.9 9.9 0 0 0 .5 3.2l1.3 1.3a8.1 8.1 0 0 1 5.7-2.3zm0 3.4c1.3 0 2.4.5 3.3 1.3l1.3-1.3a6.5 6.5 0 0 0-9.2 0l1.3 1.3c.9-.8 2-1.3 3.3-1.3zm0 3.4L9.4 7.1a2.7 2.7 0 0 0-3.8 0z" />
        </svg>
        <span className="sb-battery"><i /></span>
      </span>
    </div>
  );
}

/** A phone frame with its status bar; the app runs in the iframe below it. */
export function PhoneFrame({ title, src, frameRef, frameKey, className = "", children }) {
  return (
    <div className={`device device-phone ${className}`}>
      <StatusBar />
      {children || (src && <iframe title={title} ref={frameRef} key={frameKey || src} src={src} />)}
    </div>
  );
}

/**
 * Notification banners that slide down from the top of the phone. push({ title, body, tone })
 * shows one with a chime and a short vibration; it goes after five seconds or on a tap.
 */
export function useBanners(app = "Missing Piece") {
  const [items, setItems] = useState([]);
  const timers = useRef([]);
  useEffect(() => () => timers.current.forEach(clearTimeout), []);
  const push = useCallback((b) => {
    const id = `${Date.now()}-${Math.random()}`;
    setItems((cur) => [{ ...b, id }, ...cur].slice(0, 3));
    chime(b.tone === "bad" || b.tone === "wait" ? "alert" : "ping");
    if (navigator.userActivation?.hasBeenActive) navigator.vibrate?.(b.tone === "bad" ? [80, 60, 80] : 60); // allowed only after a tap
    timers.current.push(setTimeout(() => setItems((cur) => cur.filter((x) => x.id !== id)), 5200));
  }, []);
  const dismiss = (id) => setItems((cur) => cur.filter((x) => x.id !== id));
  const view = (
    <div className="pbanners" aria-live="polite">
      <AnimatePresence initial={false}>
        {items.map((b) => (
          <motion.button
            key={b.id}
            layout
            className={`pbanner pbanner-${b.tone || "ok"}`}
            initial={{ y: -90, opacity: 0, scale: 0.96 }}
            animate={{ y: 0, opacity: 1, scale: 1 }}
            exit={{ y: -70, opacity: 0, transition: { duration: 0.2 } }}
            transition={{ type: "spring", stiffness: 420, damping: 32 }}
            onClick={() => {
              dismiss(b.id);
              b.onOpen?.();
            }}
          >
            <span className="pbanner-icon"><Logo size={18} /></span>
            <span className="pbanner-text">
              <span className="pbanner-app">{app} · now</span>
              <strong>{b.title}</strong>
              {b.body && <small>{b.body}</small>}
            </span>
          </motion.button>
        ))}
      </AnimatePresence>
    </div>
  );
  return [push, view];
}
