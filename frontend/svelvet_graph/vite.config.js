// Builds the Svelvet network diagram into a static Streamlit component (no Node needed at runtime).
// Output: components/ontology_graph_svelvet/{index.html, assets/graph.js}
import { defineConfig } from "vite";
import { svelte } from "@sveltejs/vite-plugin-svelte";

export default defineConfig({
  base: "./",
  plugins: [svelte({ compilerOptions: { css: "injected" }, emitCss: false })],
  build: {
    outDir: "../../components/ontology_graph_svelvet",
    emptyOutDir: true,
    assetsDir: "assets",
    cssCodeSplit: false,
    rollupOptions: {
      output: {
        entryFileNames: "assets/graph.js",
        chunkFileNames: "assets/[name].js",
        assetFileNames: "assets/[name][extname]",
        inlineDynamicImports: true
      }
    }
  }
});
