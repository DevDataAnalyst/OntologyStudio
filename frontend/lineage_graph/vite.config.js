// Builds the lineage diagram into a static Streamlit component (no Node needed at runtime).
// Output: components/lineage_graph/{index.html, assets/lineage.js, assets/lineage.css}
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  base: "./",
  plugins: [react()],
  build: {
    outDir: "../../components/lineage_graph",
    emptyOutDir: true,
    cssCodeSplit: false,
    rollupOptions: {
      output: {
        entryFileNames: "assets/lineage.js",
        chunkFileNames: "assets/[name].js",
        assetFileNames: "assets/lineage[extname]",
        inlineDynamicImports: true
      }
    }
  }
});
