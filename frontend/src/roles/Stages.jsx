import React, { useEffect, useState } from "react";
import { PhoneFrame, StatusBar } from "../components/Phone.jsx";
import { Logo } from "../components/Art.jsx";

/*
 * The phone and tablet stages: the technician and customer apps shown inside a device on a
 * computer. Loaded only when one is opened (see Root.jsx).
 */

/**
 * The technician's bay tablet on a computer: a real tablet frame, landscape or portrait. The app
 * runs inside at the tablet's true size (so it keeps its two-column layout) and the whole tablet
 * is scaled to fit the window.
 */
const TABLET = { landscape: [1024, 700], portrait: [768, 1024], bezel: 14 };
const PHONE = { w: 390, h: 844, minH: 700 };

/** Scales a device of w x h to fill the window below the stage's header bar. */
function useFit(w, h) {
  const calc = () => Math.min(1.5, (window.innerWidth - 32) / w, (window.innerHeight - 84) / h);
  const [scale, setScale] = useState(calc);
  useEffect(() => {
    const fit = () => setScale(calc());
    fit();
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, [w, h]); // eslint-disable-line react-hooks/exhaustive-deps
  return scale;
}

export function TabletStage({ id }) {
  const [portrait, setPortrait] = useState(false);
  const [sw, sh] = TABLET[portrait ? "portrait" : "landscape"];
  const w = sw + TABLET.bezel * 2;
  const h = sh + TABLET.bezel * 2;
  const scale = useFit(w, h);
  return (
    <div className="phone-stage tablet-stage">
      <header className="phone-stage-bar">
        <strong className="brand"><Logo size={22} /> Missing Piece</strong>
        <span className="subtle">Technician's bay tablet</span>
        <a className="btn btn-ghost btn-sm" href={`#/tech/${id}`}>
          Phone view
        </a>
        <a className="btn btn-ghost btn-sm" href="#/signin">
          Sign-in page
        </a>
        <button className="btn btn-secondary btn-sm" onClick={() => setPortrait((p) => !p)} title="Turn the tablet">
          {portrait ? "Landscape" : "Portrait"}
        </button>
      </header>
      <div className="tablet-holder" style={{ width: w * scale, height: h * scale }}>
        <div className={`device device-tablet ${portrait ? "portrait" : ""}`} style={{ width: w, height: h, transform: `scale(${scale})` }}>
          <StatusBar />
          <iframe title="Technician tablet" src={`#/tech/${id}/full`} />
        </div>
      </div>
    </div>
  );
}

/**
 * On a computer, the technician and customer apps are shown inside a phone, as in the Live view;
 * the app itself runs in the frame (same page, same address). On a real phone they fill the screen.
 */
export function PhoneStage({ role, id }) {
  const src = window.location.hash;
  // The phone is sized by its width so the text stays readable: it may be a little shorter than a
  // real phone (never under minH) rather than shrink to fit the window's height.
  const scale = useFit(PHONE.w, PHONE.minH);
  const tall = Math.min(PHONE.h, (window.innerHeight - 84) / scale);
  return (
    <div className="phone-stage">
      <header className="phone-stage-bar">
        <strong className="brand"><Logo size={22} /> Missing Piece</strong>
        <span className="subtle">{role === "tech" ? "Technician's phone" : "Customer's phone"}</span>
        <a className="btn btn-ghost btn-sm" href={`#/${role}/${id}/full`} title="The app at full size: two columns on a tablet-wide screen">
          {role === "tech" ? "Tablet view" : "Full screen"}
        </a>
        <a className="btn btn-ghost btn-sm" href="#/signin">
          Sign-in page
        </a>
      </header>
      <div className="tablet-holder" style={{ width: PHONE.w * scale, height: tall * scale, "--fit": scale, "--tall": `${tall}px` }}>
        <PhoneFrame className="phone-stage-device" title={role === "tech" ? "Technician" : "Customer"} src={src} />
      </div>
    </div>
  );
}
