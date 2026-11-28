import { expect, test } from '@playwright/test';

test.afterEach(async ({ request }) => {
  await request.post('http://127.0.0.1:8000/api/v1/demo/reset?scenario_id=S-MATH-01');
});

test('Gate B BLR-HERO-01 INR journey: 10-bay Gantt, Blast Radius, Baselines, C1-C7 Commit, Arena v2 & Hash Chain', async ({
  page,
}) => {
  test.setTimeout(90000);
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  page.on('console', (msg) => {
    if (msg.type() === 'error') consoleErrors.push(msg.text());
  });
  page.on('pageerror', (err) => pageErrors.push(err.message));

  await page.goto('/');
  await expect(page.getByText('SYNTHETIC DATA — DEMONSTRATION ONLY')).toBeVisible();

  // Switch scenario cleanly to BLR-HERO-01 (Whitefield Bengaluru, INR)
  await page.getByLabel('Active scenario selector').selectOption('BLR-HERO-01');
  await expect(page.getByText('INR ₹').first()).toBeVisible();
  await expect(page.getByText('Active ROs')).toBeVisible();
  await expect(page.getByText('Across 10 active service bays')).toBeVisible();
  await expect(page.getByText('₹1,850').first()).toBeVisible({ timeout: 15000 });
  await expect(page.getByText('Simulation Active')).toBeVisible();

  // Overview Gantt: test zoom & open RO detail drawer for RO-BLR-014
  const gantt = page.getByTestId('workshop-gantt');
  await expect(gantt).toBeVisible();
  await gantt.getByRole('button', { name: '4H' }).click();
  await gantt.getByRole('button', { name: '8H' }).click();
  await gantt.locator('.gantt-bar', { hasText: 'OP-BLR-014-2' }).click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await expect(page.getByText(/OPERATION CHAIN/i)).toBeVisible();
  await page.getByLabel('Close detail drawer').click();

  // Disruptions + interactive Blast-Radius graph
  await page.getByRole('button', { name: /Disruptions/i }).click();
  const blast = page.getByTestId('blast-radius-graph');
  await expect(blast).toBeVisible();
  await expect(blast.getByText(/Disruption \(/i)).toBeVisible();
  await expect(blast.getByText(/Repair Orders \(/i)).toBeVisible();
  await expect(blast.getByText(/Promises \(/i)).toBeVisible();

  // Run recovery on BLR-HERO-01 (CP_SAT OPTIMAL, INR only, zero $)
  await page.getByRole('button', { name: /^Overview$/i }).click();
  await page.getByRole('button', { name: /Run recovery plan/i }).click();
  await expect(page.getByRole('heading', { name: /RO-BLR-014 can complete at 3:15 PM/i })).toBeVisible();
  await expect(page.getByText(/CP_SAT · OPTIMAL/i)).toBeVisible();
  await expect(page.getByText('Side-by-side planner comparison')).toBeVisible();
  await expect(page.getByText('PRAVEX_INTEGRATED')).toBeVisible();
  await expect(page.locator('body')).not.toContainText('$');

  // Verification: C1-C7 pass, entity read-set, local demo header disclosure
  await page.getByRole('button', { name: /^Verification$/i }).click();
  await expect(page.getByText('C1 · Skill and certification')).toBeVisible();
  await expect(page.getByText('Local demo header adapter — not production auth')).toBeVisible();
  await expect(page.getByText('Version read vs. version now')).toBeVisible();

  // Approve & commit atomically -> bumped state v43 + 3 simulated outbox intents
  await page.getByRole('button', { name: /Approve & commit/i }).click();
  await page.getByLabel('Approval reason').fill('Gate B BLR-HERO-01 recovery approved.');
  await page.getByRole('button', { name: /Confirm guarded commit/i }).click();
  await expect(page.getByText(/Proposal committed locally/i)).toBeVisible();

  // Dedicated Agent Arena v2 Replay the Race
  await page.getByRole('button', { name: /^Agent Arena$/i }).click();
  await page.getByRole('button', { name: /Run live conflict race/i }).first().click();
  await expect(page.getByText('Agent Arena v2 — Replay the race')).toBeVisible();
  await expect(page.getByText(/CONTENTION: B-08/i)).toBeVisible({ timeout: 15000 });
  await expect(page.getByText(/OCC_VERSION_MISMATCH \(STALE_READ_SET\)/i)).toBeVisible();
  await expect(page.getByText(/0 created/i)).toBeVisible();
  await expect(page.getByText(/never_silently_amended: true/i)).toBeVisible();

  // History & Audit: verify hash chain VALID
  await page.getByRole('button', { name: /History & audit/i }).click();
  await page.getByRole('button', { name: /Verify hash chain/i }).click();
  await expect(page.getByText(/VALID \(/i)).toBeVisible();
  await expect(page.getByText(/local_demo_sqlite/i).first()).toBeVisible();

  // Reset cleanly back to default S-MATH-01 before exiting
  await page.getByLabel('Active scenario selector').selectOption('S-MATH-01');
  await expect(page.getByText('Demo rooftop · v42')).toBeVisible();

  expect(consoleErrors).toEqual([]);
  expect(pageErrors).toEqual([]);
});
