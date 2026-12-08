import React, { useCallback, useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { api, fmtTime } from "../api.js";
import { usePolling } from "../hooks.js";
import { Icon } from "../components/Icons.jsx";
import { Logo } from "../components/Art.jsx";
import { useShopOffset } from "../components/Phone.jsx";
import { shopNowMs } from "../shopClock.js";
import { chime } from "../components/sound.js";
import { LangSwitch, useT } from "./i18n.jsx";
import { actionLabel } from "../actions.js";

/** "Call Sarah: no OK after 30 min and a reminder. The bay is waiting on the water pump." -> title and body. */
export const callTask = (reason = "") => {
  if (!/^Call [^:]+:/.test(reason)) return null;
  const cut = reason.indexOf(". ");
  return cut > 0 ? { title: reason.slice(0, cut), body: reason.slice(cut + 2) } : { title: reason.replace(/\.$/, ""), body: "" };
};

/**
 * The manager's window frame: a slim icon rail, a store switcher, a bell with what happened, and
 * toasts that slide in when something changes. Every item comes from the backend: a new request,
 * a customer asking for a person, a part sent by another store, a part checked in, a re-plan.
 */

const ICONS = { today: Icon.Calendar, customers: Icon.User, parts: Icon.Wrench, reports: Icon.Chart };

export function Rail({ tabs, tab, onTab, floor = [] }) {
  const { t } = useT();
  return (
    <nav className="rail" aria-label={t("Sections")}>
      <span className="rail-logo" title="Missing Piece"><Logo size={24} /></span>
      {tabs.map((x) => {
        const I = ICONS[x.id] || Icon.Puzzle;
        const tip = x.count > 0 && x.countLabel ? `${t(x.label)} · ${x.count} ${t(x.countLabel)}` : t(x.label);
        return (
          <button key={x.id} className={`rail-btn ${tab === x.id ? "on" : ""}`} onClick={() => onTab(x.id)} aria-current={tab === x.id ? "page" : undefined}
                  aria-label={tip} data-tip={tip}>
            <I width={20} height={20} />
            {x.count > 0 && <span className={`rail-badge ${x.urgent ? "urgent" : ""}`}>{x.count}</span>}
          </button>
        );
      })}
      {floor.length > 0 && (
        // The floor at a glance from every page: one square per bay, coloured by what its car needs
        <div className="rail-floor" role="img" aria-label={floor.map((b) => `${b.name}: ${t(b.label)}`).join(", ")}>
          {floor.map((b) => (
            <i key={b.id} className={`rf-${b.tone}`} data-tip={`${b.name} · ${b.who ? `${b.who} · ` : ""}${t(b.label)}`} />
          ))}
        </div>
      )}
    </nav>
  );
}

/** Find any car: RO number, plate, VIN, customer name or phone. "/" jumps here from anywhere. */
export function GlobalSearch({ customers = [], onOpen }) {
  const { t } = useT();
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [cursor, setCursor] = useState(0);
  const ref = useRef(null);
  useEffect(() => {
    const onKey = (e) => {
      const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) || e.target.isContentEditable;
      // A page with its own search (Customers) keeps "/" for itself
      if (e.key === "/" && !typing && !document.querySelector("[data-local-search]")) {
        e.preventDefault();
        ref.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const norm = (x) => String(x || "").toLowerCase().replace(/\s+/g, "");
  const needle = norm(q);
  const hits = needle
    ? customers.filter((c) => [c.ro_id, c.plate, c.vin, c.customer, c.phone, c.vehicle].some((v) => norm(v).includes(needle))).slice(0, 6)
    : [];
  const choose = (c) => {
    onOpen(c.ro_id);
    setQ("");
    setOpen(false);
    ref.current?.blur();
  };
  return (
    <div className="gsearch">
      <Icon.Search width={15} height={15} />
      <input
        ref={ref}
        type="search"
        value={q}
        placeholder={t("Search RO, plate, VIN or customer")}
        aria-label={t("Search RO, plate, VIN or customer")}
        onChange={(e) => {
          setQ(e.target.value);
          setOpen(true);
          setCursor(0);
        }}
        onFocus={() => setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 120)}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault();
            setCursor((c) => Math.max(0, Math.min(hits.length - 1, c + (e.key === "ArrowDown" ? 1 : -1))));
          } else if (e.key === "Enter" && hits[cursor]) choose(hits[cursor]);
          else if (e.key === "Escape") {
            setQ("");
            ref.current?.blur();
          }
        }}
      />
      {!q && <kbd className="gsearch-kbd">/</kbd>}
      {open && needle && (
        <div className="gsearch-pop" role="listbox">
          {hits.length ? (
            hits.map((c, i) => (
              <button key={c.ro_id} role="option" aria-selected={i === cursor} className={i === cursor ? "on" : ""} onMouseDown={(e) => e.preventDefault()} onClick={() => choose(c)}>
                <span className="tnum">RO {c.ro_id}</span>
                <strong>{c.customer}</strong>
                <small>{c.plate} · {c.vehicle}</small>
              </button>
            ))
          ) : (
            <p className="gsearch-empty">{t("No RO, plate, VIN or customer matches")}</p>
          )}
        </div>
      )}
    </div>
  );
}

