import { useEffect, useState } from "react";
import { apiUrl, demoHeaders, setPresentationRunning } from "./api.js";

/**
 * The shop clock, one for every screen. The demo moves the shop's time (reset, skip ahead, a
 * finished job); every screen must show the same minute, and move in the same tick.
 *
 * One offset (shop time minus this computer's time) is kept per window. It is read from the
 * server every few seconds, and set at once from any answer that carries it (api.js passes on
 * every `shop_offset_seconds` it sees). A change is sent to every other window and frame of the
 * app on this computer, so the three panels of the live view change together.
 *
 * While the guided walkthrough runs, the server holds the clock (paused): every screen then shows
 * that one time, unmoving, until a step moves it.
 */
const REFRESH_MS = 5000;
const listeners = new Set();
let offsetMs = null; // null until the first answer
let pausedAtMs = null; // the shop time the clock is held at, while paused
let channel = null;

try {
  channel = new BroadcastChannel("mp-shop-clock");
  channel.onmessage = (e) => apply(e.data, false);
} catch {
  /* no BroadcastChannel: each window still reads the server every few seconds */
}

function apply(reading, share) {
  const { ms, at } = reading || {};
  if (typeof ms !== "number" || Number.isNaN(ms)) return;
  if (at != null) {
    if (pausedAtMs !== null && Math.abs(at - pausedAtMs) < 1000) return;
  } else if (pausedAtMs === null && offsetMs !== null && Math.abs(ms - offsetMs) < 1000) return;
  offsetMs = ms;
  pausedAtMs = at ?? null;
  if (share) channel?.postMessage({ ms, at: pausedAtMs });
  listeners.forEach((fn) => fn());
}

function reading(seconds, paused) {
  const ms = Math.round(seconds * 1000);
  // A held clock is always on a whole minute: snap to it (the offset comes in whole seconds, a little late)
  return { ms, at: paused ? Math.round((Date.now() + ms) / 60000) * 60000 : null };
}

/** The server said where the shop clock is (seconds ahead of real time), and whether it's held. */
export function setShopOffset(seconds, paused = false) {
  apply(reading(seconds, paused), true);
}

async function load() {
  try {
    const res = await fetch(apiUrl("/system/status"), { headers: demoHeaders() });
    const locked = res.headers.get("X-Demo-Locked");
    if (locked !== null) setPresentationRunning(locked === "1");
    if (res.ok) {
      const s = await res.json();
      apply(reading(s.shop_offset_seconds || 0, !!s.shop_clock_paused), false);
    }
  } catch {
    /* offline: keep the last offset */
  }
}

let timer = null;
function start() {
  if (timer) return;
  load();
  timer = setInterval(load, REFRESH_MS);
  // A demo reset reloads the day: read the clock again at once
  try {
    new BroadcastChannel("mp-demo-reset").onmessage = () => load();
  } catch {
    /* noop */
  }
}

/** The shop's time now, in ms. */
export function shopNowMs() {
  return pausedAtMs ?? Date.now() + (offsetMs || 0);
}

/** True while the walkthrough holds the shop clock. */
export function shopClockPaused() {
  return pausedAtMs !== null;
}

/** The shop clock; the component re-renders when the minute changes or the clock jumps
 * (with `everyMs`, also that often, for a ticking countdown). */
export function useShopClock(everyMs = 0) {
  const [, setTick] = useState(0);
  useEffect(() => {
    start();
    const bump = () => setTick((n) => n + 1);
    listeners.add(bump);
    let minute = Math.floor(shopNowMs() / 60000);
    const t = setInterval(() => {
      const m = Math.floor(shopNowMs() / 60000);
      if (m !== minute) {
        minute = m;
        bump();
      }
    }, 1000);
    const fast = everyMs > 0 && everyMs < 60000 ? setInterval(bump, everyMs) : null;
    return () => {
      listeners.delete(bump);
      clearInterval(t);
      if (fast) clearInterval(fast);
    };
  }, [everyMs]);
  return new Date(shopNowMs());
}

/** True once the first reading arrived (until then the time shown would be the computer's). */
export function shopClockReady() {
  return offsetMs !== null;
}
