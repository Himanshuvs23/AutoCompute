import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

export default defineConfig({
  plugins: [react()],
  // Relative assets so the same build works inside Electron (file://) and the web.
  base: "./",
});
