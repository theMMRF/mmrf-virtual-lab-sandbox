// Cohort Builder and Repository as each test user, through the e2e gateway.
// Usage: node e2e/real-gen3/screenshots.mjs <output dir> <user>=<expected cases and files> ...
import { mkdir } from 'node:fs/promises';
import { chromium, expect } from '@playwright/test';

const origin = process.env.E2E_ORIGIN || 'http://localhost:3081';
const [out, ...expectations] = process.argv.slice(2);
await mkdir(out, { recursive: true });
const browser = await chromium.launch({ headless: true });
try {
  for (const pair of expectations) {
    const [user, cases] = pair.split('=');
    const switched = await fetch(`${origin}/e2e/as/${user}`);
    if (!switched.ok) throw new Error(`cannot switch to ${user}`);
    const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
    for (const app of ['CohortBuilder', 'Repository']) {
      await page.goto(`${origin}/?app=${app}`, { waitUntil: 'domcontentloaded' });
      if (app === 'CohortBuilder') {
        const count = Number(cases).toLocaleString('en-US');
        await expect(page.locator('body')).toContainText(new RegExp(`${count}\\s*CASES`, 'i'), { timeout: 60000 });
        await expect(page.getByText('SYNTHETIC-MM', { exact: true }).first()).toBeVisible({ timeout: 60000 });
      } else {
        const files = Number(cases).toLocaleString('en-US');
        await expect(page.locator('body')).toContainText(new RegExp(`TOTAL OF\\s*${files}\\s*FILES`, 'i'), { timeout: 60000 });
        await expect(page.getByText('SYNTH-SAMPLE-0001.synthetic.fasta', { exact: true })).toBeVisible({ timeout: 60000 });
      }
      await page.mouse.move(0, 0);
      await page.screenshot({ path: `${out}/${user}-${app}.png` });
      console.log(`PASS ${user} ${app}${app === 'CohortBuilder' ? ` shows ${cases} cases` : ''}`);
    }
    await page.close();
  }
} finally {
  await browser.close();
  await fetch(`${origin}/e2e/as/alice`).catch(() => {});
}
