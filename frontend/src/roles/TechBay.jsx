import React, { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { fmtTime } from "../api.js";
import { Icon } from "../components/Icons.jsx";
import { isSuv, paintIndex } from "../components/Art.jsx";
import { useShopClock } from "../components/Phone.jsx";
import { LangSwitch, useT } from "./i18n.jsx";

/**
 * One way of showing a part everywhere in the technician app. A part goes finding -> approved ->
 * held -> on the way -> at the bay -> fitted. Grey is waiting, blue is moving, green is at the bay
 * or fitted, red is a problem. A tick only ever means "I fitted it".
 */
const LOOK = {
  finding: ["Finding it", "wait"],
  waiting_approval: ["Waiting for an OK", "wait"],
  held: ["Held", "wait"],
  ask: ["Waiting for the customer", "wait"],
  manager: ["Manager getting it", "wait"],
  coming: ["On the way", "move"],
  on_shelf: ["At the bay", "bay"],
  delivered: ["At the bay", "bay"],
  no_source: ["No source yet", "bad"],
  stuck: ["Stuck", "bad"],
  not_in_stock: ["Not in stock", "bad"],
};
export const AT_BAY = ["on_shelf", "delivered"];

export function partLook(p) {
  if (p.fitted) return { label: "Fitted", tone: "bay", fitted: true };
  const [label, tone] = LOOK[p.state] || [p.state, "wait"];
  return { label, tone, fitted: false };
}

export function StatePill({ p }) {
  const { t } = useT();
  const l = partLook(p);
  return (
    <span className={`pst pst-${l.tone}`}>
      {l.fitted ? <Icon.Check width={12} height={12} /> : p.state === "finding" ? <span className="spinner" /> : <i className="pst-dot" />}
      {t(l.label)}
    </span>
  );
}

/** The fit tick: a part at the bay can be ticked as fitted (and unticked by mistake); anything else shows its state dot. */
export function FitTick({ p, onFit, busy }) {
  const { t, part } = useT();
  const name = part(p.category || p.name);
  if (!AT_BAY.includes(p.state)) return <span className={`fit fit-off pst-${partLook(p).tone}`} aria-hidden="true"><i /></span>;
  return (
    <button className={`fit ${p.fitted ? "on" : ""}`} disabled={busy} onClick={() => onFit(p, !p.fitted)}
            aria-pressed={p.fitted} aria-label={p.fitted ? t("{part} fitted. Tap to undo", { part: name }) : t("Tick when the {part} is fitted", { part: name.toLowerCase() })}>
      {p.fitted && <Icon.Check width={18} height={18} />}
    </button>
  );
}

/* ------------------------------------------------------------------ the car */

/** Where each part sits on the car seen from above (viewBox 0 0 220 460, front at the top). */
const SPOTS = {
  "water pump": [110, 92], alternator: [146, 80], battery: [70, 74], "engine oil": [96, 66], "oil filter": [128, 110],
  "brake pads": [34, 113], "brake rotors": [186, 113], "strut assembly": [34, 349],
};
// Each car keeps its own paint, the same as on the customer's phone, so a different car in the bay looks different
const PAINTS = [
  { name: "silver", edge: "#9aa3b0", side: "#dde2e9", mid: "#fbfcfd", roofEdge: "#c3cad4", roofMid: "#f1f3f6", line: "#8a93a0" },
  { name: "blue", edge: "#173a7a", side: "#2f62c4", mid: "#7fa6ee", roofEdge: "#244f9f", roofMid: "#5b86d8", line: "#132f63" },
  { name: "red", edge: "#7d1414", side: "#c62828", mid: "#f07a7a", roofEdge: "#a51f1f", roofMid: "#e05656", line: "#661010" },
  { name: "graphite", edge: "#2b3038", side: "#4d5561", mid: "#8b95a3", roofEdge: "#3b424d", roofMid: "#6c7582", line: "#22262d" },
  { name: "green", edge: "#1f4d3a", side: "#2f7a5a", mid: "#7cc4a2", roofEdge: "#28634a", roofMid: "#5aa684", line: "#183d2e" },
  { name: "pearl", edge: "#c9c2b4", side: "#ece6da", mid: "#fffdf8", roofEdge: "#ddd6c8", roofMid: "#f7f3ea", line: "#b3ab9b" },
];
const paintFor = (seed = "") => PAINTS[paintIndex(seed)]; // same order as PAINT_NAMES in Art.jsx

const TONE_HEX = { wait: "#6b7280", move: "#087aff", bay: "#16a34a", bad: "#dc2626" };

/**
 * A car seen from above, drawn like a real one (paint with light along the middle, glass, wheels
 * under the arches, lights), with each part where it goes as a dot in its state colour and a label.
 */
export function BayCar({ vehicle = "", parts = [], labels = true, seed }) {
  const { t, part } = useT();
  const c = paintFor(seed ?? vehicle);
  const pid = `bc-paint-${c.name}`;
  const rid = `bc-roof-${c.name}`;
  const suv = isSuv(vehicle);
  // Labels: a tidy column down the middle of the car, in the order of the dots from front to back,
  // each joined to its dot by a thin line
  const spots = parts.map((p, i) => [p, ...(SPOTS[p.category] || [110, 230 + i * 30])]).sort((a, b) => a[2] - b[2] || a[1] - b[1]);
  const top = Math.max(150, Math.min(...spots.map(([, , y]) => y)) + 46);
  const tags = spots.map(([p, x, y], i) => {
    const l = partLook(p);
    const text = part(p.category || p.name);
    const w = Math.min(200, text.length * 7.4 + 34);
    return { p, x, y, tx: 110 - w / 2, ty: top + i * 36, w, l, text };
  });
  const roofY = suv ? 178 : 188;
  const roofH = suv ? 146 : 118;
  const rearY = roofY + roofH;
  return (
    <svg className="baycar" viewBox="0 0 220 460" role="img" aria-label={t("The car in your bay")}>
      <defs>
        <linearGradient id={pid} x1="0" x2="1">
          <stop offset="0" stopColor={c.edge} />
          <stop offset=".14" stopColor={c.side} />
          <stop offset=".5" stopColor={c.mid} />
          <stop offset=".86" stopColor={c.side} />
          <stop offset="1" stopColor={c.edge} />
        </linearGradient>
        <linearGradient id={rid} x1="0" x2="1">
          <stop offset="0" stopColor={c.roofEdge} />
          <stop offset=".5" stopColor={c.roofMid} />
          <stop offset="1" stopColor={c.roofEdge} />
        </linearGradient>
        <linearGradient id="bc-glass" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#46566f" />
          <stop offset="1" stopColor="#1a2230" />
        </linearGradient>
        <radialGradient id="bc-shadow">
          <stop offset=".55" stopColor="#0f172a" stopOpacity=".2" />
          <stop offset="1" stopColor="#0f172a" stopOpacity="0" />
        </radialGradient>
      </defs>
      <ellipse cx="110" cy="234" rx="108" ry="228" fill="url(#bc-shadow)" />
      {[[17, 82], [179, 82], [17, 318], [179, 318]].map(([x, y]) => (
        <g key={`${x}-${y}`}>
          <rect x={x} y={y} width="24" height="62" rx="8" fill="#1b1f27" />
          <rect x={x + 5} y={y + 9} width="14" height="44" rx="5" fill="#3a404b" />
        </g>
      ))}
      <path fill={`url(#${pid})`} stroke={c.line} strokeWidth="1.2"
            d="M110 14C150 14 176 22 184 48L190 120C192 150 189 180 189 214L191 348C192 400 186 432 160 442C140 448 80 448 60 442C34 432 28 400 29 348L31 214C31 180 28 150 30 120L36 48C44 22 70 14 110 14Z" />
      <path d="M84 34L78 120M136 34L142 120" stroke={c.line} strokeOpacity=".6" strokeWidth="1.1" fill="none" />
      <path fill="url(#bc-glass)" d="M46 134Q110 112 174 134L162 184Q110 172 58 184Z" />
      <path d="M62 138Q110 124 158 138" stroke="#fff" strokeOpacity=".25" strokeWidth="3" fill="none" />
      <path fill="#202836" d={`M38 196L54 ${roofY + 6}V${rearY - 6}L38 ${rearY + 8}ZM182 196L166 ${roofY + 6}V${rearY - 6}L182 ${rearY + 8}Z`} />
      <rect x="56" y={roofY} width="108" height={roofH} rx="16" fill={`url(#${rid})`} stroke={c.line} strokeOpacity=".7" strokeWidth="1" />
      {suv && <path d={`M66 ${roofY + 12}V${rearY - 12}M154 ${roofY + 12}V${rearY - 12}`} stroke="#6f7784" strokeWidth="3.4" strokeLinecap="round" />}
      <rect x="82" y={roofY + 20} width="56" height={suv ? 58 : 46} rx="9" fill="#2a3446" opacity=".88" />
      <path d={`M88 ${roofY + 26}h30`} stroke="#fff" strokeOpacity=".22" strokeWidth="2.5" strokeLinecap="round" />
      <path d="M34 266H46M174 266H186" stroke={c.line} strokeWidth="1.2" />
      <path fill="url(#bc-glass)" d={`M56 ${rearY + 8}Q110 ${rearY + 16} 164 ${rearY + 8}L172 ${rearY + 40}Q110 ${rearY + 54} 48 ${rearY + 40}Z`} />
      <path d="M26 144L10 140Q5 152 12 158L32 156ZM194 144L210 140Q215 152 208 158L188 156Z" fill="#c9d0d9" stroke="#8a93a0" strokeWidth="1" />
      <path d="M44 28Q58 18 78 18L74 31Q56 33 47 40ZM176 28Q162 18 142 18L146 31Q164 33 173 40Z" fill="#fff6cc" stroke="#c7b679" strokeWidth="1" />
      <path d="M38 428Q52 440 74 442L72 432Q55 428 43 418ZM182 428Q168 440 146 442L148 432Q165 428 177 418Z" fill="#d9463c" />
      {tags.map(({ p, x, y, tx, ty, w, l, text }) => {
        const c = TONE_HEX[l.tone];
        const lx = Math.max(tx + 14, Math.min(tx + w - 14, x));
        return (
          <g key={p.part_no} className={`bc-part ${l.tone === "move" ? "moving" : ""}`}>
            {labels && <path d={`M${x} ${y}L${lx} ${ty}`} stroke={c} strokeWidth="1.6" strokeOpacity=".75" />}
            <circle cx={x} cy={y} r="14" fill={c} fillOpacity=".2" className="bc-halo" />
            <circle cx={x} cy={y} r="8.5" fill={l.tone === "bay" || l.tone === "bad" ? c : "#fff"} stroke={c} strokeWidth="2.6" />
            {l.fitted && <path d={`M${x - 4} ${y}l3 3 5.5-6`} fill="none" stroke="#fff" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />}
            {labels && (
              <>
                <rect x={tx} y={ty} width={w} height="28" rx="14" fill="#fff" stroke={c} strokeOpacity=".55" className="bc-tag" />
                <circle cx={tx + 14} cy={ty + 14} r="4.5" fill={c} />
                <text x={tx + 24} y={ty + 18.5} className="bc-label">{text}</text>
              </>
            )}
          </g>
        );
      })}
    </svg>
  );
}

/* ------------------------------------------------------------------ helpers */

const shortSource = (s = "") => s.split(" - ")[0];
const listOf = (names) => (names.length < 2 ? names[0] || "" : `${names.slice(0, -1).join(", ")} & ${names[names.length - 1]}`);
const ms = (iso) => (iso ? new Date(iso).getTime() : null);

/** What I do on this car: the booked job, or only the repair found during it when that's all the plan gives me. */
export function workOf(j, { part, job: jobName }) {
  const pieces = j.plan?.jobs || [];
  return pieces.length && pieces.every((x) => x.idx > 0) ? listOf(pieces.map((x) => part(x.label || ""))) : jobName(j.job_type);
}

/** The plan has me working on this car at this minute (not just next). */
export const underWay = (j, now) => !!j && (j.plan?.jobs || []).some((x) => !x.done_at && ms(x.start) <= now && now < ms(x.end));

/** Every piece of this car's work the plan gives me is finished (I said so). */
export const finished = (j) => !!j.plan?.jobs?.length && j.plan.jobs.every((x) => x.done_at);

/** Now: the job the live plan has under way at this minute, else the next to start. Never a tapped one, never a finished one. */
export function pickNow(jobs, now) {
  const open = jobs.filter((j) => !finished(j));
  const segs = (j) => (j.plan?.jobs || []).filter((x) => !x.done_at).map((x) => [ms(x.start), ms(x.end)]);
  const running = open.find((j) => segs(j).some(([a, b]) => a <= now && now < b));
  if (running) return running;
  const next = open
    .map((j) => [j, Math.min(Infinity, ...segs(j).map(([a]) => a).filter((a) => a > now))])
    .filter(([, a]) => a < Infinity)
    .sort((a, b) => a[1] - b[1])[0];
  return next ? next[0] : open[0] || null;
}

/**
 * A plan change in plain words: which job (the booked one, or a repair found during it) on whose
 * car, what changed for me, what I keep, and why.
 */
export function noticeText(n, { t, part, job: jobName }, jobs = []) {
  const label = n.job_idx ? t("{part} (found during the job)", { part: part(n.job || "") }) : jobName(n.job || n.job_type || "");
  const what = t("{job} · {customer}'s car · RO #{ro}", { job: label, customer: n.customer, ro: n.ro_id });
  let change;
  if (n.kind === "moved") {
    const mins = Math.round((ms(n.new_start) - ms(n.old_start)) / 60000);
    const shift = n.old_bay === n.new_bay && mins
      ? (mins < 0 ? t("{n} min earlier", { n: -mins }) : t("{n} min later", { n: mins }))
      : t("moved to {bay}", { bay: n.new_bay });
    change = `${n.old_bay} ${fmtTime(n.old_start)} → ${n.new_bay} ${fmtTime(n.new_start)} · ${shift}`;
  } else if (n.kind === "added" && n.back) {
    change = t("Back to you: {name} is free now · {bay} at {time}", { name: n.tech, bay: n.new_bay, time: fmtTime(n.new_start) });
  } else if (n.kind === "added") {
    change = n.other_tech
      ? t("Yours now: {bay} at {time} · was with {name}", { bay: n.new_bay, time: fmtTime(n.new_start), name: n.other_tech })
      : t("Yours now: {bay} at {time}", { bay: n.new_bay, time: fmtTime(n.new_start) });
  } else {
    change = n.other_tech ? t("{name} does it now, not you", { name: n.other_tech }) : t("Taken off your list");
  }
  const still = n.kind === "removed" && n.job_idx ? jobs.find((j) => j.ro_id === n.ro_id) : null;
  const keep = still ? t("You still do the {job} on this car.", { job: jobName(still.job_type).toLowerCase() }) : null;
  return { what, change, keep, why: n.reason };
}

/** The bell on the tablet: plan changes to confirm, and everything the tablet told me today. */
function Inbox({ notes, log, unread, onSeen, onAck, jobs }) {
  const tt = useT();
  const { t } = tt;
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    onSeen?.();
    const off = (e) => !ref.current?.contains(e.target) && setOpen(false);
    document.addEventListener("pointerdown", off);
    return () => document.removeEventListener("pointerdown", off);
  }, [open]); // eslint-disable-line react-hooks/exhaustive-deps
  const count = notes.length + (open ? 0 : unread);
  return (
    <div className="bmenu binbox" ref={ref}>
      <button className={`icon-btn bbar-btn ${count ? "ring" : ""}`} onClick={() => setOpen((o) => !o)} aria-expanded={open}
              aria-label={t("Messages")} title={t("Messages")}>
        <Icon.Bell width={22} height={22} />
        {count > 0 && <span className="binbox-badge">{count}</span>}
      </button>
      {open && (
        <div className="binbox-panel" role="dialog" aria-label={t("Messages")}>
          <div className="binbox-head">
            <strong>{t("Messages")}</strong>
            {notes.length > 1 && <button className="btn btn-primary bbtn-sm" onClick={() => onAck(null)}>{t("Got it, all {n}", { n: notes.length })}</button>}
          </div>
          {notes.length > 0 && <span className="binbox-sec">{t("Your plan changed")}</span>}
          <ul className="binbox-list">
            {notes.map((n) => {
              const x = noticeText(n, tt, jobs);
              return (
                <li key={`n${n.id}`} className={`binbox-item plan ${n.kind}`}>
                  <span className="binbox-text">
                    <strong>{x.what}</strong>
                    <span className="binbox-change">{x.change}</span>
                    {x.keep && <span className="binbox-keep">{x.keep}</span>}
                    {x.why && <small>{x.why}</small>}
                  </span>
                  <button className="btn btn-secondary bbtn-sm" onClick={() => onAck([n.id])}>{t("Got it")}</button>
                </li>
              );
            })}
          </ul>
          {log.length > 0 && <span className="binbox-sec">{t("Today")}</span>}
          <ul className="binbox-list">
            {log.map((m) => (
              <li key={m.id} className={`binbox-item tone-${m.tone || "ok"}`}>
                <i className={`fdot fdot-${m.tone || "ok"}`} />
                <span className="binbox-text"><strong>{m.title}</strong>{m.body && <small>{m.body}</small>}</span>
                <time>{fmtTime(new Date(m.at))}</time>
              </li>
            ))}
          </ul>
          {!notes.length && !log.length && <p className="binbox-empty">{t("No messages yet. Deliveries and changes to your jobs show here.")}</p>}
        </div>
      )}
    </div>
  );
}

