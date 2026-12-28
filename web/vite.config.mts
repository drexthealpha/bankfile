import tailwindcss from "@tailwindcss/vite"
import { fileURLToPath } from "node:url"
import { defineConfig } from "vite"

export default defineConfig({
  base: "./", // the folder works under any address
  publicDir: false,
  esbuild: { jsx: "automatic" },
  plugins: [tailwindcss()],
  resolve: { alias: { "@": fileURLToPath(new URL("src", import.meta.url)) } },
  build: {
    outDir: process.env.OUT ?? "../pages",
    emptyOutDir: false, // check.js, the two libraries and the icon stand there and are no part of the build
    modulePreload: false,
    chunkSizeWarningLimit: 1500,
    rollupOptions: { output: { entryFileNames: "app.js", chunkFileNames: "[name].js", assetFileNames: "[name][extname]" } },
  },
})
