import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The built files are served by the API (ontostudio serve); in development Vite proxies /api to it.
export default defineConfig({
  plugins: [react()],
  build: { outDir: "dist", sourcemap: false },
  server: { proxy: { "/api": "http://localhost:8000" } },
});
