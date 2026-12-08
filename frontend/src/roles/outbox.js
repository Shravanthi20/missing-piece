// The customer page when the connection drops: keep showing the last confirmed update (with its
// time), queue what the customer does, and replay it in order when the connection is back.
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { onLiveChange } from "../live.js";

// What can wait for the connection. Paying can't: the checkout needs to be online.
const ACTIONS = {
  yes: () => api.approveRepair(),
  no: () => api.declineRepair(),
  call: () => api.callMe(),
  chat: ({ text, person, lang }) => api.chat(text, person, lang),
  handover: ({ mode, address }) => api.handover(mode, address),
};

const read = (key, fallback) => {
  try {
    return JSON.parse(localStorage.getItem(key)) ?? fallback;
  } catch {
    return fallback;
  }
};

export const OutboxContext = createContext(null);
export const useOutbox = () => useContext(OutboxContext);

/**
 * The car, kept fresh while online and saved for offline; `online`, `lastOk` (when the server last
 * confirmed it), the queue, and `run(kind, args)` which sends now or queues if the connection is down.
 */
export function useCarFeed(user, token, lang, { onReplayed, onFailed } = {}) {
  const carKey = `mp:car:${token}`;
  const boxKey = `mp:outbox:${token}`;
  const saved = useRef(read(carKey, null));
  const [car, setCar] = useState(saved.current?.car || null);
  const [lastOk, setLastOk] = useState(saved.current?.at || null);
  const [online, setOnline] = useState(navigator.onLine);
  const [queue, setQueue] = useState(() => read(boxKey, []));
  const replaying = useRef(false);
  const cb = useRef({ onReplayed, onFailed });
  cb.current = { onReplayed, onFailed };

  const save = (q) => {
    localStorage.setItem(boxKey, JSON.stringify(q));
    setQueue(q);
  };

  const refresh = useCallback(async () => {
    if (!user) return null;
    try {
      const data = await api.myCar(lang);
      const at = new Date().toISOString();
      setCar(data);
      setLastOk(at);
      setOnline(true);
      localStorage.setItem(carKey, JSON.stringify({ car: data, at }));
      return data;
    } catch (e) {
      if (e.offline) setOnline(false);
      return null;
    }
  }, [user, lang, carKey]);

  // Send what was queued, oldest first; stop at the first one that still can't get through
  const replay = useCallback(async () => {
    if (replaying.current) return;
    replaying.current = true;
    let q = read(boxKey, []);
    let sent = 0;
    try {
      while (q.length) {
        const [item, ...rest] = q;
        try {
          await ACTIONS[item.kind](item.args || {});
          sent += 1;
        } catch (e) {
          if (e.offline) break;
          cb.current.onFailed?.(item, e); // the server said no (e.g. already answered): drop it
        }
        q = rest;
        save(q);
      }
    } finally {
      replaying.current = false;
    }
    if (sent) {
      await refresh();
      cb.current.onReplayed?.(sent);
    }
  }, [boxKey, refresh]); // eslint-disable-line react-hooks/exhaustive-deps

  // Poll every 3 s; the browser's online/offline events make the switch immediate
  useEffect(() => {
    if (!user) return undefined;
    refresh();
    const t = setInterval(refresh, 3000);
    const offLive = onLiveChange(() => refresh()); // a new message shows at once (see live.js)
    const up = () => refresh();
    const down = () => setOnline(false);
    window.addEventListener("online", up);
    window.addEventListener("offline", down);
    return () => {
      clearInterval(t);
      offLive();
      window.removeEventListener("online", up);
      window.removeEventListener("offline", down);
    };
  }, [user, refresh]);

  useEffect(() => {
    if (online && queue.length) replay();
  }, [online, queue.length, replay]);

  const run = useCallback(
    async (kind, args = {}) => {
      const queueIt = () => {
        save([...read(boxKey, []), { id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`, kind, args, at: new Date().toISOString() }]);
        setOnline(false);
        return { queued: true };
      };
      if (!navigator.onLine || !online) return queueIt();
      try {
        return await ACTIONS[kind](args);
      } catch (e) {
        if (e.offline) return queueIt();
        throw e;
      }
    },
    [online, boxKey], // eslint-disable-line react-hooks/exhaustive-deps
  );

  return { car, lastOk, online, queue, run, refresh };
}
