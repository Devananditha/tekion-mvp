import { expect, test } from '@playwright/test';

test.beforeEach(async ({ request }) => {
  await request.post('http://127.0.0.1:8000/api/v1/demo/reset?scenario_id=S-MATH-01');
});

test('4-minute demo flow reconciles KPIs, commits 3 outbox intents, and replays arithmetic without console errors', async ({ page }) => {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  page.on('console', (msg) => {
    if (msg.type() === 'error') consoleErrors.push(msg.text());
  });
  page.on('pageerror', (err) => pageErrors.push(err.message));

  await page.goto('/');
  await expect(page.getByText('SYNTHETIC DATA — DEMONSTRATION ONLY')).toBeInViewport();

  // Verify technician name and skills stack vertically with spacing on Overview
  const techNameBox = await page.locator('.assignee b').first().boundingBox();
  const techSkillBox = await page.locator('.assignee small.table-sub').first().boundingBox();
  expect(techNameBox).not.toBeNull();
  expect(techSkillBox).not.toBeNull();
  expect(techSkillBox!.y).toBeGreaterThanOrEqual(techNameBox!.y + techNameBox!.height - 0.5);

  // Verify View assurance controls scrolls back so SYNTHETIC DATA stays in viewport on Verification & Promise tracker
  await page.getByRole('button', { name: /View assurance controls/i }).click();
  await expect(page.getByText('SYNTHETIC DATA — DEMONSTRATION ONLY')).toBeInViewport();
  await page.getByRole('button', { name: /Promise tracker/i }).click();
  await expect(page.getByText('SYNTHETIC DATA — DEMONSTRATION ONLY')).toBeInViewport();
  await page.getByRole('button', { name: /^Overview$/i }).click();

  // 1. Control tower view: 6 ROs, 4 bays, KPIs reconciled to backend ledger
  await expect(page.getByText('Active ROs')).toBeVisible();
  await expect(page.getByText('Across 4 active service bays')).toBeVisible();
  await expect(page.getByText('+$300.50')).toBeVisible();
  await expect(page.getByText(/165 min avoided/i)).toBeVisible();
  await expect(page.getByText(/\$37\.00 freight incl\./i)).toBeVisible();

  // Workshop view shows 6 ROs, 4 bays, and technician skills
  await page.getByRole('button', { name: /^Workshop$/i }).click();
  await expect(page.getByText('RO-104').first()).toBeVisible();
  await expect(page.getByText(/Skills: electrical, diagnostics/i)).toBeVisible();

  // 2. Critical parts-delay disruption & blast radius
  await page.getByRole('button', { name: /Disruptions/i }).click();
  await expect(page.getByText('EVT-SOLENOID-DELAY')).toBeVisible();
  await expect(page.getByText(/RO-106 · Tech T-04/i)).toBeVisible();

  // 3. Recovery: supplier comparison, rejected reasons, C1-C7 verifier stamp, and guarded commit
  await page.getByRole('button', { name: /^Overview$/i }).click();
  await page.getByRole('button', { name: /Run recovery plan/i }).click();
  await expect(page.getByRole('heading', { name: /RO-104 can complete at 3:45 PM/i })).toBeVisible();
  await expect(page.locator('.offer-row.selected').getByText('Regional Hotshot')).toBeVisible();
  await expect(page.getByText(/FITMENT_MISMATCH_OR_UNKNOWN/)).toBeVisible();
  await expect(page.getByText(/EXCEEDS_OPERATING_HOURS_OR_HARD_CONSTRAINTS/)).toBeVisible();
  await expect(page.getByText(/CP_SAT · OPTIMAL/i)).toBeVisible();

  await page.getByRole('button', { name: /Verification/i }).click();
  await expect(page.getByText('C1 · Skill and certification')).toBeVisible();
  await expect(page.getByText('C7 · Bay exclusivity and physical state')).toBeVisible();

  await page.getByRole('button', { name: /^Recovery$/i }).click();
  await page.getByRole('button', { name: /Approve & commit/i }).click();
  await page.getByLabel('Approval reason').fill('Reviewed the recovered schedule and assurance checks.');
  await page.getByRole('button', { name: /Confirm guarded commit/i }).click();
  await expect(page.getByText(/Proposal committed locally/i)).toBeVisible();
  await expect(page.getByText('Commit result & simulated outbox')).toBeVisible();
  await expect(page.locator('.commit-panel').getByText('HOLD_PART')).toBeVisible();
  await expect(page.locator('.commit-panel').getByText('RESCHEDULE_OPERATION')).toBeVisible();
  await expect(page.locator('.commit-panel').getByText('UPDATE_PROMISE_DRAFT')).toBeVisible();

  // Recompute after commit must still preserve the immutable unmitigated S-MATH-01 baseline
  await page.getByRole('button', { name: /^Recompute$/i }).click();
  await expect(page.getByText(/165 min heavy-bay blocked time avoided/i)).toBeVisible();
  await expect(page.locator('.ledger-row.total').getByText('+$300.50')).toBeVisible();
  await expect(page.locator('body')).not.toContainText('+$-');

  // 4. Baseline vs. recovered replay view with visible arithmetic
  await page.getByRole('button', { name: /History & audit/i }).click();
  await expect(page.getByText('Baseline vs. recovered replay')).toBeVisible();
  await expect(page.getByText(/\$780\.00 gross − \$480\.00 lateness/i)).toBeVisible();
  await expect(page.getByText(/\$1,?020\.00 gross − \$382\.50 lateness − \$37\.00 freight/i)).toBeVisible();
  await expect(page.getByText(/PROPOSAL_COMMITTED/i).first()).toBeVisible();
  await expect(page.getByText(/Outbox intents \(3\)/i)).toBeVisible();

  // 5. Analytics screen: SYNTHETIC DATA banner + single USD currency (no INR mixed in)
  await page.getByRole('button', { name: /Analytics/i }).click();
  await expect(page.getByText('SYNTHETIC DATA — DEMONSTRATION ONLY')).toBeVisible();
  await expect(page.getByText('Single-currency decision ledger')).toBeVisible();
  await expect(page.locator('body')).not.toContainText('₹');

  expect(consoleErrors).toEqual([]);
  expect(pageErrors).toEqual([]);
});

