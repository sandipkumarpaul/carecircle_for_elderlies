import { readFile } from 'node:fs/promises';
import { expect, test, Page } from '@playwright/test';

// CC-19 and CC-20 (Sandip): a family shares tasks, then the patient reviews activity, exports and erases the profile.
async function register(page: Page, name: string, email: string) {
  await page.getByRole('tab', { name: 'Create account' }).click();
  await page.getByRole('textbox', { name: 'Your name', exact: true }).fill(name);
  await page.getByRole('textbox', { name: 'Email address', exact: true }).fill(email);
  await page.getByLabel(/^Password/).fill('Browser-demo-password-123');
  await page.getByRole('button', { name: 'Create account', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Your care circles' })).toBeVisible();
}

test('share tasks with a caregiver, then export and erase the profile', async ({ browser }, testInfo) => {
  const contexts = [await browser.newContext(), await browser.newContext()];
  const patient = await contexts[0].newPage(); const caregiver = await contexts[1].newPage();
  const stamp = Date.now(); const email = `task-helper-${stamp}@example.com`;
  try {
    await patient.goto('/');
    await register(patient, 'Task Patient', `task-patient-${stamp}@example.com`);
    await patient.getByRole('button', { name: 'Create patient profile' }).click();
    await patient.getByRole('textbox', { name: 'Patient name', exact: true }).fill('Task Patient');
    await patient.getByLabel('Consent / authority statement').fill('I consent to this synthetic browser-test profile.');
    await patient.getByRole('checkbox', { name: 'I confirm this consent statement' }).check();
    await patient.getByRole('button', { name: 'Create profile', exact: true }).click();
    await patient.getByRole('button', { name: 'Invite caregiver' }).click();
    await patient.getByLabel('Caregiver email').fill(email);
    await patient.getByRole('checkbox', { name: 'Manage family tasks', exact: true }).check();
    await patient.getByRole('checkbox', { name: 'I authorize sharing' }).check();
    await patient.getByRole('button', { name: 'Create invitation', exact: true }).click();
    const link = await patient.getByLabel('New invitation link').inputValue();

    const tasks = patient.locator('#tasks-panel');
    await tasks.getByRole('textbox', { name: 'Task', exact: true }).fill('Collect blood test report');
    await tasks.getByLabel('Due (optional)').fill('2030-01-15T17:30');
    await tasks.getByRole('button', { name: 'Add task' }).click();
    await expect(tasks.getByText('Task added.')).toBeVisible();
    await expect(tasks.getByTestId('task-entry')).toContainText('5:30');

    await caregiver.goto(link);
    await register(caregiver, 'Task Helper', email);
    await caregiver.getByRole('button', { name: 'Review invitation' }).click();
    await caregiver.getByRole('checkbox', { name: 'I accept this caregiver role' }).check();
    await caregiver.getByRole('button', { name: 'Accept invitation', exact: true }).click();
    const helperTasks = caregiver.locator('#tasks-panel');
    await helperTasks.getByRole('button', { name: 'Claim', exact: true }).click();
    await expect(helperTasks.getByText('Task claimed. It is yours to do.')).toBeVisible();
    await expect(caregiver.locator('#privacy-panel')).toContainText('do not include');

    // The patient's page is stale: claiming now loses, and the board shows who has the task.
    await tasks.getByRole('button', { name: 'Claim', exact: true }).click();
    await expect(tasks.getByText('Someone has already claimed this task')).toBeVisible();
    await expect(tasks.getByTestId('task-entry')).toContainText('Claimed by Task Helper');
    await helperTasks.getByRole('button', { name: 'Mark done' }).click();
    await expect(helperTasks.getByText('Task marked done.')).toBeVisible();
    await caregiver.setViewportSize({ width: 390, height: 844 });
    expect(await caregiver.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);

    await patient.reload();
    const privacy = patient.locator('#privacy-panel');
    await privacy.getByRole('combobox', { name: 'Show activity' }).click();
    await patient.getByRole('option', { name: 'Changes only' }).click();
    await expect(privacy.getByTestId('audit-entry').filter({ hasText: 'Task completed' })).toContainText('Task Helper');
    await privacy.getByRole('button', { name: 'Create export' }).click();
    await expect(privacy.getByText('Export ready to download.')).toBeVisible();
    const downloading = patient.waitForEvent('download');
    await privacy.getByRole('button', { name: 'Download export' }).click();
    const data = JSON.parse(await readFile(await (await downloading).path(), 'utf8'));
    expect(data.sections.family_tasks[0]).toMatchObject({ title: 'Collect blood test report', status: 'done', assignee: 'Task Helper' });
    await tasks.screenshot({ path: testInfo.outputPath('tasks.png') });
    await privacy.screenshot({ path: testInfo.outputPath('privacy.png') });

    await privacy.getByRole('button', { name: 'Erase all data' }).click();
    const erase = patient.getByRole('button', { name: 'Erase permanently' });
    await patient.getByLabel('I understand that everything').check();
    await expect(erase).toBeDisabled();
    await patient.getByLabel('Type the patient name to confirm').fill('Task Patient');
    await erase.click();
    await expect(patient.getByText(/Task Patient’s profile was erased\. \d+ records were removed and checked\./)).toBeVisible();
    await expect(patient.getByText('You have no patient profiles on this page.', { exact: false })).toBeVisible();
    await expect(patient.getByTestId('erasure-receipt')).toHaveCount(1);
    await caregiver.reload();
    await expect(caregiver.getByText('You have no patient profiles on this page.', { exact: false })).toBeVisible();
  } finally { for (const context of contexts) await context.close(); }
});
