import { expect, test } from '@playwright/test';

// CC-13 (Tanjila): record symptoms, filter history, configure the window and persist after reload.
test('record symptoms, filter history and configure the association window', async ({ page }) => {
  const email = `symptom-${Date.now()}@example.com`;
  await page.goto('/', { waitUntil: 'networkidle' });
  await page.getByRole('tab', { name: 'Create account' }).click();
  await page.getByRole('textbox', { name: 'Your name', exact: true }).fill('Symptom Demo');
  await page.getByRole('textbox', { name: 'Email address', exact: true }).fill(email);
  await page.getByLabel(/^Password/).fill('Browser-demo-password-123');
  await page.getByRole('button', { name: 'Create account', exact: true }).click();
  await page.waitForTimeout(800);
  await page.getByRole('button', { name: 'Create patient profile' }).click();
  await page.getByRole('textbox', { name: 'Patient name', exact: true }).fill('Symptom Demo');
  await page.getByLabel('Consent / authority statement').fill('I consent to this synthetic test.');
  await page.getByRole('checkbox', { name: 'I confirm this consent statement' }).check();
  await page.getByRole('button', { name: 'Create profile', exact: true }).click();
  await page.waitForTimeout(2500);

  const diary = page.locator('#symptoms-panel');
  await diary.scrollIntoViewIfNeeded();
  await expect(diary.getByRole('heading', { name: 'Symptom diary' })).toBeVisible();
  await expect(diary.getByText('No symptoms recorded for this selection.')).toBeVisible();

  const form = diary.locator('form').filter({ hasText: 'Record a symptom' });
  await form.getByRole('textbox', { name: 'What did you notice?' }).fill('Mild headache');
  await form.getByRole('button', { name: 'Save symptom' }).click();
  await expect(diary.getByText('Symptom saved.')).toBeVisible();

  await form.getByRole('textbox', { name: 'What did you notice?' }).fill('Dizziness after breakfast');
  await form.getByRole('combobox', { name: 'Severity' }).click();
  await page.getByRole('option', { name: 'Severe' }).click();
  await expect(form.getByText(/does not assess symptoms/)).toBeVisible();
  await form.getByRole('button', { name: 'Save symptom' }).click();
  await expect(diary.getByText('Symptom history (2)')).toBeVisible();
  await expect(diary.getByTestId('symptom-entry').first()).toContainText('Dizziness after breakfast');

  await diary.getByRole('combobox', { name: 'Severity' }).last().click();
  await page.getByRole('option', { name: 'Severe' }).click();
  await expect(diary.getByText('Symptom history (1)')).toBeVisible();
  await expect(diary.getByText('Mild headache')).toHaveCount(0);

  await diary.getByLabel('Association window (days)').fill('7');
  await diary.getByRole('button', { name: 'Save window' }).click();
  await expect(diary.getByText('Association window set to 7 day(s).')).toBeVisible();

  await page.reload({ waitUntil: 'networkidle' });
  const reloaded = page.locator('#symptoms-panel');
  await reloaded.scrollIntoViewIfNeeded();
  await expect(reloaded.getByText('Symptom history (2)')).toBeVisible();
  await expect(reloaded.getByLabel('Association window (days)')).toHaveValue('7');
});