/** When this job starts: its first planned piece still to come, else its first. */
function startOf(j, now) {
  const starts = (j.plan?.jobs || []).map((x) => ms(x.start));
  return starts.find((a) => a > now) || starts[0] || null;
}

/** What to do now on this job: one line, and the one button that does it. */
function nextStep(job, t, part, jobName) {
  const names = (ps) => listOf(ps.map((p) => part(p.category || p.name).toLowerCase()));
  const toFit = job.parts.filter((p) => AT_BAY.includes(p.state) && !p.fitted);
  const coming = job.parts.filter((p) => p.state === "coming");
  const asking = job.parts.filter((p) => p.state === "ask" || p.state === "held");
  const blocked = job.parts.filter((p) => ["finding", "waiting_approval", "no_source", "stuck", "manager"].includes(p.state));
  const delivered = toFit.filter((p) => p.state === "delivered");
  const gettingIt = job.parts.some((p) => p.state === "manager" || (p.state === "no_source" && p.follow_up && !["send_home", "loaner"].includes(p.follow_up.choice)));
  if (delivered.length) return { line: t("{parts} is here · fit it", { parts: names(delivered) }), fit: toFit, here: delivered };
  if (toFit.length) return { line: t("Fit the {parts}", { parts: names(toFit) }), fit: toFit };
  const noStock = job.parts.filter((p) => p.state === "not_in_stock");
  if (noStock.length) return { line: t("No {parts} on the shelf: report it and it gets found", { parts: names(noStock) }) };
  if (gettingIt) return { line: t("Waiting for the {parts}: say when it reaches your bay", { parts: names(blocked) }), here: true };
  if (coming.length) return { line: t(coming.length > 1 || /s$/.test(names(coming)) ? "Carry on with the {job} · the {parts} are on the way" : "Carry on with the {job} · the {parts} is on the way", { job: workOf(job, { part, job: jobName }).toLowerCase(), parts: names(coming) }) };
  if (asking.length) return { line: t("Don't fit the {parts} until {customer} says yes", { parts: names(asking), customer: job.customer }) };
  if (blocked.length) return { line: t("Waiting on the {parts}. Carry on with anything else you can.", { parts: names(blocked) }) };
  if (job.parts.length && job.parts.every((p) => p.fitted)) return { line: t("All parts fitted · tap Done when the job is finished"), done: true };
  return { line: t("Work on the {job}", { job: workOf(job, { part, job: jobName }).toLowerCase() }) };
}

