import { expect, test } from '@playwright/test';

test.beforeEach(async ({ request }) => {
  await request.post('http://127.0.0.1:8000/api/v1/demo/reset?scenario_id=BLR-HERO-01');
});

test.afterEach(async ({ request }) => {
  await request.post('http://127.0.0.1:8000/api/v1/demo/reset?scenario_id=S-MATH-01');
});

test('W7 Analytics: 90-seed benchmark, zero-backfill INR 0 impact rule, distributions, and currency isolation', async ({
  page,
}) => {
  test.setTimeout(60000);
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  page.on('console', (msg) => {
    if (msg.type() === 'error') consoleErrors.push(msg.text());
  });
  page.on('pageerror', (err) => pageErrors.push(err.message));

  await page.goto('/');
  await expect(page.getByText('SYNTHETIC DATA — DEMONSTRATION ONLY')).toBeVisible();
  await expect(page.getByText('INR ₹').first()).toBeVisible();

  await page.getByRole('button', { name: /Analytics/i }).click();

  // 1. Benchmark (90 Paired Seeds) sub-view
  const benchView = page.getByTestId('w7-benchmark-view');
  await expect(benchView).toBeVisible();
  await expect(benchView).toContainText('90 SCENARIOS');
  await expect(benchView).toContainText('PRAVEX_INTEGRATED');
  await expect(benchView).toContainText('30/30');
  await expect(benchView).toContainText('python scripts/run_benchmark.py');
  await benchView.getByRole('button', { name: /TECH_ABSENCE/i }).click();
  await expect(benchView).toContainText('28/30');
  await expect(page.locator('body')).not.toContainText('$');

  // 2. Impact & Reconciliation sub-view -> zero backfill sets capacity value to ₹0
  await page.getByRole('tab', { name: /Impact & Reconciliation/i }).click();
  const impactView = page.getByTestId('w7-impact-view');
  await expect(impactView).toBeVisible();
  await expect(impactView).toContainText('Broken promises prevented / day');
  await expect(impactView).toContainText('ONE_LEVER_PER_RECOVERED_HOUR');

  await page.getByLabel('Paid-work backfill percentage').fill('0');
  await expect(page.getByTestId('impact-capacity-value')).toContainText('₹0');

  // Stage 2 Reference preset reproduces ₹2,96,000 / ₹3,91,000 / ₹6,24,000
  await impactView.getByRole('button', { name: /Stage 2 Reference/i }).click();
  await expect(page.getByTestId('impact-net-value')).toContainText('₹6,24,000');

  // 3. Data Distributions & Provenance sub-view
  await page.getByRole('tab', { name: /Data Distributions/i }).click();
  const distView = page.getByTestId('w7-distributions-view');
  await expect(distView).toBeVisible();
  await expect(distView).toContainText('HOTSHOT_COURIER');
  await expect(distView).toContainText('3.5% US Stall Prior');

  // 4. W8 Claim Boundary & Provenance modal opens cleanly from Sidebar footer
  await page.getByLabel('Open Claim Boundary and Provenance').click();
  await expect(page.getByRole('dialog', { name: 'Claim Boundary and Provenance' })).toBeVisible();
  await expect(page.getByText('Not Integrated (Blockers)')).toBeVisible();
  await page.getByLabel('Close claim boundary modal').click();

  expect(consoleErrors).toEqual([]);
  expect(pageErrors).toEqual([]);
});
