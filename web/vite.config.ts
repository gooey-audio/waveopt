import { resolve } from "node:path";
import { defineConfig } from "vite";

export default defineConfig({
  server: {
    port: 5173,
    proxy: { "/api": "http://127.0.0.1:8765" },
    // The CAD view imports its part template from ../cad/templates (docs/cad.md).
    fs: { allow: [resolve(__dirname), resolve(__dirname, "../cad/templates")] },
  },
  // The BEM solver worker loads its wasm via import.meta.url: keep it an ES module.
  worker: { format: "es" },
  build: {
    target: "es2022",
    chunkSizeWarningLimit: 2000,
    rollupOptions: {
      input: {
        index: resolve(__dirname, "index.html"),
        studio: resolve(__dirname, "studio.html"),
        findings: resolve(__dirname, "findings.html"),
        design: resolve(__dirname, "design.html"),
        presets: resolve(__dirname, "presets.html"),
      },
    },
  },
  plugins: [
    {
      // `/studio`, `/findings`, `/presets` and `/design` are the deployed URLs (Vercel cleanUrls); keep the dev server in step.
      name: "studio-route",
      configureServer(server) {
        server.middlewares.use((req, _res, next) => {
          if (req.url) req.url = req.url.replace(/^\/(studio|findings|presets|design)(\?|$)/, "/$1.html$2");
          next();
        });
      },
    },
  ],
});