/** The short "what's happening with the parts" line, for glance mode and the timeline. */
function partsLine(job, now, t, part) {
  const coming = job.parts.filter((p) => p.state === "coming" && p.arrives_at).sort((a, b) => a.arrives_at.localeCompare(b.arrives_at))[0];
  if (coming) {
    const mins = Math.round((ms(coming.arrives_at) - now) / 60000);
    const name = part(coming.category || coming.name);
    return mins >= 0 ? { text: t("{part} in {n} min", { part: name, n: mins }), tone: "move" } : { text: t("{part} {n} min late", { part: name, n: -mins }), tone: "late" };
  }
  const toFit = job.parts.filter((p) => AT_BAY.includes(p.state) && !p.fitted);
  if (toFit.length) return { text: t("Fit the {parts}", { parts: listOf(toFit.map((p) => part(p.category || p.name).toLowerCase())) }), tone: "bay" };
  return null;
}

/** A part on its way: source to bay, the van where the time puts it. Late: it stops short of the bay. */
function Tracker({ p, bay, now }) {
  const { t, part } = useT();
  const end = ms(p.arrives_at);
  const span = (p.eta_hours || 0) * 3_600_000;
  const mins = end ? Math.round((end - now) / 60000) : null;
  const late = mins != null && mins < 0;
  const raw = end && span ? (now - (end - span)) / span : 0.08;
  const pos = late ? 0.86 : Math.max(0.04, Math.min(0.92, raw));
  const source = shortSource(p.source);
  return (
    <div className={`bcard btrack ${late ? "warn warn-late" : ""}`}>
      <div className="btrack-top">
        <strong>{part(p.category || p.name)}</strong>
        {late ? <span className="bchip bchip-late">{t("{n} min late", { n: -mins })}</span> : <span className="bchip bchip-move">{t("On the way")}</span>}
      </div>
      <div className="btrack-line">
        <span className="btrack-fill" style={{ width: `${pos * 100}%` }} />
        <span className="btrack-van" style={{ left: `${pos * 100}%` }}><Icon.Truck width={16} height={16} /></span>
      </div>
      <div className="btrack-ends">
        <span>{source}</span>
        <span>{bay}</span>
      </div>
      <div className="btrack-eta">
        <span>{end ? (late ? t("Was due {time}. Not checked in yet.", { time: fmtTime(p.arrives_at) }) : t("Arrives {time} · in {n} min", { time: fmtTime(p.arrives_at), n: Math.max(0, mins) })) : t("time to confirm")}</span>
        {late && p.source_phone && (
          <a className="btn btn-secondary bbtn-sm" href={`tel:${p.source_phone.replace(/\s/g, "")}`}>
            <Icon.Phone width={16} height={16} /> {t("Call {source}", { source })}
          </a>
        )}
      </div>
    </div>
  );
}

