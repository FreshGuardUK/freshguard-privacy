import { defineConfig } from "@playwright/test";
import path from "node:path";
import { fileURLToPath } from "node:url";

// End-to-end tests run the real backend (fresh temporary database) and the built
// dashboard, plus a local fixture server that serves saved real manufacturer pages.
// Build the dashboard first:  npm run build  — then:  npm run e2e
const here = path.dirname(fileURLToPath(import.meta.url));
const backend = path.resolve(here, "../backend");
const python = process.platform === "win32" ? path.join(backend, ".venv", "Scripts", "python.exe") : path.join(backend, ".venv", "bin", "python");

export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  expect: { timeout: 20_000 },
  fullyParallel: false,
  workers: 1,
  reporter: [["list"]],
  use: { baseURL: "http://127.0.0.1:8766", trace: "off", screenshot: "only-on-failure" },
  webServer: [
    { command: `"${python}" -m tests.e2e_support fixtures 8799`, cwd: backend, url: "http://127.0.0.1:8799/honda_range.html", reuseExistingServer: false, timeout: 30_000 },
    { command: `"${python}" -m tests.e2e_support app 8766`, cwd: backend, url: "http://127.0.0.1:8766/api/health", reuseExistingServer: false, timeout: 60_000 },
  ],
});
