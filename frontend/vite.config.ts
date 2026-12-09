/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// Monolith deploy: FastAPI (app/app.py) serves the built bundle from ../app/static (/assets mounted).
// Local dev: Vite on :5187 proxies /api to the backend on :8070 (scripts/local_server.sh).
export default defineConfig({
  plugins: [react(), tailwindcss()],
  build: {
    outDir: "../app/static",
    emptyOutDir: true,
    chunkSizeWarningLimit: 1800,
    rollupOptions: {
      output: {
        manualChunks(id: string) {
          if (id.includes("node_modules/@xyflow")) return "flow";
          if (id.includes("node_modules/recharts") || id.includes("node_modules/d3-") || id.includes("node_modules/victory-vendor")) return "charts";
          if (id.includes("node_modules/framer-motion") || id.includes("node_modules/motion-")) return "motion";
          if (id.includes("node_modules/react") || id.includes("node_modules/scheduler") || id.includes("node_modules/react-router")) return "react";
          return undefined;
        },
      },
    },
  },
  server: { port: 5187, strictPort: true, proxy: { "/api": { target: "http://localhost:8070", changeOrigin: true } } },
  test: { environment: "jsdom", setupFiles: ["src/test/setup.ts"], restoreMocks: true, include: ["src/**/*.test.{ts,tsx}"], css: false },
});
