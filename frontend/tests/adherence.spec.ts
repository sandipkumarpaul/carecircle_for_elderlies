import { expect, test } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { readFileSync, readdirSync } from 'node:fs';
import path from 'node:path';

// CC-10 browser workflow with a synthetic account: dashboard numbers, no-dose message, digest creation, send and persistence.
test('adherence dashboard, daily bars, medicine table and weekly digest', async ({ page }, testInfo) => {
  const email = `adherence-${Date.now()}@example.com`;
  const backend = path.resolve('../backend');
  const python = process.env.E2E_PYTHON || path.join(backend, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python');
  const helper = (...args: string[]) => execFileSync(python, ['-m', 'tests.browser_adherence', ...args], { cwd: backend, env: process.env }).toString();

  await page.goto('/');
  await page.getByRole('tab', { name: 'Create account' }).click();
  await page.getByRole('textbox', { name: 'Your name', exact: true }).fill('Adherence Demo');
  await page.getByRole('textbox', { name: 'Email address', exact: true }).fill(email);
  await page.getByLabel(/^Password/).fill('Browser-demo-password-123');
  await page.getByRole('button', { name: 'Create account', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Your care circles' })).toBeVisible();
  execFileSync(python, ['-m', 'tests.browser_admin', email], { cwd: backend, env: process.env });
  await page.reload();
  await page.getByRole('button', { name: 'Create patient profile' }).click();
  await page.getByRole('textbox', { name: 'Patient name', exact: true }).fill('Adherence Demo');
  await page.getByLabel('Consent / authority statement').fill('I consent to this synthetic browser-test profile.');
  await page.getByRole('checkbox', { name: 'I confirm this consent statement' }).check();
  await page.getByRole('button', { name: 'Create profile', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Adherence Demo’s care circle', exact: true })).toBeVisible();

  const view = page.getByRole('region', { name: 'Adherence analytics', exact: true });
  await expect(view.getByRole('heading', { name: 'Adherence analytics and weekly digest' })).toBeVisible();
  // Nothing has been scheduled yet: the percentage is a message, never 0%.
  await expect(view.getByTestId('adherence-percent')).toHaveText('No doses due');
  await expect(view.getByTestId('eligible-count')).toHaveText('0');
  await expect(view.getByText('No weekly digests yet.')).toBeVisible();

  // Give the patient a medicine so real doses exist (same steps as the medicine workflow).
  await page.getByLabel('CSV content').fill(readFileSync(path.join(backend, 'data/medicines-demo.csv'), 'utf8'));
  await page.getByRole('button', { name: 'Validate and import CSV' }).click();
  await expect(page.getByRole('status').filter({ hasText: 'Imported' })).toBeVisible();
  await page.getByRole('button', { name: 'Choose Demo Alpha', exact: true }).click();
  await page.getByLabel('Start date', { exact: true }).fill(new Date().toISOString().slice(0, 10));
  await page.getByRole('button', { name: 'Add to proposed list' }).click();
  await page.getByRole('button', { name: 'Check proposed medicines' }).click();
  await page.getByRole('button', { name: 'Confirm medicine record' }).click();
  await expect(page.getByText('Medicine record saved and dose schedule generated.', { exact: true })).toBeVisible();

  // Turn some of those doses into history: 2 taken (1 late), 1 skipped, 1 missed, 1 unconfirmed, 1 cancelled.
  helper('seed', email);
  await page.reload();
  await expect(view.getByTestId('adherence-percent')).toHaveText('40.0%');
  await expect(view.getByTestId('on-time-percent')).toHaveText('20.0%');
  await expect(view.getByTestId('eligible-count')).toHaveText('5');
  await expect(view.getByTestId('not-taken-count')).toHaveText('1 · 2');
  await expect(view.getByTestId('day-bar')).toHaveCount(7);
  await expect(view.getByRole('table', { name: 'Adherence by medicine' }).getByText('Demo Alpha')).toBeVisible();
  await view.getByLabel('Period').click();
  await page.getByRole('option', { name: 'Last 30 days' }).click();
  await expect(view.getByTestId('day-bar')).toHaveCount(30);
  await expect(view.getByTestId('adherence-percent')).toHaveText(/%$/);

  // Mobile layout without horizontal scrolling.
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await view.getByRole('heading', { name: 'By day' }).scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('adherence-mobile.png') });
  await page.setViewportSize({ width: 1280, height: 900 });

  // Weekly digest: created once, emailed once, status survives a reload.
  const digests = view.getByRole('region', { name: 'Weekly digests' });
  await digests.getByRole('button', { name: 'Create digest for last week' }).click();
  await expect(digests.getByText(/Digest for the last completed week is ready/)).toBeVisible();
  await expect(digests.getByTestId('digest')).toHaveCount(1);
  await expect(digests.getByText('You: Waiting to be emailed')).toBeVisible();
  await digests.getByRole('button', { name: 'Create digest for last week' }).click();   // second press must not add another
  await expect(digests.getByTestId('digest')).toHaveCount(1);
  const outbox = testInfo.outputPath('outbox');
  expect(helper('send', email, outbox)).toContain('sent=1');
  expect(readdirSync(outbox).filter(f => f.endsWith('.eml')).length).toBe(1);
  expect(helper('send', email, outbox)).toContain('sent=0');                            // never a second email
  await page.reload();
  await expect(view.getByTestId('digest').first().getByText('You: Emailed')).toBeVisible();
  await expect(view.getByTestId('digest').first().getByText(/Adherence \d+\.\d%/)).toBeVisible();
});
