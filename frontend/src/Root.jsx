import React, { useEffect, useState } from "react";
import { api, setCustomerToken, setUser } from "./api.js";
import App from "./App.jsx";
import Landing from "./roles/Landing.jsx";
import Welcome from "./roles/Welcome.jsx";
import HowToUse from "./roles/HowToUse.jsx";
import TechApp from "./roles/TechApp.jsx";
import ManagerApp from "./roles/ManagerApp.jsx";
import CustomerApp from "./roles/CustomerApp.jsx";
import LiveView from "./roles/LiveView.jsx";
import { useRoute } from "./roles/shell.jsx";
import { useLang } from "./roles/i18n.jsx";
import { autoTranslate } from "./roles/autoTranslate.js";
import { PhoneFrame, StatusBar } from "./components/Phone.jsx";
import { Logo } from "./components/Art.jsx";
import { DemoBar } from "./roles/Director.jsx";

/*
 * Inside the Live view's frames, the presenter's keys (→ next, ← back, P pause) still reach the
 * walkthrough after a tap in a phone moved the focus into it. Typing in a field is left alone.
 */
if (typeof window !== "undefined" && window.self !== window.top) {
  window.addEventListener("keydown", (e) => {
    const el = e.target;
    if (el && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName))) return;
    if (["ArrowRight", "ArrowLeft", "p", "P"].includes(e.key) && !e.metaKey && !e.ctrlKey && !e.altKey) {
      window.parent.postMessage({ type: "mp-key", key: e.key }, window.location.origin);
    }
  });
}

/**
 *   #/                 the landing page: what Missing Piece is
 *   #/signin           sign in as a technician, a manager or a customer
 *   #/how              how to use it: step-by-step walkthroughs of every flow and edge case
 *   #/tech/101         Ravi's jobs
 *   #/manager/201      Neha, Store A's service manager
 *   #/c/<token>        a customer's car, from the private link in their text
 *   #/live             all three side by side, for presenting
 *   #/story            the guided story (the original single-screen walkthrough)
 */
class Boundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }
  static getDerivedStateFromError(error) {
    return { error };
  }
  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="role-error">
        <h2>Something went wrong on this screen</h2>
        <p className="subtle">{String(this.state.error.message || this.state.error)}</p>
        <button className="btn btn-primary" onClick={() => window.location.reload()}>
          Reload
        </button>
      </div>
    );
  }
}

/**
 * A demo reset starts the day again everywhere: every open screen (and every frame inside one)
 * reloads when the demo epoch changes. Tabs in this browser hear it at once; other devices within a
 * few seconds.
 */
function useReloadOnReset() {
  useEffect(() => {
    let known = null;
    let stopped = false;
    const reload = () => {
      if (stopped) return;
      try {
        window.__mpCheckout?.close(); // an open payment from before the reset belongs to a day that's gone
      } catch {
        /* already closed */
      }
      window.location.reload();
    };
    let channel = null;
    try {
      channel = new BroadcastChannel("mp-demo-reset");
      channel.onmessage = (e) => {
        if (e.data && e.data !== known && e.data !== window.__mpResetBy) reload();
      };
    } catch {
      channel = null;
    }
    const check = async () => {
      try {
        const s = await api.status();
        if (window.__mpResetting) return; // this page's own reset: the new day is known when it answers
        const epoch = s?.demo_epoch || "";
        if (known === null) known = epoch;
        else if (epoch !== known) {
          // The page that pressed reset already shows the fresh day
          if (window.__mpResetBy === epoch) known = epoch;
          else reload();
        }
      } catch {
        /* offline: try again */
      }
    };
    check();
    const id = setInterval(check, 4000);
    return () => {
      stopped = true;
      clearInterval(id);
      channel?.close();
    };
  }, []);
}

export default function Root() {
  useReloadOnReset();
  const route = useRoute();
  const lang = useLang();
  // Lines the backend writes in English are translated on the technician's and customer's screens
  const onScreen = route.role === "tech" || route.role === "c" ? lang : "en";
  useEffect(() => autoTranslate(onScreen), [onScreen]);
  return (
    <Boundary key={`${route.role}-${route.id}`}>
      <Routed {...route} />
    </Boundary>
  );
}

/**
 * The phone frame is only for showing the apps on a computer. A phone, a tablet (touch screen),
 * the installed app, or #/tech/101/full (tablet layout on a computer) gets the app itself.
 */
function framed(full) {
  if (full || window.self !== window.top || window.innerWidth <= 640) return false;
  const installed = window.matchMedia?.("(display-mode: standalone)").matches || window.navigator.standalone;
  const touch = window.matchMedia?.("(pointer: coarse)").matches;
  return !installed && !touch;
}

/** The demo controls above a single app: on a computer, not inside the Live view's frames. */
const onComputer = () => window.self === window.top && window.innerWidth > 640 && !window.matchMedia?.("(pointer: coarse)").matches;

function Routed(props) {
  const { role, id, full } = props;
  if ((role === "tech" || role === "c") && id && framed(full)) {
    return <PhoneStage role={role} id={id} />;
  }
  if (role === "tech" && id && full && onComputer()) {
    return <TabletStage id={id} />;
  }
  if (role === "manager" && id && onComputer()) {
    return (
      <>
        <DemoBar />
        <RoleApp {...props} />
      </>
    );
  }
  return <RoleApp {...props} />;
}

function RoleApp({ role, id }) {
  setCustomerToken(role === "c" ? id : null);
  if (role === "c") {
    setUser(null);
    return <CustomerApp key={`c-${id}`} id={id} />;
  }
  if (role === "customer") return <OldCustomerLink />;
  const app = { tech: TechApp, manager: ManagerApp }[role];
  setUser(app ? id : null);
  if (app) {
    const View = app;
    return <View key={`${role}-${id}`} id={id} />;
  }
  if (role === "live") return <LiveView />;
  if (role === "story") return <App />;
  if (role === "signin") return <Landing />;
  if (role === "how") return <HowToUse />;
  return <Welcome />;
}

/** #/customer/4521 no longer opens a car: the number could be changed to see someone else's. */
function OldCustomerLink() {
  return (
    <div className="role-error">
      <h2>This link has changed</h2>
      <p className="subtle">Customers now open their car from the private link in their text. On the demo sign-in page, pick the customer.</p>
      <a className="btn btn-primary" href="#/signin">Sign-in page</a>
    </div>
  );
}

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

function TabletStage({ id }) {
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
function PhoneStage({ role, id }) {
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
