import { fileURLToPath } from "node:url";

import { defineConfig } from "vitest/config";

// Unit tests for pure modules (lib/). Run: npm test
export default defineConfig({
  resolve: {
    // Mirror tsconfig "paths": { "@/*": ["./src/*"] }
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  test: {
    environment: "jsdom",
    include: ["tests/unit/**/*.test.ts", "src/**/*.test.ts"],
    setupFiles: ["./tests/unit/setup.ts"],
    restoreMocks: true,
    unstubGlobals: true,
    unstubEnvs: true,
    coverage: {
      provider: "v8",
      include: ["src/lib/**/*.ts"],
      reporter: ["text-summary", "html"],
    },
  },
});
