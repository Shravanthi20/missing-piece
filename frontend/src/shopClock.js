import { useEffect, useState } from "react";

/**
 * The shop clock, one for every screen. The demo moves the shop's time (reset, skip ahead, a
 * finished job); every screen must show the same minute, and move in the same tick.
 *
 * One offset (shop time minus this computer's time) is kept per window. It is read from the
 * server every few seconds, and set at once from any answer that carries it (api.js passes on
 * every `shop_offset_seconds` it sees). A change is sent to every other window and frame of the
 * app on this computer, so the three panels of the live view change together.
 */
const REFRESH_MS = 5000;
const listeners = new Set();
let offsetMs = null; // null until the first answer
let channel = null;

try {
  channel = new BroadcastChannel("mp-shop-clock");
  channel.onmessage = (e) => apply(e.data, false);
} catch {
  /* no BroadcastChannel: each window still reads the server every few seconds */
}

function apply(ms, share) {
  if (typeof ms !== "number" || Number.isNaN(ms)) return;
  if (offsetMs !== null && Math.abs(ms - offsetMs) < 1000) return;
  offsetMs = ms;
  if (share) channel?.postMessage(ms);
  listeners.forEach((fn) => fn());
}

/** The server said where the shop clock is (seconds ahead of real time). */
export function setShopOffset(seconds) {
  apply(Math.round(seconds * 1000), true);
}

async function load() {
  try {
    const res = await fetch("/system/status");
    if (res.ok) apply(((await res.json()).shop_offset_seconds || 0) * 1000, false);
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
  return Date.now() + (offsetMs || 0);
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
