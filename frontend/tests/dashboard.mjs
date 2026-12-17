import assert from 'node:assert/strict';
import { chromium } from 'playwright-core';

const base = process.env.FIREBREAK_URL || 'http://127.0.0.1:18396';
const browser = await chromium.launch({ channel: 'chrome' });
try {
  const page = await browser.newPage({ viewport: { width: 1440, height: 960 } });
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  for (const [hash, heading] of [['immune', 'Immune lab'], ['overview', 'Overview'], ['redblue', 'Immune lab']]) {
    await page.goto(base + '/#' + hash);
    await page.getByRole('heading', { name: heading, exact: true, level: 1 }).waitFor();
  }
  for (const theme of ['dark', 'light', 'system']) {
    const button = page.getByRole('button', { name: theme + ' theme', exact: true });
    await button.click();
    await page.locator('html[data-theme="' + theme + '"]').waitFor();
    assert.equal(await button.getAttribute('aria-pressed'), 'true');
  }
  for (const path of ['/api/missing', '/v1/missing']) {
    const response = await page.request.get(base + path);
    assert.equal(response.status(), 404);
    assert.ok((await response.json()).detail);
  }
  const route = await page.request.get(base + '/dashboard');
  assert.match(route.headers()['content-type'], /text\/html/);
  assert.deepEqual(errors, []);
  console.log('Dashboard navigation, theme controls and built SPA routing passed');
} finally {
  await browser.close();
}
