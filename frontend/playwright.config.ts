import { defineConfig, devices } from "@playwright/test";

// Runs against the Compose stack (make up / make up-gpu + make ollama-gpu): the real API, DB and LLM.
export default defineConfig({
  testDir: "./e2e",
  timeout: 240_000, // a full agent run on a laptop GPU can take a minute or two
  expect: { timeout: 180_000 },
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://127.0.0.1:3000",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
