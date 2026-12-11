import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development the console runs on :5173 and proxies API calls to AURIX Core on :8400.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": "http://127.0.0.1:8400", "/health": "http://127.0.0.1:8400" },
  },
});
