import React from "react";
import ReactDOM from "react-dom/client";
import Root from "./Root.jsx";
import { startPwa } from "./pwa.js";
import "./tekion-theme.css";
import "./styles.css";
import "./roles/roles.css";
import "./roles/ui.css";

startPwa(); // installable app, phone notifications, offline shell

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <Root />
  </React.StrictMode>
);
