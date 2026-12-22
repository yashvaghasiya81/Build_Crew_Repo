import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// `npm run build:frame`: the chat for customer websites (src/frame.tsx) as two static files the
// gateway serves from frontend/embed. widget.js in that folder is written by hand: keep it.
export default defineConfig({
  plugins: [react()],
  base: "/embed/",
  build: {
    outDir: "../embed",
    emptyOutDir: false,
    cssCodeSplit: false,
    rollupOptions: {
      input: "src/frame.tsx",
      output: { format: "iife", entryFileNames: "frame.js", assetFileNames: "embed[extname]" },
    },
  },
});
