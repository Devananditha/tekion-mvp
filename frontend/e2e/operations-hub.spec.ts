import { expect, test } from '@playwright/test';

const API = process.env.PRAVEX_API_BASE || 'http://127.0.0.1:8000';
const headers = { 'X-Tenant-ID': 'tenant-demo', 'X-Rooftop-ID': 'roof-demo', 'X-Actor-ID': 'demo-manager', 'X-Role': 'service_manager' };

test.beforeEach(async ({ request }) => {
  const response = await request.post(`${API}/api/v2/rooftop`, { headers, data: { seed: 7, days: 3, rho: 0.8, profile: 'typical' } });
  expect(response.ok(), await response.text()).toBeTruthy();
});

test('Operations Hub runs the v2 plan, verifies, commits, then recovers a disruption end-to-end', async ({ page }) => {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  page.on('console', (msg) => { if (msg.type() === 'error') consoleErrors.push(msg.text()); });
  page.on('pageerror', (err) => pageErrors.push(err.message));

  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Operations Hub' })).toBeVisible();
  await expect(page.getByText('Active repair orders')).toBeVisible();
  await expect(page.getByText('204', { exact: true }).first()).toBeVisible();
  await expect(page.getByText('WORKSHOP SCHEDULE')).toBeVisible();

  await page.getByRole('button', { name: /Optimize workshop plan/i }).click();
  await expect(page.getByText('Recovery proposal')).toBeVisible();
  await expect(page.getByText('Verified', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: /Review & approve plan/i })).toBeEnabled();
  await page.getByRole('button', { name: /Review & approve plan/i }).click();
  await page.getByRole('button', { name: /Approve & commit/i }).click();
  await expect(page.getByText(/Kernel COMMITTED/i)).toBeVisible();

  await page.getByRole('button', { name: /Inject disruption/i }).click();
  await expect(page.getByText(/Supplier parts delay ingested/i)).toBeVisible();
  await page.getByRole('button', { name: /Generate recovery plan/i }).click();
  await expect(page.getByText('Recovered plan preview')).toBeVisible();
  await expect(page.getByRole('button', { name: /Review & approve plan/i })).toBeEnabled();
  await page.getByRole('button', { name: /Review & approve plan/i }).click();
  await page.getByLabel('Approval reason').fill('Recovery preview reviewed and verifier passed.');
  await page.getByRole('button', { name: /Approve & commit/i }).click();
  await expect(page.getByText(/Kernel COMMITTED/i)).toBeVisible();
  await expect(page.getByText('Recent events')).toBeVisible();

  expect(consoleErrors).toEqual([]);
  expect(pageErrors).toEqual([]);
});
