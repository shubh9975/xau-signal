import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig, loadEnv } from "vite";

export default defineConfig(({ mode }) => {
  // Hosted builds (Vercel sets VERCEL=1, or REQUIRE_API_URL=1 elsewhere) must point at the real API:
  // without this a missing VITE_API_URL silently ships a bundle that calls http://localhost:8000.
  const env = loadEnv(mode, process.cwd(), "VITE_");
  const hosted = process.env.VERCEL === "1" || process.env.REQUIRE_API_URL === "1";
  if (mode === "production" && hosted && !/^https:\/\//.test(env.VITE_API_URL ?? "")) {
    throw new Error(`VITE_API_URL must be set to your https:// API URL for hosted builds (got "${env.VITE_API_URL ?? ""}")`);
  }
  return {
    plugins: [react(), tailwindcss()],
    server: { port: 3000 },
    preview: { port: 3000 },
    build: {
      target: "es2022",
      // No source maps in hosted builds unless asked (SOURCEMAP=1, e.g. to upload to an error tracker):
      // anything in dist/ is publicly downloadable from the CDN.
      sourcemap: process.env.SOURCEMAP === "1" ? "hidden" : !hosted,
      rollupOptions: {
        output: {
          // separate long-cached vendor chunks (Vite 8 / rolldown requires a function here)
          manualChunks(id: string) {
            if (id.includes("node_modules/lightweight-charts") || id.includes("node_modules/fancy-canvas")) return "charts";
            if (id.includes("node_modules/react")) return "react";
            return undefined;
          },
        },
      },
    },
    test: { environment: "node", include: ["src/**/*.test.{ts,tsx}"] },
  };
});
