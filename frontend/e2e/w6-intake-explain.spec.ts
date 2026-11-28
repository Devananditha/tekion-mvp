import { expect, test } from '@playwright/test';

test.beforeEach(async ({ request }) => {
  await request.post('http://127.0.0.1:8000/api/v1/demo/reset?scenario_id=BLR-HERO-01');
});

test.afterEach(async ({ request }) => {
  await request.post('http://127.0.0.1:8000/api/v1/demo/reset?scenario_id=S-MATH-01');
});

test('W6 AI Intake extraction, abstention guard, OFF-switch resilience, and field-traceable decision explainer', async ({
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
  await expect(page.getByText('Demo rooftop · v42')).toBeVisible();

  // Navigate to Disruption centre -> AI Intake Assistant
  await page.getByRole('button', { name: /Disruptions/i }).click();
  const intakePanel = page.getByTestId('ai-intake-panel');
  await expect(intakePanel).toBeVisible();
  await expect(page.getByTestId('intake-eval-summary')).toContainText('100% accuracy');

  // 1. Poisoned / prompt-injection sample abstains cleanly and keeps Confirm disabled
  await page.getByLabel('Sample supplier message').selectOption('SYN-DEV-09');
  await page.getByRole('button', { name: /Extract candidate event/i }).click();
  await expect(page.getByTestId('intake-extraction-result')).toContainText('ABSTAINED · PROMPT_INJECTION_DETECTED');
  await expect(page.getByRole('button', { name: /Confirm as event/i })).toBeDisabled();

  // 2. Valid synthetic supplier message -> highlighted spans + Confirm as event bumps state to v43
  await page.getByLabel('Sample supplier message').selectOption('SYN-DEV-01');
  await page.getByRole('button', { name: /Extract candidate event/i }).click();
  await expect(page.getByTestId('intake-extraction-result')).toContainText('EXTRACTED');
  await expect(page.getByTestId('intake-highlighted-snippet')).toContainText('PART-BLR-AWD-SOL');
  expect(await page.getByTestId('intake-highlighted-snippet').locator('mark').count()).toBeGreaterThanOrEqual(4);
  await expect(page.getByRole('button', { name: /Confirm as event/i })).toBeEnabled();
  await page.getByRole('button', { name: /Confirm as event/i }).click();
  await expect(page.getByTestId('intake-confirmed-banner')).toContainText('State v43');
  await expect(page.getByText('Demo rooftop · v43')).toBeVisible();

  // 3. Toggle AI Intake: OFF -> panel disables cleanly, recovery & verifier still run 100% deterministically
  await page.getByRole('button', { name: 'Toggle AI Intake' }).click();
  await expect(page.getByRole('button', { name: 'Toggle AI Intake' })).toContainText('AI Intake: OFF');
  await expect(page.getByTestId('ai-intake-disabled-banner')).toBeVisible();

  await page.getByRole('button', { name: /^Overview$/i }).click();
  await page.getByRole('button', { name: /Run recovery plan/i }).click();
  await expect(page.getByRole('heading', { name: /RO-BLR-014 can complete at 3:15 PM/i })).toBeVisible();

  // 4. Explain this decision panel on RecoveryPage renders field-traceable citations with llm_used: false
  const explainPanel = page.getByTestId('explain-decision-panel');
  await expect(explainPanel).toBeVisible();
  await expect(explainPanel).toContainText('Explain this decision');
  await expect(explainPanel).toContainText('llm_used: false');
  await expect(explainPanel).toContainText('proposal.solver_status');
  await expect(explainPanel).toContainText('proposal.verification.verdict');
  await expect(explainPanel).toContainText('proposal.recovery.selected_supplier');
  await expect(explainPanel).toContainText('proposal.recovery.rejected_offers');
  await expect(explainPanel).toContainText('proposal.recovery.ledger.delta');

  expect(consoleErrors).toEqual([]);
  expect(pageErrors).toEqual([]);
});
