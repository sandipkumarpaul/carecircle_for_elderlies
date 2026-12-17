import { expect, test } from '@playwright/test';

// CC-16 (Sandip): set up emergency details, send one SOS with consented location,
// see it in the alert centre, acknowledge it and confirm the contact email is no longer needed.
test.use({ geolocation: { latitude: 23.780573, longitude: 90.279239 }, permissions: ['geolocation'] });

test('send an SOS with location, then acknowledge it', async ({ page }) => {
  const email = `sos-${Date.now()}@example.com`;
  await page.goto('/', { waitUntil: 'networkidle' });
  await page.getByRole('tab', { name: 'Create account' }).click();
  await page.getByRole('textbox', { name: 'Your name', exact: true }).fill('SOS Demo');
  await page.getByRole('textbox', { name: 'Email address', exact: true }).fill(email);
  await page.getByLabel(/^Password/).fill('Browser-demo-password-123');
  await page.getByRole('button', { name: 'Create account', exact: true }).click();
  await page.waitForTimeout(800);
  await page.getByRole('button', { name: 'Create patient profile' }).click();
  await page.getByRole('textbox', { name: 'Patient name', exact: true }).fill('SOS Demo');
  await page.getByLabel('Consent / authority statement').fill('I consent to this synthetic test.');
  await page.getByRole('checkbox', { name: 'I confirm this consent statement' }).check();
  await page.getByRole('button', { name: 'Create profile', exact: true }).click();
  await page.waitForTimeout(2500);

  const panel = page.locator('#sos-panel');
  await panel.scrollIntoViewIfNeeded();
  await expect(panel.getByRole('heading', { name: 'SOS and health card' })).toBeVisible();
  await expect(panel.getByText(/does not contact an ambulance/)).toBeVisible();
  await expect(panel.getByText('No SOS has been sent.')).toBeVisible();

  await panel.getByRole('textbox', { name: 'Contact name' }).fill('Rahim');
  await panel.getByRole('textbox', { name: 'Contact email' }).fill('rahim@example.com');
  await panel.getByRole('textbox', { name: 'Relationship' }).fill('Son');
  await panel.getByRole('checkbox', { name: 'This person agreed to receive SOS emails' }).check();
  await panel.getByRole('button', { name: 'Add contact' }).click();
  await expect(panel.getByText('Emergency contact added.')).toBeVisible();
  await expect(panel.getByTestId('emergency-contact')).toContainText('Rahim (Son) · rahim@example.com');

  await panel.getByRole('combobox', { name: 'Blood group' }).click();
  await page.getByRole('option', { name: 'O+', exact: true }).click();
  await panel.getByRole('textbox', { name: 'Conditions' }).fill('Type 2 diabetes');
  await panel.getByRole('button', { name: 'Save emergency details' }).click();
  await expect(panel.getByText('Emergency details saved.')).toBeVisible();
  await expect(panel.getByText('Blood group: O+')).toBeVisible();

  await panel.getByRole('checkbox', { name: 'Share my current location with this SOS' }).check();
  await panel.getByRole('button', { name: 'Send SOS' }).click();
  await expect(panel.getByText(/SOS sent\. Your care circle has been alerted\./)).toBeVisible();
  const entry = panel.getByTestId('sos-entry').first();
  await expect(entry).toContainText('open');
  await expect(entry.getByRole('link', { name: 'Shared location' })).toBeVisible();
  await expect(entry).toContainText('Emergency contact Rahim: waiting');

  await page.getByRole('button', { name: 'Refresh alerts', exact: true }).click();
  await expect(page.getByTestId('alert-entry').first()).toContainText('Emergency SOS');
  await expect(page.getByTestId('alert-entry').first()).toContainText('critical');

  await entry.getByRole('button', { name: 'Acknowledge SOS' }).click();
  await expect(panel.getByText('SOS acknowledged. Emergency contacts will not be emailed.')).toBeVisible();

  await page.reload({ waitUntil: 'networkidle' });
  const reloaded = page.locator('#sos-panel');
  await reloaded.scrollIntoViewIfNeeded();
  await expect(reloaded.getByText('SOS history (1)')).toBeVisible();
  await expect(reloaded.getByTestId('sos-entry').first()).toContainText('acknowledged');
  await expect(reloaded.getByTestId('sos-entry').first()).toContainText('Emergency contact Rahim: not needed (acknowledged)');
});
