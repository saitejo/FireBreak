// Only the isolated loopback fixture started by verify_release.py may receive these requests.
import assert from 'node:assert/strict';
import { chromium } from 'playwright-core';

const { SITE_URL, GATEWAY_URL, TEST_INBOX, TEST_OPERATOR, SCREENSHOT_DIR } = process.env;
for (const url of [SITE_URL, GATEWAY_URL]) assert.match(url, /^http:\/\/127\.0\.0\.1:\d+$/);
const browser = await chromium.launch({channel: 'chrome'});
const errors = [];
try {
  const page = await browser.newPage({ viewport: {width: 1440, height: 940} });
  page.setDefaultTimeout(5000);
  page.on('pageerror', e => errors.push(e.message));
  page.on('dialog', async dialog => { await dialog.accept(); });
  page.on('request', req => assert.ok([SITE_URL, GATEWAY_URL].includes(new URL(req.url()).origin)));
  for (const url of [SITE_URL, GATEWAY_URL]) assert.equal((await page.request.get(url + '/ready')).status(), 200);
  await page.goto(SITE_URL);
  await page.getByRole('heading', { name: 'Give agents bounded authority.' }).waitFor();
  await page.evaluate(() => document.fonts.ready);
  if (SCREENSHOT_DIR) await page.screenshot({path: SCREENSHOT_DIR + '/site.png'});
  await page.getByText('$625.00', {exact:true}).waitFor();
  await page.getByLabel('Burst capacity').fill('300');
  await page.getByText('$325.00', {exact:true}).waitFor();
  await page.getByLabel('Work email').fill('release@example.invalid');
  await page.getByLabel('Company', {exact:true}).fill('Release <test>');
  await page.getByLabel('Describe your refund workflow').fill('A synthetic deployment check.');
  await page.getByRole('button', { name: 'Apply for the pilot' }).click();
  const reference = await page.locator('.form-success strong').innerText();
  assert.match(reference, /^FB-[0-9A-F]{16}$/);
  async function connect(url, token) {
    await page.goto(url + '/console');
    await page.locator('#token').fill(token);
    await page.locator('#connect-button').click();
    await page.locator('#workspace').waitFor({state:'visible'});
    assert.equal(await page.locator('#token').inputValue(), '');
  }
  await connect(SITE_URL, TEST_INBOX);
  await page.getByText(reference, {exact:false}).waitFor();
  await page.getByText('Release <test>', {exact:true}).waitFor();
  await page.getByText('Delete application').click();
  await page.getByText('No pilot applications yet.').waitFor();
  await page.locator('#disconnect').click();
  await connect(GATEWAY_URL, TEST_OPERATOR);
  await page.getByText('release_grant', {exact:true}).first().waitFor();
  await page.getByRole('button', {name:'Revoke'}).click();
  await page.getByText('Revoked', {exact:true}).waitFor();
  await page.locator('#disconnect').click();
  for (const path of ['/', '/guide', '/console']) {
    await page.goto(SITE_URL + path);
    for (const width of [320,375,768,1024,1440]) {
      await page.setViewportSize({width, height:850});
      await page.evaluate(() => document.fonts.ready);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), path + ' overflow at ' + width);
      if (SCREENSHOT_DIR && width === 375 && path === '/') await page.screenshot({path: SCREENSHOT_DIR + '/mobile.png'});
    }
  }
  assert.deepEqual(errors, []);
  console.log('Two isolated services passed readiness, sizing, real inbox create/read/delete, grant revocation and 15 layout checks.');
} finally { await browser.close(); }
