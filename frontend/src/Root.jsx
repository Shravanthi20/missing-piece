import React, { useEffect } from "react";
import { setCustomerToken, setUser } from "./api.js";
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

export default function Root() {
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

function Routed({ role, id, full }) {
  if ((role === "tech" || role === "c") && id && framed(full)) {
    return <PhoneStage role={role} id={id} />;
  }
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
 * On a computer, the technician and customer apps are shown inside a phone, as in the Live view;
 * the app itself runs in the frame (same page, same address). On a real phone they fill the screen.
 */
function PhoneStage({ role, id }) {
  const src = window.location.hash;
  return (
    <div className="phone-stage">
      <header className="phone-stage-bar">
        <strong>Missing Piece</strong>
        <span className="subtle">{role === "tech" ? "Technician's phone" : "Customer's phone"}</span>
        <a className="btn btn-ghost btn-sm" href={`#/${role}/${id}/full`} title="The app at full size: two columns on a tablet-wide screen">
          {role === "tech" ? "Tablet view" : "Full screen"}
        </a>
        <a className="btn btn-ghost btn-sm" href="#/signin">
          Sign-in page
        </a>
      </header>
      <div className="device device-phone phone-stage-device">
        <iframe key={src} title={role === "tech" ? "Technician" : "Customer"} src={src} />
      </div>
    </div>
  );
}
