/// <reference types="vitest/config" />
import { defineConfig } from "vite";

export default defineConfig({
  // relative asset paths so the build works from any host or subfolder
  base: "./",
  server: { port: 10020 },
  test: { include: ["tests/**/*.test.ts"] },
});
