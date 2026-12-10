import path from "node:path";

import { defineConfig } from "vitest/config";

// Load apps/web/.env so integration tests reach the Neon dev branch.
try {
  process.loadEnvFile(path.resolve(import.meta.dirname, ".env"));
} catch {
  // No .env: database tests are skipped.
}

export default defineConfig({
  resolve: {
    alias: {
      "@": path.resolve(import.meta.dirname),
      // server-only throws outside a React Server environment; tests run in Node.
      "server-only": path.resolve(import.meta.dirname, "tests/empty.ts"),
    },
  },
  test: { environment: "node", include: ["tests/**/*.test.ts"], testTimeout: 30_000 },
});
