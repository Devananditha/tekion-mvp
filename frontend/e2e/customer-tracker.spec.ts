import { expect, test } from '@playwright/test';

test.beforeEach(async ({ request }) => {
  await request.post('http://127.0.0.1:8000/api/v1/demo/reset?scenario_id=BLR-HERO-01');
});

test.afterEach(async ({ request }) => {
  await request.post('http://127.0.0.1:8000/api/v1/demo/reset?scenario_id=S-MATH-01');
});

test('W5 mobile Customer Promise Tracker: read-only 3 screens, live proposal -> simulated commit sync, zero PII', async ({
  page,
}) => {
  test.setTimeout(60000);
  await page.setViewportSize({ width: 390, height: 844 });

  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  page.on('console', (msg) => {
    if (msg.type() === 'error') consoleErrors.push(msg.text());
  });
  page.on('pageerror', (err) => pageErrors.push(err.message));

  // 1. Open via ?persona=customer deep link on mobile viewport
  await page.goto('/?persona=customer');
  await expect(page.getByText('SYNTHETIC DATA — DEMONSTRATION ONLY')).toBeVisible();
  await expect(page.getByText('READ-ONLY LEDGER PROJECTION')).toBeVisible();
  await expect(page.getByText('INR ₹').first()).toBeVisible();

  // Zero mutation buttons anywhere in customer view
  await expect(page.getByRole('button', { name: /Approve & commit/i })).toHaveCount(0);
  await expect(page.getByRole('button', { name: /Confirm guarded commit/i })).toHaveCount(0);

  // Screen 1: My vehicle status -> defaults to veh-blr-014, Parts awaited is CURRENT
  await expect(page.getByLabel('Tokenised vehicle selector')).toHaveValue('veh-blr-014');
  await expect(page.getByRole('heading', { name: 'My vehicle status' })).toBeVisible();
  await expect(page.getByLabel('6-stage vehicle progress').getByText('Parts awaited')).toBeVisible();
  await expect(page.getByText('State v42', { exact: true })).toBeVisible();

  // Screen 2: Promise card -> Original promise 4:00 PM preserved
  await page.getByRole('tab', { name: 'Promise card' }).click();
  await expect(page.getByRole('heading', { name: 'Promise card' })).toBeVisible();
  await expect(page.getByTestId('customer-original-promise')).toContainText('4:00 PM');
  await expect(page.getByTestId('customer-current-forecast')).toContainText('6:00 PM');

  // 2. Switch to Manager Console -> generate recovery draft (do NOT commit yet)
  await page.getByRole('button', { name: 'Back to Manager Console' }).click();
  await expect(page.getByText('Active ROs')).toBeVisible();
  await page.getByRole('button', { name: /Run recovery plan/i }).click();
  await expect(page.getByRole('heading', { name: /RO-BLR-014 can complete at 3:15 PM/i })).toBeVisible();

  // Check Customer View while proposal awaits advisor approval
  await page.getByRole('button', { name: 'Switch to Customer View' }).click();
  await page.getByRole('tab', { name: 'Promise card' }).click();
  await expect(page.getByTestId('customer-original-promise')).toContainText('4:00 PM');
  await expect(page.getByTestId('customer-current-forecast')).toContainText('3:15 PM');
  await expect(page.getByTestId('customer-promise-status')).toContainText('Pending advisor approval');

  // 3. Switch back to Manager Console -> Approve & commit atomically -> State v43
  await page.getByRole('button', { name: 'Back to Manager Console' }).click();
  await page.getByRole('button', { name: /Approve & commit/i }).click();
  await page.getByLabel('Approval reason').fill('W5 verified promise protection for RO-BLR-014.');
  await page.getByRole('button', { name: /Confirm guarded commit/i }).click();
  await expect(page.getByText(/Proposal committed locally/i)).toBeVisible();

  // 4. Customer View live-syncs from committed SQLite ledger -> APPROVED_SIMULATED & Handover target
  await page.getByRole('button', { name: 'Switch to Customer View' }).click();
  await expect(page.getByText('State v43', { exact: true })).toBeVisible();
  await page.getByRole('tab', { name: 'Promise card' }).click();
  await expect(page.getByTestId('customer-original-promise')).toContainText('4:00 PM');
  await expect(page.getByTestId('customer-current-forecast')).toContainText('3:15 PM');
  await expect(page.getByTestId('customer-promise-status')).toContainText('Approved (simulated — no live message sent)');

  // Screen 3: Handover -> 20-min window & J.D. Power 2023 India CSI design-target disclosure
  await page.getByRole('tab', { name: 'Handover' }).click();
  await expect(page.getByRole('heading', { name: 'Handover' })).toBeVisible();
  await expect(page.getByTestId('customer-pickup-window')).toContainText('3:15 PM – 3:35 PM');
  await expect(page.getByTestId('customer-csi-disclosure')).toContainText('Design Target · Not a Measured Dealer Result');
  await expect(page.getByTestId('customer-csi-disclosure')).toContainText('J.D. Power 2023 India Customer Service Index');

  expect(consoleErrors).toEqual([]);
  expect(pageErrors).toEqual([]);
});
