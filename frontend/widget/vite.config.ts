import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// `npm run dev` serves index.html (a demo host page that loads src/embed.tsx).
// `npm run build` produces one self-contained script, dist/widget.js, that any website can
// include with a <script> tag (CSS is inlined into it; see src/embed.tsx).
export default defineConfig(({ command }) => ({
  plugins: [react()],
  server: { host: "0.0.0.0", port: 5174 },
  // Library builds don't replace this for dependencies; React needs it to pick its prod build.
  define: command === "build" ? { "process.env.NODE_ENV": JSON.stringify("production") } : {},
  build: {
    lib: {
      entry: "src/embed.tsx",
      // Not "BuildCrewWidget": the IIFE's top-level var would overwrite window.BuildCrewWidget.
      name: "BuildCrewWidgetBundle",
      formats: ["iife"],
      fileName: () => "widget.js",
    },
  },
}));
