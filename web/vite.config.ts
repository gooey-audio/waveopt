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
        index: resolve(__dirname, "index.html"),
        studio: resolve(__dirname, "studio.html"),
      },
    },
  },
  plugins: [
    {
      // `/studio` is the deployed URL (Vercel cleanUrls); keep the dev server in step.
      name: "studio-route",
      configureServer(server) {
        server.middlewares.use((req, _res, next) => {
          if (req.url) req.url = req.url.replace(/^\/studio(\?|$)/, "/studio.html$1");
          next();
        });
      },
    },
  ],
});
