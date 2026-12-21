import { resolve } from "node:path";
import { defineConfig } from "vite";

export default defineConfig({
  server: {
    port: 5173,
    proxy: { "/api": "http://127.0.0.1:8765" },
  },
  // The BEM solver worker loads its wasm via import.meta.url: keep it an ES module.
  worker: { format: "es" },
  build: {
    target: "es2022",
    chunkSizeWarningLimit: 2000,
    rollupOptions: {
      input: {
        // The studio is the home page; the modeller picker lives at /start.
        index: resolve(__dirname, "index.html"),
        ...(process.env.VITE_OMIT_EXTERIOR === "1" ? {} : { exterior: resolve(__dirname, "exterior.html") }),
        start: resolve(__dirname, "start.html"),
        findings: resolve(__dirname, "findings.html"),
        design: resolve(__dirname, "design.html"),
        presets: resolve(__dirname, "presets.html"),
      },
    },
  },
  plugins: [
    {
      // `/start`, `/findings`, `/presets` and `/design` are the deployed URLs (Vercel cleanUrls), and the
      // old `/studio` URL is the home page (vercel.json rewrite); keep the dev server in step.
      name: "studio-route",
      configureServer(server) {
        server.middlewares.use((req, _res, next) => {
          if (req.url) {
            req.url = req.url.replace(/^\/studio(\?|$)/, "/index.html$1").replace(/^\/(start|findings|presets|design)(\?|$)/, "/$1.html$2");
          }
          next();
        });
      },
    },
  ],
});