function Menu({ items }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const off = (e) => !ref.current?.contains(e.target) && setOpen(false);
    document.addEventListener("pointerdown", off);
    return () => document.removeEventListener("pointerdown", off);
  }, [open]);
  return (
    <div className="bmenu" ref={ref}>
      <button className="icon-btn bbar-btn" onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-label={t("More")}>
        <svg width="22" height="22" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="12" cy="5" r="2" /><circle cx="12" cy="12" r="2" /><circle cx="12" cy="19" r="2" /></svg>
      </button>
      {open && (
        <div className="bmenu-list" role="menu">
          {items.filter(Boolean).map(([label, fn]) => (
            <button key={label} role="menuitem" onClick={() => { setOpen(false); fn(); }}>{label}</button>
          ))}
        </div>
      )}
    </div>
  );
}

/** A warning: a white card with a coloured left edge and a small chip saying what kind. */
function Warn({ tone, chip, children, onClick, action }) {
  const Tag = onClick ? "button" : "div";
  return (
    <Tag className={`bcard warn warn-${tone}`} onClick={onClick}>
      <span className={`bchip bchip-${tone}`}>{chip}</span>
      <span className="warn-text">{children}</span>
      {action}
    </Tag>
  );
}

/** The day as a timeline: Now highlighted, the rest by start time, jobs moved to someone else faded until Got it. */
function Timeline({ jobs, nowJob, notes, dayNotes = notes, now, onAck, onDone }) {
  const tt = useT();
  const { t, part, job: jobName } = tt;
  const byRo = new Map(notes.filter((n) => n.kind !== "removed").map((n) => [n.ro_id, n]));
  // A piece of work that went to someone else today stays in my day (faded), seen or not, unless it came back
  const mine = new Set(jobs.flatMap((j) => (j.plan?.jobs || []).map((x) => `${j.ro_id}-${x.idx}`)));
  const gone = new Map();
  dayNotes.filter((n) => n.kind === "removed" && !mine.has(`${n.ro_id}-${n.job_idx}`)).forEach((n) => gone.set(`${n.ro_id}-${n.job_idx}`, n));
  const rows = [
    ...jobs.map((j) => ({ kind: "job", j, at: ms(j.plan?.start) ?? Infinity })),
    ...[...gone.values()].map((n) => ({ kind: "gone", n, at: ms(n.now?.start || n.old_start) ?? Infinity })),
  ].sort((a, b) => a.at - b.at);
  return (
    <ol className="tline">
      {rows.map((r) => {
        if (r.kind === "gone") {
          const n = r.n;
          return (
            <li key={`n${n.id}`} className="tl-row gone">
              <span className="tl-time">{fmtTime(n.now?.start || n.old_start)}</span>
              <span className="tl-dot" />
              <div className="tl-card">
                <strong>{n.customer} · {n.job_idx ? part(n.job || "") : jobName(n.job || n.job_type)}</strong>
                <span className="tl-sub">
                  {n.now?.done_at
                    ? t("{name} finished it · {time}", { name: n.now.tech || n.other_tech, time: fmtTime(n.now.done_at) })
                    : n.now
                      ? t("{name} does it now · {bay}", { name: n.now.tech || n.other_tech, bay: n.now.bay })
                      : noticeText(n, tt, jobs).change}
                </span>
                {!n.seen_at && n.reason && <span className="tl-sub">{n.reason}</span>}
                {!n.seen_at && <button className="btn btn-secondary bbtn-sm" onClick={() => onAck([n.id])}>{t("Got it")}</button>}
              </div>
            </li>
          );
        }
        const j = r.j;
        const isNow = j === nowJob;
        const ended = !isNow && (finished(j) || (j.plan && ms(j.plan.end) <= now));
        const doneAt = finished(j) ? Math.max(...j.plan.jobs.map((x) => ms(x.done_at))) : null;
        const start = isNow || ended ? ms(j.plan?.start) : startOf(j, now);
        const g = partsLine(j, now, t, part);
        const n = ended ? null : byRo.get(j.ro_id);
        return (
          <li key={j.ro_id} className={`tl-row ${isNow ? "now" : ended ? "done" : ""}`}>
            <span className="tl-time">{start ? fmtTime(new Date(start)) : "—"}</span>
            <span className="tl-dot" />
            <div className="tl-card">
              {isNow && <span className="bchip bchip-now">{underWay(j, now) ? t("Now") : t("Next")}</span>}
              <strong>{j.customer} · {workOf(j, tt)}</strong>
              <span className="tl-sub">
                {isNow
                  ? t("{bay} · ready {time}", { bay: j.bay, time: fmtTime(j.pickup_at) })
                  : ended
                    ? t("Finished {time} · {bay}", { time: fmtTime(new Date(doneAt || ms(j.plan.end))), bay: j.bay })
                    : t("Starts {start} · ready {time}", { start: start ? fmtTime(new Date(start)) : "—", time: fmtTime(j.pickup_at) })}
              </span>
              {!isNow && !ended && <span className="tl-sub">{j.bay}{g ? ` · ${g.text}` : ""}</span>}
              {ended && j.next_with && <span className="tl-sub">{t("Next on this car: {job} · {name}", { job: part(j.next_with.label || ""), name: j.next_with.tech })}</span>}
              {doneAt && onDone && j.status !== "completed" && !j.next_with && (
                <button className="btn btn-primary bbtn-sm tl-ready" onClick={() => onDone(j, j.plan.jobs[j.plan.jobs.length - 1].idx, true)}>
                  {t("Car ready · tell {customer}", { customer: j.customer })}
                </button>
              )}
              {n && (
                <span className="tl-note">
                  <span>
                    {n.job_idx ? <b>{part(n.job || "")}: </b> : null}
                    {noticeText(n, tt, jobs).change}
                    {n.reason && <small>{n.reason}</small>}
                  </span>
                  <button className="btn btn-secondary bbtn-sm" onClick={() => onAck([n.id])}>{t("Got it")}</button>
                </span>
              )}
            </div>
          </li>
        );
      })}
      {!rows.length && <li className="tl-empty">{t("Nothing else today.")}</li>}
    </ol>
  );
}

