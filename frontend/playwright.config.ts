/**
 * Playwright configuration for the end to end suite under e2e/.
 */

import { defineConfig, devices } from '@playwright/test';

/** Specs that run against the built site instead of the dev server. */
const DIST_SPECS = /\.dist\.spec\.ts$/;

const DIST_ORIGIN = 'http://localhost:4173';

export default defineConfig({
  tsconfig: './e2e/tsconfig.json',
  testDir: './e2e',
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  ...(process.env.CI ? { workers: 1 } : {}),
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : 'html',
  timeout: 30_000,
  expect: {
    toHaveScreenshot: {
      maxDiffPixelRatio: 0.002,
      animations: 'disabled',
    },
  },
  use: {
    baseURL: 'http://localhost:4000',
    trace: 'on-first-retry',
  },
  projects: [
    {
      name: 'mobile',
      testIgnore: DIST_SPECS,
      use: {
        ...devices['Desktop Chrome'],
        viewport: { width: 375, height: 667 },
      },
    },
    {
      name: 'tablet',
      testIgnore: DIST_SPECS,
      use: {
        ...devices['Desktop Chrome'],
        viewport: { width: 768, height: 1024 },
      },
    },
    {
      name: 'desktop',
      testIgnore: DIST_SPECS,
      use: {
        ...devices['Desktop Chrome'],
        viewport: { width: 1280, height: 800 },
      },
    },
    {
      name: 'dist',
      testMatch: DIST_SPECS,
      use: {
        ...devices['Desktop Chrome'],
        baseURL: DIST_ORIGIN,
        viewport: { width: 1440, height: 900 },
      },
    },
  ],
  webServer: [
    {
      command: 'npm run dev',
      url: 'http://localhost:4000',
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
    {
      command: 'npm run build && node scripts/serve-dist.mjs 4173',
      url: DIST_ORIGIN,
      env: { VITE_API_URL: DIST_ORIGIN },
      reuseExistingServer: !process.env.CI,
      timeout: 300_000,
    },
  ],
});