/** Initials only; name, role and the language live in the menu that opens on hover or click. */
export function UserMenu({ user }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const off = (e) => !ref.current?.contains(e.target) && setOpen(false);
    document.addEventListener("mousedown", off);
    return () => document.removeEventListener("mousedown", off);
  }, [open]);
  if (!user) return null;
  const initials = user.name.split(/\s+/).map((w) => w[0]).join("").slice(0, 2).toUpperCase();
  return (
    <div className="umenu" ref={ref} onMouseEnter={() => setOpen(true)} onMouseLeave={() => setOpen(false)}>
      <button className="umenu-btn" onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-label={user.name}>{initials}</button>
      {open && (
        <div className="umenu-pop">
          <strong>{user.name}</strong>
          <small>{user.title.split(" · ").map((x) => t(x)).join(" · ")}</small>
          <LangSwitch />
        </div>
      )}
    </div>
  );
}

/** The manager's top bar: where you are, a search, the shop clock, what happened, who you are. */
export function TopBar({ user, shopNow, closeAt, feed, onGo, customers, onOpenCustomer }) {
  const { t } = useT();
  return (
    <header className="mbar">
      <span className="mbar-mark">Missing Piece <small>· for ARC</small></span>
      <StoreSwitch user={user} />
      <GlobalSearch customers={customers} onOpen={onOpenCustomer} />
      <span className="mbar-clock tnum" title={t("Shop clock")}>
        {fmtTime(shopNow)}
        {closeAt && <small> · {t("open till {time}", { time: fmtTime(closeAt) })}</small>}
      </span>
      <Bell feed={feed} onGo={onGo} />
      <UserMenu user={user} />
    </header>
  );
}

