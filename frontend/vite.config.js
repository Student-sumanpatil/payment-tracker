import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The browser only talks to this dev server. Requests starting with /api are
// forwarded to FastAPI, so the app needs no CORS settings.
const target = process.env.VITE_API_TARGET || "http://127.0.0.1:8001";
const proxy = {
  "/api": { target, rewrite: (path) => path.replace(/^\/api/, "") },
};

export default defineConfig({
  plugins: [react()],
  server: { proxy },
  preview: { proxy },
  build: { chunkSizeWarningLimit: 800 },
});
