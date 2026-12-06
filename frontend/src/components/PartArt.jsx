import React from "react";
import { isSuv } from "./Art.jsx";

const line = { fill: "none", stroke: "currentColor", strokeWidth: 1.1, strokeLinecap: "round", strokeLinejoin: "round" };

/**
 * A fine line drawing of a part, like a parts catalogue: a pump with its impeller and pulley, a pad
 * with its backing plate, a vented rotor, a battery with terminals, an alternator with its fins.
 * Anything not drawn here gets a plain gear outline.
 */
export function PartDrawing({ part = "", size = 34, className = "" }) {
  const p = String(part).toLowerCase();
  const svg = (children) => (
    <svg className={`partdraw ${className}`} width={size} height={size} viewBox="0 0 40 40" aria-hidden="true" {...line}>
      {children}
    </svg>
  );
  if (p.includes("pump"))
    return svg(
      <>
        <circle cx="16" cy="20" r="10" />
        <circle cx="16" cy="20" r="6.5" />
        <circle cx="16" cy="20" r="1.6" />
        <path d="M16 13.5v3M22.5 20h-3M16 26.5v-3M9.5 20h3M20.6 15.4l-2.1 2.1M20.6 24.6l-2.1-2.1M11.4 24.6l2.1-2.1M11.4 15.4l2.1 2.1" />
        <path d="M26 16h7a3 3 0 0 1 3 3v2a3 3 0 0 1-3 3h-7" />
        <path d="M33 16v-4M33 24v4" />
        <path d="M8 11l-3-3M24 11l3-3" />
        <circle cx="4.5" cy="7.5" r="1.2" />
        <circle cx="27.5" cy="7.5" r="1.2" />
      </>,
    );
  if (p.includes("pad"))
    return svg(
      <>
        <path d="M5 26q0-14 15-16q15 2 15 16l-3 3H8z" />
        <path d="M9 25q1-10 11-12q10 2 11 12l-2 2H11z" />
        <path d="M14 18v6M20 15v10M26 18v6" />
        <circle cx="8" cy="30" r="1.4" />
        <circle cx="32" cy="30" r="1.4" />
      </>,
    );
  if (p.includes("rotor") || p.includes("disc"))
    return svg(
      <>
        <circle cx="20" cy="20" r="15" />
        <circle cx="20" cy="20" r="12.5" />
        <circle cx="20" cy="20" r="6" />
        <circle cx="20" cy="20" r="2.2" />
        {[0, 72, 144, 216, 288].map((a) => {
          const r = (a * Math.PI) / 180;
          return <circle key={a} cx={20 + Math.cos(r) * 4} cy={20 + Math.sin(r) * 4} r=".8" />;
        })}
        {Array.from({ length: 12 }, (_, i) => {
          const r = (i * 30 * Math.PI) / 180;
          return <path key={i} d={`M${20 + Math.cos(r) * 8} ${20 + Math.sin(r) * 8}L${20 + Math.cos(r) * 11.5} ${20 + Math.sin(r) * 11.5}`} />;
        })}
      </>,
    );
  if (p.includes("battery"))
    return svg(
      <>
        <rect x="5" y="12" width="30" height="21" rx="2" />
        <path d="M5 17h30" />
        <rect x="9" y="8" width="5" height="4" rx=".8" />
        <rect x="26" y="8" width="5" height="4" rx=".8" />
        <path d="M10 24h3M11.5 22.5v3M27 24h3" />
        <path d="M17 28h6" />
      </>,
    );
  if (p.includes("alternator"))
    return svg(
      <>
        <circle cx="22" cy="21" r="12" />
        <circle cx="22" cy="21" r="4" />
        {Array.from({ length: 8 }, (_, i) => {
          const r = (i * 45 * Math.PI) / 180;
          return <path key={i} d={`M${22 + Math.cos(r) * 6} ${21 + Math.sin(r) * 6}L${22 + Math.cos(r) * 10} ${21 + Math.sin(r) * 10}`} />;
        })}
        <path d="M10 21H6a2 2 0 0 1-2-2v-1a2 2 0 0 1 2-2h4" />
        <path d="M5 16v-3M5 22v3" />
        <path d="M30 11l3-4M14 11l-3-4" />
      </>,
    );
  if (p.includes("strut") || p.includes("shock") || p.includes("suspension"))
    return svg(
      <>
        <path d="M20 3v6" />
        <rect x="14" y="9" width="12" height="3" rx="1" />
        <path d="M15 14l10 2.5M15 18l10 2.5M15 22l10 2.5M15 26l10 2.5" />
        <rect x="17" y="12" width="6" height="18" rx="1" />
        <path d="M20 30v5M16 35h8" />
      </>,
    );
  if (p.includes("filter"))
    return svg(
      <>
        <path d="M11 8h18v24a3 3 0 0 1-3 3H14a3 3 0 0 1-3-3z" />
        <ellipse cx="20" cy="8" rx="9" ry="2.5" />
        <circle cx="20" cy="8" r="2.5" />
        <path d="M11 14h18M11 29h18M15 14v15M20 14v15M25 14v15" />
      </>,
    );
  if (p.includes("oil") || p.includes("fluid") || p.includes("coolant"))
    return svg(
      <>
        <path d="M12 12h14l4 5v16a2 2 0 0 1-2 2H12a2 2 0 0 1-2-2V14a2 2 0 0 1 2-2z" />
        <path d="M17 12V8h5v4M15 6h9" />
        <rect x="14" y="20" width="12" height="9" rx="1" />
        <path d="M20 22.5s2 2.3 2 3.6a2 2 0 0 1-4 0c0-1.3 2-3.6 2-3.6z" />
      </>,
    );
  return svg(
    <>
      <circle cx="20" cy="20" r="5" />
      <path d="M20 6v4M20 30v4M6 20h4M30 20h4M10 10l3 3M27 27l3 3M30 10l-3 3M13 27l-3 3" />
      <circle cx="20" cy="20" r="10" />
    </>,
  );
}

