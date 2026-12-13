/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// /api/* goes to the backend in development (the /api prefix is removed): fetch("/api/items") -> backend /items
const backend = process.env.VITE_BACKEND_URL || process.env.VITE_API_URL || "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": { target: backend, changeOrigin: true, rewrite: p => p.replace(/^\/api/, "") } } },
  test: { environment: "jsdom", globals: false },
});
