import { fileURLToPath } from "node:url";

import { defineConfig } from "vitest/config";

// Unit tests for pure modules (lib/). Run: npm test
export default defineConfig({
  resolve: {
    // Mirror tsconfig "paths": { "@/*": ["./src/*"] }
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  // tsconfig has "jsx": "preserve" (Next compiles JSX); tests importing .tsx components
  // need it compiled here with the React 17+ automatic runtime.
  oxc: { jsx: { runtime: "automatic" } },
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