const PICKUP = /(f-150|f150|ranger|hilux|tundra|silverado|ram 1500|tacoma|pickup|v-cross)/i;
export const bodyOf = (vehicle = "") => (PICKUP.test(vehicle) ? "pickup" : isSuv(vehicle) ? "suv" : "sedan");

/** A flat grey side profile by body type: sedan, SUV or pickup, facing right. */
export function CarSilhouette({ vehicle = "", width = 46, className = "" }) {
  const body = bodyOf(vehicle);
  const d = {
    sedan: "M3 19v-4q0-2 2-2.5l9-2 6-4.5q1.5-1 3.5-1h12q2 0 3.5 1l5 4 7 1.5q3 .7 3 3V19z",
    suv: "M3 19V9q0-2 2-3l5-3.5q1-.7 2.5-.7h27q2 0 3 1.2l4.5 5.5 6 1q3 .6 3 3.5V19z",
    pickup: "M3 19V10q0-1.5 1.5-1.5H30V5q0-1.3 1.3-1.3h10q1.7 0 2.6 1.3l4 5.5 6.6 1q2.5.5 2.5 3V19z",
  }[body];
  const glass = {
    sedan: "M17 10.5l4.5-3.3q1-.7 2.3-.7h11.6q1.4 0 2.4.8l4 3.2z",
    suv: "M9.5 8.5l3.8-3.3q.7-.6 1.7-.6h23.8q1 0 1.7.8l3.2 3.1z",
    pickup: "M32 10V6h9.3q.9 0 1.5.8l2.4 3.2z",
  }[body];
  return (
    <svg className={`carsil ${className}`} width={width} height={(width * 24) / 58} viewBox="0 0 58 24" role="img" aria-label={body}>
      <path d={d} className="carsil-body" />
      <path d={glass} className="carsil-glass" />
      <circle cx="14" cy="19" r="4" className="carsil-wheel" />
      <circle cx="46" cy="19" r="4" className="carsil-wheel" />
    </svg>
  );
}
