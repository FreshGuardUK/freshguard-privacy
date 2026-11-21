import { expect, test, type Page } from "@playwright/test";

// These tests use a clearly identified TEST manufacturer whose only source is a local
// fixture server serving a saved copy of the real Honda UK range page.
const FIXTURE_URL = "http://localhost:8799/honda_range.html";
const TEST_MFR = "E2E Test Fixtures (sample data)";

async function waitForScanToFinish(page: Page) {
  await expect(page.getByRole("button", { name: /^Scan now$/ })).toBeEnabled({ timeout: 45_000 });
}

test.describe.serial("monitoring workflow", () => {
  test("dashboard loads with real seeded configuration and no AI", async ({ page }) => {
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "Overview" })).toBeVisible();
    await expect(page.getByText("Manufacturers monitored")).toBeVisible();
    await expect(page.getByText("AI disabled · monitoring is AI-free")).toBeVisible();
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: "Source Library" }).click();
    await expect(page.getByText("Honda UK — motorcycle range")).toBeVisible();
    await expect(page.getByText("Triumph UK — Trident 660")).toBeVisible();
  });

  test("add a test source, scan twice, detect the change, review it and export", async ({ page, request }) => {
    await (await request.get("http://127.0.0.1:8799/__variant/base")).text();

    // Add a test manufacturer limited to the fixture host.
    await page.goto("/manufacturers");
    await page.getByRole("button", { name: "Add manufacturer" }).click();
    await page.getByLabel("Name", { exact: true }).fill(TEST_MFR);
    await page.getByLabel(/Allowed domains/).fill("localhost");
    await page.getByRole("button", { name: "Add", exact: true }).click();
    await page.getByRole("row", { name: new RegExp(TEST_MFR.replace(/[()]/g, "\\$&")) }).click();
    await expect(page.getByRole("heading", { name: TEST_MFR })).toBeVisible();

    // Add the fixture source through the UI.
    await page.getByRole("button", { name: "Add source" }).click();
    await page.getByLabel("Name", { exact: true }).fill("Fixture — Honda range copy");
    await page.getByLabel("URL", { exact: true }).fill(FIXTURE_URL);
    await page.getByRole("combobox", { name: /^Source type/ }).selectOption("model_range");
    await page.getByRole("combobox", { name: /^Adapter/ }).selectOption("honda_uk_range");
    await page.getByRole("button", { name: "Add source", exact: true }).last().click();
    await expect(page.getByText(/added \(unverified\)/)).toBeVisible();
    await page.getByRole("row", { name: /Fixture — Honda range copy/ }).click();

    // First scan: baseline (no findings).
    await page.getByRole("button", { name: /^Scan now$/ }).click();
    await waitForScanToFinish(page);
    await page.reload();
    await page.getByRole("tab", { name: "Scan history" }).click();
    await expect(page.getByText("Baseline stored")).toBeVisible();
    await page.getByRole("tab", { name: /^Items/ }).click();
    await expect(page.getByText("60 item(s)")).toBeVisible();

    // Second scan after the page changes: a pricing finding.
    await (await request.get("http://127.0.0.1:8799/__variant/modified")).text();
    await page.getByRole("button", { name: /^Scan now$/ }).click();
    await waitForScanToFinish(page);
    await page.reload();
    await page.getByRole("tab", { name: "Scan history" }).click();
    await expect(page.getByText("Changed", { exact: true })).toBeVisible();

    // Version comparison shows the before/after price.
    await page.getByRole("tab", { name: /^Versions/ }).click();
    await expect(page.getByText("Version 2 compared with version 1")).toBeVisible();
    await expect(page.getByRole("cell", { name: "£8,999" }).first()).toBeVisible();

    // Review the finding with its evidence.
    await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: /New Model Intelligence/ }).click();
    const row = page.getByRole("row", { name: /CBR650R: UK price changed/ });
    await expect(row).toBeVisible();
    await row.click();
    const drawer = page.getByRole("dialog");
    await expect(drawer.getByText("Evidence")).toBeVisible();
    await expect(drawer.getByText("price_change")).toBeVisible();
    await expect(drawer.getByText("£8,999").first()).toBeVisible();
    await drawer.getByLabel("Review note").fill("Dealer pages updated");
    await drawer.getByRole("button", { name: "Reviewed", exact: true }).click();
    await expect(drawer.getByText("Reviewed").first()).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByText("No findings match these filters")).toBeVisible();

    // Export the findings report.
    const report = await request.get("/api/reports/findings?format=html&status=reviewed");
    expect(report.ok()).toBeTruthy();
    expect(await report.text()).toContain("CBR650R: UK price changed");
  });

  test("add a dealership, create a backup and switch theme", async ({ page }) => {
    await page.goto("/dealerships");
    await expect(page.getByText(/Website audits are the next phase/)).toBeVisible();
    await page.getByRole("button", { name: "Add dealership" }).click();
    await page.getByLabel("Dealership name").fill("Example Motorcycles Ltd");
    await page.getByLabel("Website URL").fill("https://www.example-motorcycles.co.uk/");
    await page.getByLabel("Honda", { exact: true }).check();
    await page.getByLabel("Triumph", { exact: true }).check();
    await page.getByLabel(/In-scope paths/).fill("/new-bikes, /news");
    await page.getByRole("button", { name: "Save dealership" }).click();
    await expect(page.getByText("Example Motorcycles Ltd", { exact: true })).toBeVisible();
    await expect(page.getByRole("cell", { name: "Honda, Triumph" })).toBeVisible();

    await page.goto("/settings");
    await page.getByRole("button", { name: "Back up now" }).click();
    await expect(page.getByText(/wmi-backup-\d{8}-\d{6}\.db/).first()).toBeVisible();

    const before = await page.evaluate(() => document.documentElement.dataset.theme ?? "system");
    await page.getByRole("button", { name: /Switch to (light|dark) theme/ }).click();
    const after = await page.evaluate(() => document.documentElement.dataset.theme);
    expect(after).toBeTruthy();
    expect(after).not.toBe(before);
  });
});