test('Agent Arena stale-commit rejection produces OCC_VERSION_MISMATCH, zero outbox events, and new replanned proposal', async ({ page }) => {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  page.on('console', (msg) => {
    if (msg.type() === 'error') consoleErrors.push(msg.text());
  });
  page.on('pageerror', (err) => pageErrors.push(err.message));

  await page.goto('/');
  await page.getByRole('button', { name: /Verification/i }).click();
  await page.getByRole('button', { name: /Run Agent Arena/i }).click();
  const arenaPanel = page.locator('.arena-result');
  await expect(arenaPanel.getByText(/105 min overlap/i)).toBeVisible();
  await expect(arenaPanel.getByText('OCC_VERSION_MISMATCH (STALE_READ_SET)')).toBeVisible();
  await expect(arenaPanel.getByText(/0 outbox events/i)).toBeVisible();
  await expect(arenaPanel.getByText(/Brand-new proposal from v/i)).toBeVisible();
  await expect(arenaPanel.getByText(/Never silently amended/i)).toBeVisible();

  // Immutable baseline remains 6:30 PM (Tick 222) after Agent Arena commit; Reset demo restores v42
  await page.getByRole('button', { name: /History & audit/i }).click();
  await expect(page.getByText('6:30 PM (Tick 222)')).toBeVisible();
  await expect(page.getByText(/(?:150|165) min avoided/i)).toBeVisible();

  await page.getByRole('button', { name: /Reset demo/i }).click();
  await expect(page.getByText('Demo rooftop · v42')).toBeVisible();
  await expect(page.getByText(/Outbox intents \(0\)/i)).toBeVisible();

  expect(consoleErrors).toEqual([]);
  expect(pageErrors).toEqual([]);
});