const IDLE_MS = 30000;

/**
 * The technician's tablet at the bay, read from a metre or two away: who and which bay, the job
 * the plan has them on now (the car, what to do, what's on its way), the day as a timeline, and
 * a big hold-to-speak button. After 30 s untouched it shows the essentials in very large type.
 */
export default function BayDisplay({ user, jobs, notes, dayNotes, onDone, log = [], unread = 0, onSeen, onAck, inactive, onBack, onFit, onReport, onHold, onHere, onProblem,
  onHandOver, onHandOverAll, onHistory, sheetOpen, loading }) {
  const { t, part, job: jobName } = useT();
  const clock = useShopClock(1000);
  const now = clock.getTime();
  const [busy, setBusy] = useState(false);
  const [glance, setGlance] = useState(false);
  const idle = useRef(null);

  useEffect(() => {
    const wake = () => {
      setGlance(false);
      clearTimeout(idle.current);
      idle.current = setTimeout(() => setGlance(true), IDLE_MS);
    };
    wake();
    const evs = ["pointerdown", "keydown", "wheel", "touchstart"];
    evs.forEach((e) => window.addEventListener(e, wake, { passive: true }));
    return () => {
      clearTimeout(idle.current);
      evs.forEach((e) => window.removeEventListener(e, wake));
    };
  }, []);
  useEffect(() => { if (sheetOpen) setGlance(false); }, [sheetOpen]);

  const run = async (fn) => {
    setBusy(true);
    try {
      await fn();
    } finally {
      setBusy(false);
    }
  };
  const job = pickNow(jobs, now);
  const step = job && nextStep(job, t, part, jobName);
  if (step) step.line = step.line.charAt(0).toUpperCase() + step.line.slice(1);
  const coming = job ? job.parts.filter((p) => p.state === "coming") : [];
  const plate = job ? `KA 05 MP ${String(job.ro_id % 10000).padStart(4, "0")}` : "";
  const piece = job?.plan?.jobs?.find((x) => !x.done_at);
  const canFinish = !!(job && piece && onDone && job.parts.every((p) => p.fitted));
  const fitLabel = step?.fit?.length ? t("{parts} fitted", { parts: listOf(step.fit.map((p) => part(p.category || p.name))) }) : null;
  const probPart = job?.problem && job.parts.find((p) => p.part_no === job.problem.part_no || (p.category && p.category === job.problem.category));
  const finding = !!probPart && !["coming", ...AT_BAY].includes(probPart.state);
  const g = job && (partsLine(job, now, t, part) || { text: step.line, tone: "" });
  const inactiveWarn = inactive && (
    <Warn tone="wait" chip={t("Inactive")} action={<button className="btn btn-primary bbtn-sm" onClick={onBack}>{t("I'm back")}</button>}>
      {t("You're inactive: no new jobs come to you.")}
    </Warn>
  );

  return (
    <div className="bayd">
      <header className="bbar">
        <span className="bbar-who">
          <i className={`bbar-dot ${inactive ? "away" : ""}`} />
          <strong>{job?.bay || t("No bay")}</strong>
          <span>· {user?.name}</span>
        </span>
        <span className="bbar-clock">{fmtTime(clock)}</span>
        <span className="bbar-right">
          <LangSwitch compact />
          <Inbox notes={notes} log={log} unread={unread} onSeen={onSeen} onAck={onAck} jobs={jobs} />
          <Menu items={[
            job && [t("Hand over this job"), () => onHandOver(job)],
            !inactive && [jobs.length ? t("Hand over all & go inactive") : t("Go inactive"), onHandOverAll],
            inactive && [t("I'm back"), onBack],
          ]} />
        </span>
      </header>

      <main className={`bayd-main ${job ? "" : "no-job"}`}>
        {!job ? (
          <section className="bayd-now bayd-empty">
            {inactiveWarn}
            <p>{loading ? <span className="spinner" /> : inactive ? t("You're inactive. Tap “I'm back” to take jobs again.") : jobs.length ? t("All your jobs today are done.") : t("No jobs for you today.")}</p>
          </section>
        ) : (
          <>
            <div className="bayd-car">
              <BayCar vehicle={job.vehicle} parts={job.parts} seed={job.ro_id} />
              <small>{job.vehicle}</small>
            </div>
            <section className="bayd-now" aria-label={t("Now")}>
              <p className="bquiet">
                <span>{workOf(job, { part, job: jobName })} · RO #{job.ro_id} · {job.customer} · {plate} · {t("ready {time}", { time: fmtTime(job.pickup_at) })}</span>
                {job.delayed && <span className="bchip bchip-late">{t("was {time}", { time: fmtTime(job.promised_at) })}</span>}
              </p>
              {!underWay(job, now) && startOf(job, now) && (
                <p className="bfree">{t("You're free until {time}. Next: {customer}'s car in {bay}.", { time: fmtTime(new Date(startOf(job, now))), customer: job.customer, bay: job.bay })}</p>
              )}
              <p className="bstep">{step.line}</p>
              <div className="bnow-actions">
                {fitLabel && (
                  <button className="btn btn-primary bbtn" disabled={busy} onClick={() => run(async () => { for (const p of step.fit) await onFit(job, p, true); })}>
                    <Icon.Check width={20} height={20} /> {fitLabel}
                  </button>
                )}
                {canFinish && (
                  <button className="btn btn-primary bbtn" disabled={busy} onClick={() => run(() => onDone(job, piece.idx, true))}>
                    <Icon.Check width={20} height={20} />
                    {job.next_with ? t("Done · car goes to {name}", { name: job.next_with.tech }) : t("Job done")}
                  </button>
                )}
                {step.here === true && <button className="btn btn-primary bbtn" disabled={busy} onClick={() => run(() => onHere(job))}>{t("It's here")}</button>}
                <button className="btn btn-secondary bbtn" onClick={() => onReport(job)}>
                  <Icon.Wrench width={18} height={18} /> {t("Report a part")}
                </button>
              </div>
              {Array.isArray(step.here) && (
                <p className="bnow-wrong">
                  {t("Something wrong with it?")}
                  <button className="btn btn-ghost" disabled={busy} onClick={() => run(() => onProblem(job, "wrong"))}>{t("Wrong part")}</button>
                  <button className="btn btn-ghost" disabled={busy} onClick={() => run(() => onProblem(job, "damaged"))}>{t("Damaged")}</button>
                  <button className="btn btn-ghost" disabled={busy} onClick={() => run(() => onProblem(job, "wrong"))}>{t("Doesn't fit")}</button>
                </p>
              )}

              {inactiveWarn}
              {jobs
                .filter((j) => j !== job && j.parts.some((p) => p.state === "delivered" && !p.fitted))
                .map((j) => {
                  const here = j.parts.filter((p) => p.state === "delivered" && !p.fitted);
                  return (
                    <div key={`arrived-${j.ro_id}`} className="bcard warn warn-info arrived-else">
                      <span className="bchip bchip-info">{t("Delivered")}</span>
                      <span className="warn-text">
                        {t("{part} for {customer}'s car is at {bay}. Something wrong with it?", {
                          part: listOf(here.map((p) => part(p.category || p.name))),
                          customer: j.customer,
                          bay: here[0].delivered_to || j.bay,
                        })}
                      </span>
                      <span className="arrived-else-btns">
                        <button className="btn btn-ghost" disabled={busy} onClick={() => run(() => onProblem(j, "wrong"))}>{t("Wrong part")}</button>
                        <button className="btn btn-ghost" disabled={busy} onClick={() => run(() => onProblem(j, "damaged"))}>{t("Damaged")}</button>
                        <button className="btn btn-ghost" disabled={busy} onClick={() => run(() => onProblem(j, "wrong"))}>{t("Doesn't fit")}</button>
                      </span>
                    </div>
                  );
                })}
              {job.handover && (
                <Warn tone="info" chip={t("Handed over")} onClick={() => onHistory(job)}>
                  {t("From {name} · {reason}", { name: job.handover.from, reason: t(job.handover.reason_label) })}
                  {job.handover.note && <em> “{job.handover.note}”</em>} <u>{t("See what happened so far")}</u>
                </Warn>
              )}
              {probPart && (
                <Warn tone="bad" chip={t(job.problem.problem === "damaged" ? "Damaged" : "Wrong part")}>
                  {finding
                    ? t("The first {part} delivery was no good. Finding a new source.", { part: part(probPart.category || probPart.name).toLowerCase() })
                    : t("The first {part} delivery was no good. A new one is coming from {source}.", { part: part(probPart.category || probPart.name).toLowerCase(), source: shortSource(probPart.source) || "—" })}
                </Warn>
              )}
              {job.skipped && <Warn tone="bad" chip={t("Don't fit")}>{t("{by} decided not to go ahead with the {part}. Don't fit it.", { by: job.skipped.by, part: part(job.skipped.parts[0]).toLowerCase() })}</Warn>}
              {(job.deferred || []).map((d) => (
                <Warn key={d.category + d.declined_at} tone={d.this_visit ? "bad" : "info"} chip={t(d.this_visit ? "Don't fit" : "Still due")}>
                  {d.this_visit
                    ? t("{customer} said not now to the {part}. Don't fit it.", { customer: job.customer, part: part(d.category).toLowerCase() })
                    : t("{part} still due: declined on {date}. Mention it to {customer}.", { part: part(d.category), date: new Date(d.declined_at).toLocaleDateString(undefined, { day: "numeric", month: "short" }), customer: job.customer })}
                </Warn>
              ))}

              {finding && (
                <div className="bcard btrack">
                  <div className="btrack-top"><strong>{part(probPart.category || probPart.name)}</strong><span className="bchip bchip-wait">{t("Finding a new source")}</span></div>
                  <div className="btrack-eta"><span>{t("No van yet: it shows here once a new one is on its way.")}</span></div>
                </div>
              )}
              {coming.map((p) => <Tracker key={p.part_no} p={p} bay={job.bay} now={now} />)}

              {job.parts.length > 0 && (
                <ul className="bcard bparts">
                  {job.parts.map((p) => (
                    <li key={p.part_no} className={partLook(p).fitted ? "fitted" : ""}>
                      <FitTick p={p} busy={busy} onFit={(x, v) => run(() => onFit(job, x, v))} />
                      <span className="bparts-name">{part(p.category || p.name)} <code className="pno">{p.part_no}</code></span>
                      <StatePill p={p} />
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </>
        )}

        <aside className="bayd-next" aria-label={t("Your day")}>
          <div className="bnext-head">
            <h3 className="bnext-title">{t("Your day")}</h3>
            {notes.length > 1 && <button className="btn btn-ghost bbtn-sm" onClick={() => onAck(null)}>{t("Got it, all {n}", { n: notes.length })}</button>}
          </div>
          <Timeline jobs={jobs} nowJob={job} notes={notes} dayNotes={dayNotes} now={now} onAck={onAck} onDone={onDone} />
        </aside>
      </main>

      {job && (
        <button className="bmic" onPointerDown={(e) => { e.preventDefault(); onHold(job); }} onContextMenu={(e) => e.preventDefault()} aria-label={t("Hold to speak")}>
          <Icon.Mic width={26} height={26} />
          <span>{t("Hold to speak")}</span>
        </button>
      )}

      <AnimatePresence>
        {glance && job && (
          <motion.button className="bglance" onClick={() => setGlance(false)} initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}
                         transition={{ duration: 0.4 }} aria-label={t("Show the full view")}>
            <span className="bglance-time">{fmtTime(clock)}</span>
            <strong className="bglance-bay">{job.bay}</strong>
            <span className="bglance-job">{workOf(job, { part, job: jobName })} · {job.customer}</span>
            <span className={`bglance-part tone-${g.tone}`}>{g.text}</span>
            <span className="bglance-ready">{t("Ready")} {fmtTime(job.pickup_at)}</span>
            <small>{t("Tap anywhere for the full view")}</small>
          </motion.button>
        )}
      </AnimatePresence>
    </div>
  );
}
