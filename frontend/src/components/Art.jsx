import React, { useId } from "react";

/**
 * Drawings used across the apps: the puzzle-piece mark, top-down and side-view cars, and a line
 * icon for each kind of part. All plain SVG, coloured from props so status colours stay in CSS.
 */

const PIECE = "M4 10a2 2 0 0 1 2-2h5a3.5 3.5 0 1 1 6 0h5a2 2 0 0 1 2 2v5a3.5 3.5 0 1 1 0 6v5a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2z";

/** The Missing Piece mark: one puzzle piece in the brand gradient. */
export function Logo({ size = 26, mono = false, className = "" }) {
  const id = useId().replace(/:/g, "");
  return (
    <svg className={`logo ${className}`} width={size} height={size} viewBox="0 0 30 30" aria-hidden="true">
      <defs>
        <linearGradient id={`g${id}`} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#087aff" />
          <stop offset="1" stopColor="#01b3ff" />
        </linearGradient>
      </defs>
      <path d={PIECE} fill={mono ? "currentColor" : `url(#g${id})`} />
    </svg>
  );
}

/** Just the piece outline, for the snap animation and empty states. */
export function Piece({ size = 22, className = "", fill = "currentColor" }) {
  return (
    <svg className={className} width={size} height={size} viewBox="0 0 30 30" aria-hidden="true">
      <path d={PIECE} fill={fill} />
    </svg>
  );
}

/** "All parts in place": the empty state, a finished puzzle of four pieces. */
export function AllInPlace({ title = "All parts in place", sub = "", small = false }) {
  return (
    <div className={`all-in-place ${small ? "small" : ""}`}>
      <svg width={small ? 56 : 84} height={small ? 56 : 84} viewBox="0 0 64 64" aria-hidden="true">
        <rect x="6" y="6" width="25" height="25" rx="5" className="aip-a" />
        <rect x="33" y="6" width="25" height="25" rx="5" className="aip-b" />
        <rect x="6" y="33" width="25" height="25" rx="5" className="aip-b" />
        <g className="aip-last">
          <rect x="33" y="33" width="25" height="25" rx="5" />
          <path d="M40 45.5l4 4 8-8" fill="none" stroke="#fff" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
        </g>
      </svg>
      <strong>{title}</strong>
      {sub && <small>{sub}</small>}
    </div>
  );
}

const SUV = /(cr-v|rav4|outback|f-150|suv|creta|seltos|xuv|fortuner|innova|scorpio|nexon|brezza|explorer|highlander)/i;
export const isSuv = (vehicle = "") => SUV.test(vehicle);

/** A car seen from above, nose up. `tone` picks the paint from CSS (.car-ok, .car-bad ...). */
export function TopCar({ vehicle = "", width = 44, className = "" }) {
  const suv = isSuv(vehicle);
  const h = Math.round(width * 1.75);
  return (
    <svg className={`topcar ${className}`} width={width} height={h} viewBox="0 0 40 70" aria-hidden="true">
      <rect className="tc-wheel" x="1" y="12" width="5" height="12" rx="2" />
      <rect className="tc-wheel" x="34" y="12" width="5" height="12" rx="2" />
      <rect className="tc-wheel" x="1" y="47" width="5" height="12" rx="2" />
      <rect className="tc-wheel" x="34" y="47" width="5" height="12" rx="2" />
      <rect className="tc-body" x="4" y="2" width="32" height="66" rx={suv ? 8 : 12} />
      <path className="tc-glass" d={suv ? "M8 18q12-5 24 0l-2 8H10z" : "M8 20q12-6 24 0l-2.5 9h-19z"} />
      <rect className="tc-roof" x="10" y={suv ? 27 : 30} width="20" height={suv ? 25 : 18} rx="3" />
      <path className="tc-glass" d={suv ? "M10 53h20l1.5 6q-11.5 3-23 0z" : "M10.5 49h19l1.5 6q-11 3.5-22 0z"} />
      <rect className="tc-light" x="8" y="3" width="6" height="2.5" rx="1" />
      <rect className="tc-light" x="26" y="3" width="6" height="2.5" rx="1" />
      <path className="tc-mirror" d="M3 22h-2.5v3H4zM37 22h2.5v3H36z" />
    </svg>
  );
}

/**
 * Each car's paint, the same on every screen (the technician's tablet and the customer's phone):
 * picked from the repair order number, so the RO the technician sees is the car the customer sees.
 */
export const PAINT_NAMES = ["silver", "blue", "red", "graphite", "green", "pearl"];
export const paintIndex = (seed = "") =>
  (typeof seed === "number" ? seed : [...String(seed)].reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7)) % PAINT_NAMES.length;

/** The same paints for the side view: [base, light, dark], in PAINT_NAMES order. */
const PAINTS = [
  ["#dde2e9", "#fbfcfd", "#9aa3b0"], // silver
  ["#2f62c4", "#7fa6ee", "#173a7a"], // blue
  ["#c62828", "#f07a7a", "#7d1414"], // red
  ["#4d5561", "#8b95a3", "#2b3038"], // graphite
  ["#2f7a5a", "#7cc4a2", "#1f4d3a"], // green
  ["#ece6da", "#fffdf8", "#c9c2b4"], // pearl
];
const paintFor = (seed) => PAINTS[paintIndex(seed)];

