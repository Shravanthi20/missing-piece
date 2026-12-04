import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const API = "http://localhost:8000";
const apiPaths = [
  "/notes",
  "/stalls",
  "/checks",
  "/board",
  "/repair-orders",
  "/system",
  "/demo",
  "/plans",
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
  // Role apps
  "/auth",
  "/tech",
  "/manager",
  "/me/",
  "/payments",
];

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: Object.fromEntries(apiPaths.map((p) => [p, API])),
  },
});