/** Switch to another store's manager: inside the Live view the frame asks the page to switch. */
export function StoreSwitch({ user }) {
  const { t } = useT();
  const { data } = usePolling(api.users, 0);
  const managers = data?.manager || [];
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const off = (e) => !ref.current?.contains(e.target) && setOpen(false);
    document.addEventListener("mousedown", off);
    return () => document.removeEventListener("mousedown", off);
  }, [open]);
  const storeOf = (m) => (m?.title || "").split(" · ")[1] || "";
  const pick = (m) => {
    setOpen(false);
    if (m.id === user?.id) return;
    if (window.self !== window.top) window.parent.postMessage({ type: "mp-manager", id: m.id }, window.location.origin);
    else window.location.hash = `#/manager/${m.id}`;
  };
  return (
    <div className="store-switch" ref={ref}>
      <button className="store-btn" onClick={() => setOpen((o) => !o)} aria-expanded={open}>
        <span className="crumb-group">{t("Dealer group")}</span>
        <span className="crumb-sep" aria-hidden="true">›</span>
        <strong>{t(storeOf(user)).replace(" - ", ", ") || "…"}</strong>
        <Icon.Chevron width={12} height={12} />
      </button>
      <AnimatePresence>
        {open && (
          <motion.div className="store-menu" role="menu" initial={{ opacity: 0, y: -6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }} transition={{ duration: 0.15 }}>
            {managers.map((m) => (
              <button key={m.id} role="menuitem" className={m.id === user?.id ? "on" : ""} onClick={() => pick(m)}>
                <strong>{t(storeOf(m))}</strong>
                <small>{m.name}</small>
                {m.id === user?.id && <Icon.Check width={14} height={14} />}
              </button>
            ))}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

const partName = (name = "") => name.split(" (")[0].replace(/^(Front|Rear) /, "").toLowerCase();

/**
 * What happened, as it happens: watches the inbox, the customers, the parts on their way and the
 * plan, and turns each new fact into an item. The first load is the starting point, not news.
 */
export function useFeed(user, inboxQ, custQ) {
  const { t, part } = useT();
  const [items, setItems] = useState([]);
  const [toasts, setToasts] = useState([]);
  const [unread, setUnread] = useState(0);
  const storeId = user?.store_id;
  const wayQ = usePolling(() => (storeId ? api.sourcing(storeId) : null), storeId ? 5000 : 0, [storeId]);
  const planQ = usePolling(() => (storeId === 1 ? api.schedule(1) : null), storeId === 1 ? 5000 : 0, [storeId]);
  const seen = useRef({});
  const offset = useRef(0);
  offset.current = useShopOffset();

  const add = useCallback((list) => {
    if (!list.length) return;
    const at = new Date(shopNowMs()); // on the shop clock, like everything else
    const stamped = list.map((x, i) => ({ ...x, id: `${Date.now()}-${i}-${Math.random()}`, at }));
    setItems((cur) => [...stamped, ...cur].slice(0, 30));
    setToasts((cur) => [...stamped.slice(0, 2), ...cur].slice(0, 3));
    setUnread((n) => n + stamped.length);
    chime(stamped.some((x) => x.tone === "wait" || x.tone === "bad") ? "alert" : "ping");
    stamped.forEach((x) => setTimeout(() => setToasts((cur) => cur.filter((y) => y.id !== x.id)), 5500));
  }, []);

  // Once per source: compare with what was there last time
  const diff = (name, list, make) => {
    const keys = [...new Set(list)]; // one fact, one item, even if a list names it twice
    const before = seen.current[name];
    seen.current[name] = new Set(keys);
    if (!before) return [];
    return keys.filter((k) => !before.has(k)).map(make).filter(Boolean);
  };

  useEffect(() => {
    if (!inboxQ.data) return;
    const pending = inboxQ.data.pending || [];
    add(diff("req", pending.map((r) => String(r.id)), (k) => {
      const r = pending.find((x) => String(x.id) === k);
      const who = r?.ro?.customer;
      return { tone: "wait", title: t("New request needs your OK"), body: who ? t("{name} · {part}", { name: who, part: part(r?.category || partName(r?.part_name || "")) }) : "", go: "today" };
    }));
  }, [inboxQ.data]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!custQ.data) return;
    const esc = custQ.data.filter((c) => c.escalation);
    add(diff("esc", esc.map((c) => `${c.ro_id}-${c.escalation.id}`), (k) => {
      const c = esc.find((x) => `${x.ro_id}-${x.escalation.id}` === k);
      // A call task the agent opened ("Call Sarah: no OK after 30 min and a reminder. ...") is titled by its own first line;
      // only a customer who asked for a person "wants to talk to a person"
      const task = callTask(c.escalation.reason);
      return task
        ? { tone: "bad", title: task.title, body: task.body, go: "customers", ro: c.ro_id }
        : { tone: "bad", title: t("{name} wants to talk to a person", { name: c.customer }), body: c.escalation.reason, go: "customers", ro: c.ro_id };
    }));
  }, [custQ.data]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const list = wayQ.data;
    if (!list) return;
    const sent = list.filter((i) => i.plan_id && !i.held);
    const sentNews = diff("sent", sent.map((i) => String(i.plan_id)), (k) => {
      const i = sent.find((x) => String(x.plan_id) === k);
      const c = i.chosen[0] || {};
      const by = (i.approved_by || "").split(" (")[0].split(" ")[0];
      const from = (c.source || "").split(" - ")[0];
      return {
        tone: "ok",
        title: c.source_type === "sister_store"
          ? t("{store} sent the {part}", { store: from, part: part(partName(c.part_name)).toLowerCase() })
          : t("{part} ordered from {source}", { part: part(partName(c.part_name)), source: from }),
        body: [i.stall?.customer_name, i.arrives_at && t("arriving {time}", { time: fmtTime(i.arrives_at) }),
               by && (by.startsWith("Missing") ? t("approved by the agent") : t("approved by {who}", { who: by }))].filter(Boolean).join(" · "),
      };
    });
    const arrived = list.filter((i) => i.chosen.length && i.chosen.every((c) => c.arrived_at));
    const inNews = diff("in", arrived.map((i) => String(i.plan_id)), (k) => {
      const i = arrived.find((x) => String(x.plan_id) === k);
      return { tone: "ok", title: t("{part} checked in", { part: part(partName(i.chosen[0]?.part_name)) }), body: t("Sent to {bay} for {name}", { bay: i.stall?.bay, name: i.stall?.customer_name }) };
    });
    add([...sentNews, ...inNews]);
  }, [wayQ.data]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    const p = planQ.data;
    if (!p) return;
    add(diff("plan", [p.created_at], () =>
      p.reason !== "booked" && p.changes?.length ? { tone: "info", title: t("The day was re-planned"), body: p.changes[0], go: "today" } : null));
  }, [planQ.data]); // eslint-disable-line react-hooks/exhaustive-deps

  const dismiss = (id) => setToasts((cur) => cur.filter((x) => x.id !== id));
  return { items, toasts, unread, markRead: () => setUnread(0), dismiss };
}

