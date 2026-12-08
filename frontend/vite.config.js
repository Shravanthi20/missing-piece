import { createLogger, defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// 127.0.0.1, not localhost: uvicorn listens on IPv4 only, so "localhost" first tries ::1 and fails
// API_URL: a backend on another port or host for this dev proxy. (A hosted build calls the API
// directly instead: set VITE_API_URL at build time, see src/api.js. The API must then allow the
// app's address in CORS_ORIGINS.)
const API = process.env.API_URL || "http://127.0.0.1:8000";

/*
 * When the backend is down or restarting (uvicorn --reload restarts on every .py change), each
 * API call used to print a stack trace. Instead: answer 503 (the apps treat it as "can't reach
 * the server" and retry), and print one short hint at most every 10 seconds.
 */
const logger = createLogger();
const logError = logger.error;
let lastHint = 0;
logger.error = (msg, options) => {
  if (String(msg).includes("http proxy error")) {
    if (Date.now() - lastHint > 10000) {
      lastHint = Date.now();
      logger.warn(
        `Backend not reachable on ${API} (starting or restarting?). Start it with: cd backend; uvicorn main:app --reload --port 8000`,
        { timestamp: true },
      );
    }
    return;
  }
  logError(msg, options);
};

const proxyTo = {
  target: API,
  configure: (proxy) => {
    proxy.on("error", (err, req, res) => {
      if (res && "writeHead" in res && !res.headersSent && !res.writableEnded) {
        res.writeHead(503, { "Content-Type": "application/json" }).end(JSON.stringify({ detail: "Can't reach the server right now. Retrying…" }));
      }
    });
  },
};
const apiPaths = [
  "/notes",
  "/stalls",
  "/checks",
  "/board",
  "/repair-orders",
  "/system",
  "/demo",
  "/plans",
  "/lend-risk",
  "/bays",
  "/events",
  "/audit",
  "/scenarios",
  "/sourcing",
  "/schedule",
  "/messages",
  "/insights",
  "/translate",
  "/names",
  "/queue",
  "/health",
  "/stream",
  // Role apps
  "/auth",
  "/tech",
  "/manager",
  "/me/",
  "/payments",
  "/push",
];

export default defineConfig({
  customLogger: logger,
  plugins: [react()],
  server: {
    port: 5173,
    // Phones reach the dev server through an HTTPS tunnel (needed to install the app and get notifications)
    allowedHosts: [".trycloudflare.com", ".ngrok-free.app", ".ngrok.app", ".loca.lt"],
    proxy: Object.fromEntries(apiPaths.map((p) => [p, proxyTo])),
  },
});
