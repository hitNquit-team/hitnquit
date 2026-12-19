import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// In development the page runs on Vite (localhost:5173) and passes /demo/* to
// the demo server (scripts/demo_ui.py), which holds the signing key and talks
// to the API. `npm run build` writes dist/, which the demo server serves itself.
export default defineConfig({
  plugins: [react()],
  server: {
    host: "localhost",
    proxy: { "/demo": { target: "http://localhost:8080", changeOrigin: true } },
  },
});
