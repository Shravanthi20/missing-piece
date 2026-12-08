import { useCallback, useEffect, useRef, useState } from "react";
import { onLiveChange } from "./live.js";

// After a live signal, a screen refreshes at most this often (a burst of changes is one refresh)
const LIVE_MIN_GAP_MS = 700;

/**
 * Calls `fn` now and every `ms` milliseconds; returns { data, error, loading, refresh }.
 * A polling screen (ms > 0) also refreshes as soon as the server saves a change (see live.js).
 */
export function usePolling(fn, ms, deps = []) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const fnRef = useRef(fn);
  fnRef.current = fn;

  const refresh = useCallback(async () => {
    try {
      const result = await fnRef.current();
      setData(result);
      setError("");
      return result;
    } catch (err) {
      setError(err.message || "Could not reach the Missing Piece API");
      return null;
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    refresh();
    if (!ms) return undefined;
    const t = setInterval(refresh, ms);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refresh, ms, ...deps]);

  useEffect(() => {
    if (!ms) return undefined;
    let timer = null;
    let last = 0;
    const off = onLiveChange(() => {
      if (timer) return;
      timer = setTimeout(() => {
        timer = null;
        last = Date.now();
        refresh();
      }, Math.max(0, LIVE_MIN_GAP_MS - (Date.now() - last)));
    });
    return () => {
      off();
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refresh, ms, ...deps]);

  return { data, error, loading, refresh };
}

/** Current time, ticking every `ms` milliseconds. */
export function useNow(ms = 1000) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(t);
  }, [ms]);
  return now;
}
