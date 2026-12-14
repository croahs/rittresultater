import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// What Cloudflare Pages serves; the site reads data/*.json at runtime.
export default defineConfig({
  base: "./",
  plugins: [react()],
  server: { fs: { allow: [".."] } },
});
