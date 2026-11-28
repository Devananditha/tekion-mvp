import { expect, test } from '@playwright/test';

const API = process.env.PRAVEX_API_BASE || 'http://127.0.0.1:8000';
const headers = { 'X-Tenant-ID': 'tenant-demo', 'X-Rooftop-ID': 'roof-demo', 'X-Actor-ID': 'demo-manager', 'X-Role': 'service_manager' };

test.beforeEach(async ({ request }) => {
  const response = await request.post(`${API}/api/v2/rooftop`, { headers, data: { seed: 7, days: 3, rho: 0.8, profile: 'typical' } });
  expect(response.ok(), await response.text()).toBeTruthy();
});

test('v2 operational screens share the rooftop, recovery commit and persisted audit', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: /^Workshop$/i }).click();
  await expect(page.getByRole('heading', { name: 'Rooftop schedule' })).toBeVisible();
  await expect(page.getByText('RO-').first()).toBeVisible();

  await page.getByRole('button', { name: /Disruptions/i }).click();
  await page.getByRole('button', { name: /Inject disruption/i }).click();
  await expect(page.getByText(/committed plan unchanged until approved recovery/i)).toBeVisible();

  await page.getByRole('button', { name: /^Recovery$/i }).click();
  await page.getByRole('button', { name: /Generate recovery/i }).click();
  await expect(page.getByText(/Independent verifier passed/i)).toBeVisible();
  await page.getByLabel('Approval reason').fill('Reviewed the synthetic recovery preview.');
  await page.getByRole('button', { name: /Approve & commit/i }).click();
  await expect(page.getByText(/Kernel COMMITTED/i)).toBeVisible();

  await page.getByRole('button', { name: /History & audit/i }).click();
  await expect(page.getByText(/Audit chain valid/i)).toBeVisible();
  await expect(page.getByText(/COMMITTED/i).first()).toBeVisible();
});

test('v2 Agent Arena rejects stale proposal with zero side effects', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: /Verification/i }).click();
  await page.getByRole('button', { name: /Run live conflict/i }).click();
  await expect(page.getByText(/STALE_READ_SET/i)).toBeVisible();
  await expect(page.getByText(/State hash unchanged: Yes/i)).toBeVisible();
  await expect(page.getByText(/Rejection audit events: 1/i)).toBeVisible();
});
