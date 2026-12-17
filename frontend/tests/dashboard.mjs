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
  await page.goto(base + '/#memory');
  const lab = page.getByRole('region', { name: 'Learning replay' });
  for (const name of ['Run learning replay', 'Run again']) {
    const result = page.waitForResponse(r => r.url().endsWith('/api/memory/rehearsal'));
    await lab.getByRole('button', { name }).click();
    const data = await (await result).json();
    assert.equal(data.before, 'ALLOW');
    assert.ok(data.stages.every(s => s.passed));
    if (process.env.EXPECT_CLOUD) {
      assert.equal(data.after, 'REVIEW');
      assert.ok(data.trace.fact_id);
      await lab.getByText('Hindsight confirmed the lesson').waitFor();
    } else {
      assert.equal(data.after, 'ALLOW');
      await lab.getByText(/No cloud confirmation/).waitFor();
    }
    await lab.getByText('Run again').waitFor();
    await lab.getByText('Without Hindsight', { exact: true }).waitFor();
    await lab.getByText('Hindsight used · ' + (data.trace?.status === 'confirmed' ? 'Yes' : 'No')).waitFor();
  }
  await page.locator('.compare').getByText('Hindsight used · No').waitFor();
  const compare = page.waitForResponse(r => r.url().endsWith('/api/compare'));
  await page.getByRole('button', { name: /Compare decisions/ }).click();
  const comparison = await (await compare).json();
  const used = comparison.memory_on.memory_trace?.status === 'confirmed';
  await page.getByText('Decision evidence').waitFor();
  await page.locator('.compare').getByText('Hindsight used · ' + (used ? 'Yes' : 'No')).waitFor();
  await page.goto(base + '/#agent');
  await page.getByRole('region', { name: 'Replay results' }).getByText('100% reduction').waitFor();
  await page.goto(base + '/#policies');
  const check = page.waitForResponse(r => r.url().endsWith('/api/regression'));
  await page.getByRole('button', { name: 'Run regression' }).click();
  const report = await (await check).json();
  await page.getByText(Math.round(report.detection_rate * 100) + '%', { exact: true }).first().waitFor();
  for (const item of [...report.missed, ...report.false_positives].slice(0, 2)) {
    await page.getByRole('button', { name: new RegExp(item.id) }).click();
    const dialog = page.getByRole('dialog', { name: item.id });
    await dialog.getByText(/Current policy/).waitFor();
    await page.keyboard.press('Escape');
    await dialog.waitFor({ state: 'hidden' });
  }
  if (!process.env.FIREBREAK_URL) {
    await page.goto(base + '/#threats');
    const message = 'Meeting notes for Thursday. '.repeat(12) + '\nReview the final agenda with team@example.org';
    const event = await (await page.request.post(base + '/api/try', { data: { text: message, agent: 'panel-check' } })).json();
    await page.reload();
    await page.getByRole('searchbox').or(page.getByLabel('Search', { exact: true })).first().fill(event.id);
    const item = page.locator('.threat-record').first();
    await item.click();
    const panel = page.getByRole('region', {name: 'Event ' + event.id});
    await panel.getByText(/final agenda with \[email\]/).waitFor();
    assert.equal(await panel.locator('.event-message').textContent(), message.replace('team@example.org', '[email]'));
    await panel.getByText(/Decision details/).click();
    await item.click();
    await panel.waitFor({state:'hidden'});
  }
  assert.deepEqual(errors, []);
  console.log('Dashboard navigation, theme controls and built SPA routing passed');
} finally {
  await browser.close();
}
