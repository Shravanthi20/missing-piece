import React, { Suspense, lazy, useEffect, useState } from "react";
import { api, isPresentationRunning, onPresentationChange, setCustomerToken, setUser } from "./api.js";
import Welcome from "./roles/Welcome.jsx";
import { useRoute } from "./roles/route.js";
import { useLang } from "./roles/lang.js";

/*
 * Each app loads when it is opened: the landing page (Welcome) is all a first visit downloads.
 */
const load = {
  story: () => import("./App.jsx"),
  signin: () => import("./roles/Landing.jsx"),
  how: () => import("./roles/HowToUse.jsx"),
  tech: () => import("./roles/TechApp.jsx"),
  manager: () => import("./roles/ManagerApp.jsx"),
  c: () => import("./roles/CustomerApp.jsx"),
  live: () => import("./roles/LiveView.jsx"),
};
const App = lazy(load.story);
const Landing = lazy(load.signin);
const HowToUse = lazy(load.how);
const TechApp = lazy(load.tech);
const ManagerApp = lazy(load.manager);
const CustomerApp = lazy(load.c);
const LiveView = lazy(load.live);
const DemoBar = lazy(() => import("./roles/Director.jsx").then((m) => ({ default: m.DemoBar })));
const TabletStage = lazy(() => import("./roles/Stages.jsx").then((m) => ({ default: m.TabletStage })));
const PhoneStage = lazy(() => import("./roles/Stages.jsx").then((m) => ({ default: m.PhoneStage })));

/** While an app's code downloads (once; the browser keeps it). */
function Loading() {
  return (
    <div className="role-loading" role="status" aria-live="polite" style={{ padding: "48px 24px", textAlign: "center", opacity: 0.7 }}>
      Loading…
    </div>
  );
}

/**
 * The hosted demo is shared: while someone presents the guided walkthrough, every other visitor
 * can watch but the demo controls (reset, the shop clock, the Director) are paused for them.
 */
function PresentationBanner() {
  const [on, setOn] = useState(isPresentationRunning);
  useEffect(() => onPresentationChange(setOn), []);
  if (!on || window.self !== window.top) return null;
  return (
    <div
      className="presentation-banner"
      role="status"
      style={{
        position: "fixed",
        top: 8,
        left: "50%",
        transform: "translateX(-50%)",
        zIndex: 10000,
        maxWidth: "calc(100vw - 24px)",
        padding: "8px 16px",
        borderRadius: 999,
        background: "rgba(11, 16, 22, 0.92)",
        border: "1px solid #00c3b4",
        color: "#e8f6f4",
        font: "500 13px/1.35 Manrope, system-ui, sans-serif",
        boxShadow: "0 6px 24px rgba(0,0,0,0.35)",
        pointerEvents: "none",
        textAlign: "center",
      }}
    >
      A presentation is running — you can watch, changes are paused
    </div>
  );
}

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
  useEffect(() => {
    // The translator (and its word lists) loads only once a screen needs another language
    if (onScreen === "en" && !translator) return undefined;
    let on = true;
    import("./roles/autoTranslate.js")
      .then((m) => {
        translator = m;
        if (on) m.autoTranslate(onScreen);
      })
      .catch(() => {});
    return () => {
      on = false;
    };
  }, [onScreen]);
  return (
    <>
      <PresentationBanner />
      <Boundary key={`${route.role}-${route.id}`}>
        <Suspense fallback={<Loading />}>
          <Routed {...route} />
        </Suspense>
      </Boundary>
    </>
  );
}

let translator = null; // roles/autoTranslate.js, once loaded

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
        <Suspense fallback={null}>
          <DemoBar />
        </Suspense>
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
