import { defineConfig } from "@playwright/test";

// E2E runs its own demo server on :8765 against an isolated Redis (:6380, started by
// global-setup) and its own Kafka topic prefix, so it never shares keys, pub/sub channels
// or topics with a live `make demo` (README: "E2E isolation"). Postgres (cold store) is
// shared read-only.
const PORT = 8765;
export default defineConfig({
  testDir: "tests/e2e",
  timeout: 180_000,
  expect: { timeout: 15_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  globalSetup: "./tests/e2e/global-setup.ts",
  globalTeardown: "./tests/e2e/global-teardown.ts",
  use: { baseURL: `http://127.0.0.1:${PORT}`, viewport: { width: 1440, height: 900 }, trace: "retain-on-failure" },
  webServer: {
    command: `uv run python -m xtactician.demo --llm fake --embedder hash --port ${PORT}`,
    cwd: "..",
    url: `http://127.0.0.1:${PORT}/api/health`,
    timeout: 120_000,
    reuseExistingServer: false,
    env: {
      XT_REDIS_URL: "redis://127.0.0.1:6380/0",
      XT_STREAM__TOPIC_PREFIX: "xt.e2e.events",
      XT_STREAM__DLQ_PREFIX: "xt.e2e.dlq",
      XT_STREAM__FRESHNESS_LOG_DIR: "logs/e2e/freshness",
      XT_TRACE_DIR: "logs/e2e/traces",
      XT_DEV_CHAOS: "1",
      XT_LANGFUSE_PUBLIC_KEY: "",
      XT_LANGFUSE_SECRET_KEY: "",
    },
  },
});
