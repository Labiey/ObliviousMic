import { defineConfig } from "vite";
export default defineConfig({
  base: "/",
  server: {
    proxy: {
      "/api": "http://127.0.0.1:8765",
      "/ws": { target: "ws://127.0.0.1:8765", ws: true },
    },
  },
  build: { outDir: "../src/obliviousmic/web/static", emptyOutDir: true },
});
