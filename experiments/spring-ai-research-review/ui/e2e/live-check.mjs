import { chromium, expect } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';
import path from 'node:path';

const base = process.env.STUDIO_LIVE_TEST_URL || 'http://127.0.0.1:18090';
const runId = process.env.STUDIO_LIVE_RUN_ID;
const directory = process.env.STUDIO_LIVE_ARTIFACT_DIRECTORY;
if (!runId || !directory) throw new Error('Set STUDIO_LIVE_RUN_ID and STUDIO_LIVE_ARTIFACT_DIRECTORY from the active test run.');
await mkdir(directory, { recursive: true });
const report = { status: 'failed', checks: {} };
let browser;
try {
  browser = await chromium.launch({ executablePath: process.env.STUDIO_CHROME_PATH || undefined });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  await page.goto(base);
  const config = await (await page.request.get(base + '/api/config')).json();
  expect(config.mode).toBe('live');
  await page.goto(base+'/?run='+runId);
  await expect(page.getByRole('heading', { name: 'The next step is yours.' })).toBeVisible({ timeout: 20000 });
  await expect(page.getByText('Live model', { exact: true })).toBeVisible();
  const latest = await page.locator('.abstract').innerText();
  const revision = page.getByLabel('Proposal revision');
  await expect(revision).toBeVisible();
  await revision.selectOption('0');
  await expect(page.getByRole('button', { name: 'Approve draft', exact: true })).toBeDisabled();
  report.checks['historical-approval-blocked'] = true;
  const original = await page.locator('.abstract').innerText();
  await revision.selectOption('-1');
  expect(latest).not.toBe(original);
  report.checks['revision-comparison'] = true;
  expect(await page.locator('.evidence-item').count()).toBeGreaterThan(0);
  report.checks['evidence-visible'] = true;
  await page.getByRole('tab', { name: /Reviews/ }).click();
  await expect(page.locator('.reviewer-summary')).toHaveCount(2);
  report.checks['reviewers-visible'] = true;
  await page.screenshot({ path: path.join(directory, 'live-before-approval.png'), fullPage: true });
  await page.getByLabel('Approval comment or requested changes').fill('Live functional check: inspected draft revisions, source passages and review feedback. Approved for test export.');
  await page.getByRole('button', { name: 'Approve draft', exact: true }).click();
  await expect(page.getByRole('link', { name: 'Export proposal' })).toBeVisible({ timeout: 20000 });
  report.checks['ui-approval'] = true;
  const downloadPromise = page.waitForEvent('download');
  await page.getByRole('link', { name: 'Export proposal' }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toBe('proposal.md');
  await download.saveAs(path.join(directory, 'browser-export.md'));
  report.checks['ui-export'] = true;
  await page.evaluate(() => { window.scrollTo(0, 0); document.activeElement?.blur(); });
  await page.screenshot({ path: path.join(directory, 'live-approved.png'), fullPage: true });
  report.status = 'passed';
} catch (error) {
  report.failureType = error.name;
  // No provider response or credential is copied to the report.
  console.error('Live browser check failed:', error.message);
  process.exitCode = 1;
} finally {
  if (browser) await browser.close();
  await writeFile(path.join(directory, 'browser.json'), JSON.stringify(report, null, 2) + '\n');
}
console.log(JSON.stringify(report));
