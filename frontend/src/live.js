// Live updates: one Server-Sent Events stream (GET /stream) per browser tab. The server sends a new
// version number whenever something is saved; every screen listening here then refreshes at once.
// Screens keep polling as before, so a dropped stream only means waiting for the next poll.
//
// One stream per tab, not per frame: the Live view shows the apps in frames, and over HTTP/1.1 a
// browser opens at most 6 connections to a server. A stream per frame would leave too few for the
// apps' own requests, so frames from the same site share their top window's stream.
import { apiUrl } from "./api.js";

function makeHub() {
  const subs = new Set();
  let source = null;
  let seen = null; // the last version this tab saw; kept across reconnects

  const fire = () => {
    for (const fn of [...subs]) {
      try {
        fn();
      } catch {
        subs.delete(fn); // a closed frame's listener
      }
    }
  };

  const open = () => {
    if (source || typeof EventSource === "undefined") return;
    source = new EventSource(apiUrl("/stream"));
    source.onmessage = (e) => {
      const first = seen === null;
      if (e.data === seen) return;
      seen = e.data;
      if (!first) fire(); // the screens fetched their data when they opened
    };
    // On an error the browser reconnects by itself (the server asks for 1 second); polling covers the gap
  };

  const close = () => {
    if (source) source.close();
    source = null;
  };

  return {
    subscribe(fn) {
      subs.add(fn);
      open();
      return () => {
        subs.delete(fn);
        if (!subs.size) close();
      };
    },
  };
}

function hub() {
  if (typeof window === "undefined") return null;
  let top = window;
  try {
    if (window.top && window.top !== window && window.top.location.origin === window.location.origin) top = window.top;
  } catch {
    top = window; // a frame inside another site: its own stream
  }
  if (!top.__mpLive) top.__mpLive = makeHub();
  return top.__mpLive;
}

/** Calls `fn` whenever the server saves a change. Returns a function that stops listening. */
export function onLiveChange(fn) {
  const h = hub();
  return h ? h.subscribe(fn) : () => {};
}
