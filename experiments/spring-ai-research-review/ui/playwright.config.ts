import { defineConfig } from '@playwright/test';
export default defineConfig({ testDir:'./e2e', timeout:45000, workers:1, retries:0,
  reporter:[['list'],['json',{outputFile:'test-results/results.json'}]],
  use:{ baseURL:process.env.STUDIO_TEST_URL || 'http://127.0.0.1:8090',
    launchOptions: process.env.STUDIO_CHROME_PATH ? { executablePath:process.env.STUDIO_CHROME_PATH } : {},
    screenshot:'only-on-failure',trace:'retain-on-failure' },
});
