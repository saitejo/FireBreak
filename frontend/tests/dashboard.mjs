import assert from 'node:assert/strict';
import { chromium } from 'playwright-core';

const base = process.env.FIREBREAK_URL || 'http://127.0.0.1:18396';
const browser = await chromium.launch({ channel: 'chrome' });
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 960 } });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto(base);
  await page.getByRole('heading', { name: 'Secure every agent tool call.' }).waitFor();
  await page.getByRole('link', { name: 'See how it works' }).click();
  await page.getByRole('heading', { name: 'One workflow. Clear boundaries.' }).waitFor();
  await page.getByRole('heading', { name: 'One boundary for every action.' }).waitFor();
  await page.getByRole('heading', { name: 'Size Stripe refund limits.' }).waitFor();
  for (const tool of ['email.send', 'records.read', 'files.share', 'tickets.update']) await page.getByText(tool, { exact: true }).waitFor();
  await page.getByRole('heading', { name: 'Build your tool registry.' }).waitFor();
  const output = page.getByLabel('JSON template');
  const initial = JSON.parse(await output.inputValue());
  assert.equal(initial['records.read'].effect, 'private_read');
  assert.equal(initial['email.send'].effect, 'external');
  assert.match(initial['records.read'].token, /^REPLACE_WITH_UNIQUE_HANDLER_TOKEN_/);
  assert.notEqual(initial['records.read'].token, initial['email.send'].token);
  await page.getByLabel('Handler URL 1').fill('http://tools.example/records/read');
  assert.equal(await page.getByRole('button', { name: 'Download JSON' }).isDisabled(), true);
  await page.getByLabel('Handler URL 1').fill('https://tools.example/records/read?secret=x');
  assert.equal(await output.inputValue(), '');
  await page.getByLabel('Handler URL 1').fill('https://tools.example/records/read');
  await page.getByLabel('Tool name 2').fill('records.read');
  assert.equal(await page.getByRole('button', { name: 'Copy JSON' }).isDisabled(), true);
  await page.getByLabel('Tool name 2').fill('email.send');
  await page.getByRole('button', { name: 'Add tool' }).click();
  await page.getByLabel('Tool name 3').fill('tickets.update');
  await page.getByLabel('Handler URL 3').fill('https://tools.example/tickets/update');
  await page.getByLabel('Effect 3').selectOption('write');
  assert.equal(JSON.parse(await output.inputValue())['tickets.update'].effect, 'write');
  await page.getByRole('button', { name: 'Remove tool 3' }).click();
  assert.equal(Object.keys(JSON.parse(await output.inputValue())).length, 2);
  assert.equal(await page.getByRole('link', { name: 'Console' }).getAttribute('href'), '/console');
  assert.equal(await page.getByRole('navigation').getByRole('link', { name: 'Integration guide', exact: true }).getAttribute('href'), '/guide');
  await page.getByRole('link', { name: 'Apply for the $2,500 pilot' }).click();
  await page.getByLabel('Work email').fill('test@example.com');
  await page.getByLabel('Company', { exact: true }).fill('Example');
  await page.getByLabel('Describe your agent workflow').fill('Support agents update ticket fields after review.');
  let attempts = 0;
  await page.route('**/v1/pilots', async route => {
    attempts++;
    assert.deepEqual(route.request().postDataJSON(), { email: 'test@example.com', company: 'Example', workflow: 'Support agents update ticket fields after review.' });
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
