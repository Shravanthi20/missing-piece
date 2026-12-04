import React, { useEffect } from "react";
import { setUser } from "./api.js";
import App from "./App.jsx";
import Landing from "./roles/Landing.jsx";
import TechApp from "./roles/TechApp.jsx";
import ManagerApp from "./roles/ManagerApp.jsx";
import CustomerApp from "./roles/CustomerApp.jsx";
import LiveView from "./roles/LiveView.jsx";
import { useRoute } from "./roles/shell.jsx";
import { useLang } from "./roles/i18n.jsx";
import { autoTranslate } from "./roles/autoTranslate.js";

/**
 *   #/                 sign in as a technician, a manager or a customer
 *   #/tech/101         Ravi's jobs
 *   #/manager/201      Neha, Store A's service manager
 *   #/customer/4521    Sarah's car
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
  const onScreen = route.role === "tech" || route.role === "customer" ? lang : "en";
  useEffect(() => autoTranslate(onScreen), [onScreen]);
  return (
    <Boundary key={`${route.role}-${route.id}`}>
      <Routed {...route} />
    </Boundary>
  );
}

function Routed({ role, id }) {
  const app = { tech: TechApp, manager: ManagerApp, customer: CustomerApp }[role];
  setUser(app ? id : null);
  if (app) {
    const View = app;
    return <View key={`${role}-${id}`} id={id} />;
  }
  if (role === "live") return <LiveView />;
  if (role === "story") return <App />;
  return <Landing />;
}
