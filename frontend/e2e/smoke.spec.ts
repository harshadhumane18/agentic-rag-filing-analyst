import { expect, test } from "@playwright/test";

const EMAIL = process.env.E2E_EMAIL ?? "ada@northwind.test";
const PASSWORD = process.env.E2E_PASSWORD ?? process.env.SEED_DEMO_PASSWORD ?? "";

test("ask a question, watch the agent work, open a cited source", async ({ page }) => {
  test.skip(!PASSWORD, "set E2E_PASSWORD (the seeded demo password)");

  await page.goto("/chat");
  await expect(page).toHaveURL(/\/login/); // not signed in yet
  await page.getByLabel("Email").fill(EMAIL);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("banner").getByText("northwind", { exact: true }).filter({ visible: true })).toBeVisible();

  await page.getByLabel(/ask about a company/i).fill("What was Apple's total revenue in fiscal 2024?");
  await page.getByRole("button", { name: "Ask" }).click();

  const steps = page.getByRole("region", { name: "Agent steps" });
  await expect(steps.getByText("Plan")).toBeVisible();
  await expect(steps.getByText(/get_financial_fact|search_documents/).first()).toBeVisible();
  await expect(steps.getByText(/Finished \(/)).toBeVisible();

  const cite = page.getByRole("button", { name: /open source 1/i }).first();
  await expect(cite).toBeVisible();
  await expect(page.getByText(/391/).first()).toBeVisible();
  await cite.click();
  const source = page.getByRole("region", { name: "Source" });
  await expect(source).toBeVisible();
  await expect(source.getByText(/AAPL|SEC filing/).first()).toBeVisible();

  await page.getByRole("link", { name: "Notes" }).click();
  await expect(page.getByRole("heading", { name: "Team notes" })).toBeVisible();
  await expect(page.getByText(/Searchable|Processing|No notes yet/).first()).toBeVisible();

  await page.getByRole("button", { name: /switch team \/ sign out/i }).click();
  await expect(page).toHaveURL(/\/login/);
});
