import { expect, test, Page } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import path from 'node:path';

// Sprint 4 integration (Tanjila): one missed dose followed through medicines, alerts, late confirmation, analytics and revocation.
async function register(page: Page, name: string, email: string) {
  await page.getByRole('tab', { name: 'Create account' }).click();
  await page.getByRole('textbox', { name: 'Your name', exact: true }).fill(name);
  await page.getByRole('textbox', { name: 'Email address', exact: true }).fill(email);
  await page.getByLabel(/^Password/).fill('Browser-demo-password-123');
  await page.getByRole('button', { name: 'Create account', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Your care circles' })).toBeVisible();
}

test('a missed dose reaches the caregiver, is answered late and shows in analytics', async ({ browser }, testInfo) => {
  const backend = path.resolve('../backend');
  const python = process.env.E2E_PYTHON || path.join(backend, process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python');
  const run = (...args: string[]) => execFileSync(python, ['-m', ...args], { cwd: backend, env: process.env }).toString();
  const contexts = [await browser.newContext(), await browser.newContext()];
  const patient = await contexts[0].newPage(); const caregiver = await contexts[1].newPage();
  const stamp = Date.now(); const email = `flow-patient-${stamp}@example.com`; const helperEmail = `flow-helper-${stamp}@example.com`;
  try {
    // Patient profile, then a caregiver who may see adherence and handle alerts.
    await patient.goto('/');
    await register(patient, 'Flow Patient', email);
    run('tests.browser_admin', email);
    await patient.reload();
    await patient.getByRole('button', { name: 'Create patient profile' }).click();
    await patient.getByRole('textbox', { name: 'Patient name', exact: true }).fill('Flow Patient');
    await patient.getByLabel('Consent / authority statement').fill('I consent to this synthetic browser-test profile.');
    await patient.getByRole('checkbox', { name: 'I confirm this consent statement' }).check();
    await patient.getByRole('button', { name: 'Create profile', exact: true }).click();
    await patient.getByRole('button', { name: 'Invite caregiver' }).click();
    await patient.getByLabel('Caregiver email').fill(helperEmail);
    await patient.getByRole('checkbox', { name: 'Respond to alerts', exact: true }).check();
    await patient.getByRole('checkbox', { name: 'View dose history', exact: true }).check();
    await patient.getByRole('checkbox', { name: 'I authorize sharing' }).check();
    await patient.getByRole('button', { name: 'Create invitation', exact: true }).click();
    const link = await patient.getByLabel('New invitation link').inputValue();
    await caregiver.goto(link);
    await register(caregiver, 'Flow Helper', helperEmail);
    await caregiver.getByRole('button', { name: 'Review invitation' }).click();
    await caregiver.getByRole('checkbox', { name: 'I accept this caregiver role' }).check();
    await caregiver.getByRole('button', { name: 'Accept invitation', exact: true }).click();
    await expect(caregiver.getByText('0 matching alerts')).toBeVisible();

    // CC-03, CC-04 and CC-06: a confirmed medicine creates its doses.
    await patient.reload();
    await patient.getByLabel('CSV content').fill(readFileSync(path.join(backend, 'data/medicines-demo.csv'), 'utf8'));
    await patient.getByRole('button', { name: 'Validate and import CSV' }).click();
    await expect(patient.getByRole('status').filter({ hasText: 'Imported' })).toBeVisible();
    await patient.getByRole('button', { name: 'Choose Demo Alpha', exact: true }).click();
    await patient.getByLabel('Start date', { exact: true }).fill(new Date().toISOString().slice(0, 10));
    await patient.getByRole('button', { name: 'Add to proposed list' }).click();
    await patient.getByRole('button', { name: 'Check proposed medicines' }).click();
    await patient.getByRole('button', { name: 'Confirm medicine record' }).click();
    await expect(patient.getByText('Medicine record saved and dose schedule generated.', { exact: true })).toBeVisible();

    // CC-08 and CC-18: nobody answers, so the caregiver is alerted.
    expect(run('tests.browser_integration', 'miss', email)).toContain('dose=missed');
    await caregiver.getByRole('button', { name: 'Refresh alerts' }).click();
    const alert = caregiver.getByTestId('alert-entry').filter({ hasText: 'Missed medicine dose' });
    await expect(alert).toHaveCount(1);
    await expect(alert).toContainText('open');

    // CC-07 and CC-10: the patient records the truth late. It counts as taken, not as on time.
    await patient.reload();
    const analytics = patient.getByRole('region', { name: 'Adherence analytics', exact: true });
    await expect(analytics.getByTestId('adherence-percent')).toHaveText('0.0%');
    await patient.getByTestId('due-dose').getByRole('button', { name: 'Taken', exact: true }).click();
    await expect(patient.getByText('Demo Alpha marked as taken.')).toBeVisible();
    await expect(patient.getByTestId('due-dose')).toHaveCount(0);
    await patient.reload();
    await expect(analytics.getByTestId('adherence-percent')).toHaveText('100.0%');
    await expect(analytics.getByTestId('on-time-percent')).toHaveText('0.0%');
    await caregiver.getByRole('button', { name: 'Refresh alerts' }).click();
    await expect(alert).toContainText('resolved');
    await caregiver.screenshot({ path: testInfo.outputPath('caregiver.png'), fullPage: true });

    // CC-01: revoking the caregiver ends all of it at once.
    await patient.getByRole('button', { name: 'Revoke access', exact: true }).click();
    await patient.getByRole('button', { name: 'Confirm revocation' }).click();
    await expect(patient.getByText('Revoked', { exact: true })).toBeVisible();
    await caregiver.reload();
    await expect(caregiver.getByText('You have no patient profiles on this page.', { exact: false })).toBeVisible();
    await expect(caregiver.getByTestId('alert-entry')).toHaveCount(0);
  } finally { for (const context of contexts) await context.close(); }
});
