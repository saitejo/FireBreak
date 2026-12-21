import assert from 'node:assert/strict';
import { chromium } from 'playwright-core';

const base = process.env.FIREBREAK_URL || 'http://127.0.0.1:18396';
const browser = await chromium.launch({ channel: 'chrome' });
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 960 } });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(base);
  await page.getByRole('heading', { name: 'Give agents bounded authority.' }).waitFor();
  await page.getByRole('link', { name: 'See how it works' }).click();
  await page.getByRole('heading', { name: 'One workflow. Clear boundaries.' }).waitFor();
  assert.equal(await page.getByRole('link', { name: 'Console' }).getAttribute('href'), '/console');
  assert.equal(await page.getByRole('navigation').getByRole('link', { name: 'Integration guide', exact: true }).getAttribute('href'), '/guide');
  await page.getByRole('link', { name: 'Apply for a design pilot' }).click();
  await page.getByLabel('Work email').fill('test@example.com');
  await page.getByLabel('Company', { exact: true }).fill('Example');
  await page.getByLabel('Describe your refund workflow').fill('Support reviews refund requests for orders.');
  let attempts = 0;
  await page.route('**/v1/pilots', async route => {
    attempts++;
    assert.deepEqual(route.request().postDataJSON(), { email: 'test@example.com', company: 'Example', workflow: 'Support reviews refund requests for orders.' });
    await route.fulfill({ status: attempts === 1 ? 503 : 201, contentType: 'application/json', body: JSON.stringify(attempts === 1 ? {} : { reference: 'pilot-test' }) });
  });
  await page.getByRole('button', { name: 'Apply for the pilot' }).click();
  await page.getByRole('alert').waitFor();
  await page.getByRole('button', { name: 'Apply for the pilot' }).click();
  await page.getByText('pilot-test', { exact: true }).waitFor();
  await page.getByRole('button', { name: 'Submit another application' }).click();
  await page.getByLabel('Work email').waitFor();
  for (const width of [375, 768, 1440]) {
    await page.setViewportSize({ width, height: 850 });
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth), 'No horizontal overflow at ' + width);
  }
  assert.deepEqual(errors, []);
  console.log('Marketing navigation, pilot submission, retry and responsive widths passed');
} finally {
  await browser.close();
}
