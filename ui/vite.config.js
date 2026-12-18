import { defineConfig } from "vite";

// Tauri expects a fixed dev port and the production bundle under ../dist.
// The UI is fully offline: no external CDN/font/API URLs are referenced.
const host = process.env.TAURI_DEV_HOST;

export default defineConfig({
  clearScreen: false,
  server: {
    port: 1420,
    strictPort: true,
    host: host || "127.0.0.1",
    hmr: host
      ? { protocol: "ws", host, port: 1421 }
      : { protocol: "ws", host: "127.0.0.1", port: 1420 },
  },
  envPrefix: ["VITE_", "TAURI_"],
  build: {
    target: "es2021",
    minify: "esbuild",
    sourcemap: false,
    outDir: "dist",
  },
});
