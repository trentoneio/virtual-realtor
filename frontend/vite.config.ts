import react from "@vitejs/plugin-react";
import { loadEnv } from "vite";
import { defineConfig } from "vitest/config";

export default defineConfig(({ mode }) => {
  // The dev server runs inside Docker (scripts/npm.sh), where localhost is
  // the container; reach the API on the host by default.
  const { VITE_API_TARGET } = loadEnv(mode, ".", "VITE_");
  return {
    plugins: [react()],
    server: {
      proxy: { "/api": VITE_API_TARGET || "http://host.docker.internal:8000" },
    },
    test: {
      environment: "jsdom",
      setupFiles: ["./src/test-setup.ts"],
      globals: true,
    },
  };
});