export function Bell({ feed, onGo }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const off = (e) => !ref.current?.contains(e.target) && setOpen(false);
    document.addEventListener("mousedown", off);
    return () => document.removeEventListener("mousedown", off);
  }, [open]);
  return (
    <div className="bell" ref={ref}>
      <button className="bell-btn" onClick={() => { setOpen((o) => !o); feed.markRead(); }} aria-expanded={open} aria-label={t("Notifications")} title={t("Notifications")}>
        <motion.span key={feed.unread} animate={feed.unread ? { rotate: [0, -16, 12, -8, 0] } : {}} transition={{ duration: 0.5 }} style={{ display: "inline-flex" }}>
          <Icon.Bell width={18} height={18} />
        </motion.span>
        {feed.unread > 0 && <span className="bell-n">{feed.unread}</span>}
      </button>
      <AnimatePresence>
        {open && (
          <motion.div className="bell-pop" initial={{ opacity: 0, y: -6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }} transition={{ duration: 0.15 }}>
            <strong className="bell-title">{t("What happened")}</strong>
            {feed.items.length ? (
              <ul>
                {feed.items.map((x) => (
                  <li key={x.id}>
                    <button onClick={() => { setOpen(false); onGo(x); }}>
                      <i className={`fdot fdot-${x.tone}`} />
                      <span><strong>{x.title}</strong>{x.body && <small>{x.body}</small>}</span>
                      <time>{fmtTime(x.at)}</time>
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="bell-empty">{t("Nothing new since you opened the app.")}</p>
            )}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}

export function Toasts({ feed, onGo }) {
  return (
    <div className="mtoasts" aria-live="polite">
      <AnimatePresence initial={false}>
        {feed.toasts.map((x) => (
          <motion.button key={x.id} layout className={`mtoast mtoast-${x.tone}`} onClick={() => { feed.dismiss(x.id); onGo(x); }}
                         initial={{ x: 380, opacity: 0 }} animate={{ x: 0, opacity: 1 }} exit={{ x: 380, opacity: 0, transition: { duration: 0.25 } }}
                         transition={{ type: "spring", duration: 0.3, bounce: 0.15 }}>
            <i className={`fdot fdot-${x.tone}`} />
            <span><strong>{x.title}</strong>{x.body && <small>{x.body}</small>}</span>
          </motion.button>
        ))}
      </AnimatePresence>
    </div>
  );
}

/** The narrow window (the Live view's middle panel): one line for store, clock and bell, then small tabs. */
export function CompactBar({ user, shopNow, feed, onGo, tabs, tab, onTab }) {
  const { t } = useT();
  const store = (user?.title || "").split(" · ")[1] || "";
  return (
    <header className="mbar-compact">
      <div className="mbar-line">
        <strong>{t(store)}</strong>
        <span className="tnum">{fmtTime(shopNow)}</span>
        <Bell feed={feed} onGo={onGo} />
      </div>
      <nav className="mbar-tabs" aria-label={t("Sections")}>
        {tabs.map((x) => (
          <button key={x.id} className={tab === x.id ? "on" : ""} onClick={() => onTab(x.id)} aria-current={tab === x.id ? "page" : undefined}>
            {t(x.label)}
            {x.count > 0 && <span className={`mbar-n ${x.urgent ? "urgent" : ""}`}>{x.count}</span>}
          </button>
        ))}
      </nav>
    </header>
  );
}

/** What just happened, one line at a time along the bottom of the window; new lines slide in. */
export function Ticker() {
  const { t } = useT();
  const { data } = usePolling(api.activity, 4000);
  const rows = (data || []).slice(0, 3);
  return (
    <div className="mticker" role="log" aria-live="polite" aria-label={t("What just happened")}>
      <AnimatePresence initial={false}>
        {rows.slice(0, 1).map((r) => (
          <motion.div key={r.id} className="mticker-row" initial={{ y: 18, opacity: 0 }} animate={{ y: 0, opacity: 1 }} exit={{ y: -18, opacity: 0 }} transition={{ duration: 0.3 }}>
            <time className="tnum">{fmtTime(r.time)}</time>
            <b>{t(actionLabel(r.action, r.input))}</b>
            <span>{r.reason}</span>
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  );
}