function Wheel({ cx, id }) {
  const spokes = Array.from({ length: 5 }, (_, i) => {
    const a = (i * 72 - 90) * (Math.PI / 180);
    return `M${cx + Math.cos(a) * 4} ${96 + Math.sin(a) * 4}L${cx + Math.cos(a) * 13} ${96 + Math.sin(a) * 13}`;
  });
  return (
    <g>
      <circle cx={cx} cy="96" r="22" fill="#15181d" />
      <circle cx={cx} cy="96" r="21" fill="none" stroke="#2a2e35" strokeWidth="2" />
      <circle cx={cx} cy="96" r="14.5" fill={`url(#rim${id})`} />
      <path d={spokes.join("")} stroke="#5d6470" strokeWidth="3.4" strokeLinecap="round" />
      <path d={spokes.join("")} stroke="#e4e8ee" strokeWidth="1.6" strokeLinecap="round" />
      <circle cx={cx} cy="96" r="14.5" fill="none" stroke="#8b929d" strokeWidth="1.2" />
      <circle cx={cx} cy="96" r="3.6" fill="#3a3f47" stroke="#c8ced6" strokeWidth="1" />
    </g>
  );
}

/** A car from the side, facing right, for the customer's screen: an SUV or a sedan, painted per car. */
export function SideCar({ vehicle = "", seed, className = "" }) {
  const suv = isSuv(vehicle);
  const id = useId().replace(/:/g, "");
  const [base, light, dark] = paintFor(seed ?? vehicle);
  const body = suv
    ? "M22 96L20 54Q20 44 29 40L46 22Q52 16 64 16L196 16Q207 16 213 23L238 50L283 56Q302 60 302 76L302 96L278 96A28 28 0 0 0 222 96L98 96A28 28 0 0 0 42 96Z"
    : "M18 96L16 80Q16 70 27 68L66 62L104 40Q111 35 121 35L196 35Q206 35 214 41L246 62L291 68Q306 71 306 84L306 96L278 96A28 28 0 0 0 222 96L98 96A28 28 0 0 0 42 96Z";
  const glass = suv
    ? "M47 50L60 27Q63 21 71 21L194 21Q202 21 207 27L230 50Z"
    : "M79 62L107 42Q112 39 121 39L196 39Q203 39 208 43L236 62Z";
  const pillars = suv ? [[128, 19, 8, 33], [72, 20, 7, 31]] : [[150, 37, 7, 27]];
  const belt = suv ? 52 : 64;
  return (
    <svg className={`sidecar ${className}`} viewBox="0 0 320 128" aria-hidden="true">
      <defs>
        <linearGradient id={`paint${id}`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor={light} />
          <stop offset=".38" stopColor={base} />
          <stop offset=".62" stopColor={base} />
          <stop offset="1" stopColor={dark} />
        </linearGradient>
        <linearGradient id={`glass${id}`} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#5b6f8c" />
          <stop offset=".45" stopColor="#1f2a3b" />
          <stop offset="1" stopColor="#0f1520" />
        </linearGradient>
        <radialGradient id={`rim${id}`} cx=".4" cy=".35" r=".8">
          <stop offset="0" stopColor="#f2f4f7" />
          <stop offset=".7" stopColor="#a7aeb8" />
          <stop offset="1" stopColor="#6b7280" />
        </radialGradient>
        <radialGradient id={`shadow${id}`} cx=".5" cy=".5" r=".5">
          <stop offset="0" stopColor="#0f172a" stopOpacity=".32" />
          <stop offset="1" stopColor="#0f172a" stopOpacity="0" />
        </radialGradient>
      </defs>
      <ellipse cx="162" cy="118" rx="150" ry="9" fill={`url(#shadow${id})`} />
      <circle cx="70" cy="96" r="26" fill="#1b1e24" />
      <circle cx="250" cy="96" r="26" fill="#1b1e24" />
      <path d={body} fill={`url(#paint${id})`} stroke={dark} strokeWidth="1" strokeLinejoin="round" />
      {suv && <path d="M66 14H200" stroke={dark} strokeWidth="3" strokeLinecap="round" />}
      <path d={glass} fill={`url(#glass${id})`} />
      <path d={glass} fill="none" stroke="#0b0f16" strokeWidth="1.4" strokeLinejoin="round" />
      {pillars.map(([x, y, w, h]) => <rect key={x} x={x} y={y} width={w} height={h} fill="#141922" />)}
      <path d={suv ? "M84 22L122 22L88 49L66 49Z" : "M122 40L146 40L118 60L100 60Z"} fill="#fff" opacity=".12" />
      <path d={`M24 ${belt + 6}Q160 ${belt} 296 ${belt + 7}`} fill="none" stroke={light} strokeWidth="1.6" opacity=".7" />
      <path d={`M${suv ? 135 : 157} ${belt}V93M${suv ? 214 : 222} ${belt + 2}Q217 78 214 93M${suv ? 62 : 84} ${belt + 1}Q59 76 63 92`} fill="none" stroke={dark} strokeWidth="1.1" opacity=".75" />
      <rect x={suv ? 114 : 136} y={belt + 6} width="13" height="3.2" rx="1.6" fill={dark} opacity=".8" />
      <rect x={suv ? 196 : 205} y={belt + 6} width="13" height="3.2" rx="1.6" fill={dark} opacity=".8" />
      <path d={suv ? "M222 46Q228 40 234 44L236 50L224 51Z" : "M226 58Q232 52 238 56L240 62L228 63Z"} fill={base} stroke={dark} strokeWidth=".8" />
      <path d={suv ? "M282 57Q298 59 301 66L288 67Q281 64 282 57Z" : "M288 69Q301 71 304 77L291 78Q285 75 288 69Z"} fill="#fff6d1" stroke="#c9b56a" strokeWidth=".8" />
      <path d={suv ? "M20 46L28 44L28 60L20 61Z" : "M16 72L26 70L26 79L16 80Z"} fill="#d23b3b" />
      {suv ? (
        <>
          <path d="M24 86H40A30 30 0 0 1 100 86H220A30 30 0 0 1 280 86H300V95H24Z" fill="#2b3038" />
          <path d="M37 96A33 33 0 0 1 103 96M217 96A33 33 0 0 1 283 96" fill="none" stroke="#2b3038" strokeWidth="6" />
        </>
      ) : (
        <path d="M22 92H302" stroke="#1b1e24" strokeWidth="5" strokeLinecap="round" opacity=".55" />
      )}
      <path d="M300 82H307V90H300Z" fill="#2a2e35" opacity=".7" />
      <Wheel cx={70} id={id} />
      <Wheel cx={250} id={id} />
    </svg>
  );
}

const stroke = { fill: "none", stroke: "currentColor", strokeWidth: 1.7, strokeLinecap: "round", strokeLinejoin: "round" };

/** One line icon per kind of part; anything unknown gets a wrench. */
export function PartIcon({ part = "", size = 18 }) {
  const p = String(part).toLowerCase();
  const svg = (children) => (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" {...stroke}>
      {children}
    </svg>
  );
  if (p.includes("battery")) return svg(<><rect x="3" y="7" width="18" height="12" rx="2" /><path d="M7 7V5h3v2M14 7V5h3v2M7 13h3M15.5 11.5v3M14 13h3" /></>);
  if (p.includes("pad") || p.includes("brake")) return svg(<><circle cx="12" cy="12" r="8" /><circle cx="12" cy="12" r="2.5" /><path d="M16.5 5.5q3 2.5 3 6.5" strokeWidth="3" /></>);
  if (p.includes("rotor") || p.includes("disc")) return svg(<><circle cx="12" cy="12" r="8.5" /><circle cx="12" cy="12" r="3" /><path d="M12 5v1.5M19 12h-1.5M12 19v-1.5M5 12h1.5" /></>);
  if (p.includes("pump")) return svg(<><circle cx="12" cy="12" r="7" /><path d="M12 12l4-3M12 12l-1 5M12 12l-4-2.5M19 12h3M2 12h3" /></>);
  if (p.includes("filter")) return svg(<><rect x="6" y="4" width="12" height="16" rx="3" /><path d="M6 9h12M6 15h12M10 9v6M14 9v6" /></>);
  if (p.includes("oil") || p.includes("coolant") || p.includes("fluid")) return svg(<path d="M12 3s6 7 6 11a6 6 0 0 1-12 0c0-4 6-11 6-11z" />);
  if (p.includes("tyre") || p.includes("tire") || p.includes("wheel")) return svg(<><circle cx="12" cy="12" r="8.5" /><circle cx="12" cy="12" r="4" /></>);
  if (p.includes("belt")) return svg(<><circle cx="7" cy="8" r="3.5" /><circle cx="17" cy="16" r="3.5" /><path d="M4 9.5l10 9M10 6.5l10 9" /></>);
  if (p.includes("plug") || p.includes("spark")) return svg(<><path d="M12 2v4M9 6h6v4H9zM10 10h4v6l-2 2-2-2z" /><path d="M12 18v4" /></>);
  if (p.includes("shock") || p.includes("strut") || p.includes("suspension")) return svg(<><path d="M12 2v4M12 18v4M9 6h6v12H9z" /><path d="M9 9l6 2M9 12l6 2M9 15l6 2" /></>);
  if (p.includes("light") || p.includes("bulb") || p.includes("lamp")) return svg(<><path d="M9 18h6M10 21h4" /><path d="M12 3a6 6 0 0 0-3.5 10.9V16h7v-2.1A6 6 0 0 0 12 3z" /></>);
  return svg(<path d="M14.5 6.5a4 4 0 0 0-5.3 5.3L3.5 17.5 6.5 20.5l5.7-5.7a4 4 0 0 0 5.3-5.3l-2.6 2.6-2.4-.6-.6-2.4z" />);
}
