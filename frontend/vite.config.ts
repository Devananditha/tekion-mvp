import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { resolve } from "node:path";

const api = process.env.PRAVEX_API ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": api, "/healthz": api, "/readyz": api } },
  preview: { port: 4173, proxy: { "/api": api, "/healthz": api, "/readyz": api } },
  build: {
    chunkSizeWarningLimit: 1200,
    sourcemap: false,
    rollupOptions: { input: { main: resolve(__dirname, "index.html"), cabin: resolve(__dirname, "cabin.html") } },
  },
});
