import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/notes": "http://localhost:8000",
      "/stalls": "http://localhost:8000",
      "/checks": "http://localhost:8000",
      "/plans": "http://localhost:8000",
      "/bays": "http://localhost:8000",
      "/events": "http://localhost:8000",
      "/audit": "http://localhost:8000",
      "/scenarios": "http://localhost:8000",
      "/health": "http://localhost:8000"
    }
  }
});
