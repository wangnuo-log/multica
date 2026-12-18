import { execFileSync } from "node:child_process";
import { defineConfig } from "vite";
import tailwind from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";

export default defineConfig({
  root: fileURLToPath(new URL(".", import.meta.url)),
  base: "./",
  plugins: [
    react(),
    tailwind(),
    {
      name: "pi-dashboard-styles",
      resolveId(id) {
        if (id === "pi:styles") return "\0pi:styles";
      },
      load(id) {
        if (id === "\0pi:styles") {
          const script = fileURLToPath(new URL("styles.py", import.meta.url));
          return (
            "export default " +
            execFileSync("python3", ["-B", script], { encoding: "utf8" })
          );
        }
      },
    },
  ],
  resolve: { dedupe: ["react", "react-dom", "@tanstack/react-query"] },
  build: {
    target: "safari16",
    reportCompressedSize: false,
    chunkSizeWarningLimit: 20000,
    outDir: process.env.PI_UI_OUT,
    emptyOutDir: false,
    modulePreload: false,
  },
});
