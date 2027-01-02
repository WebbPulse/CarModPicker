import { stubAccessToken } from '@webbpulse/auth/testing';
import { test, expect, type Route, type Request } from './fixtures';

const FIXED_NOW_ISO = '2026-04-25T12:00:00.000Z';

const USER_ID = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa';

/** Admin user fixture; `is_admin` satisfies the dashboard's access check. */
const MOCK_ADMIN_USER = {
  id: USER_ID,
  username: 'admintester',
  email: 'admintester@example.com',
  disabled: false,
  email_verified: true,
  image_urls: null,
  is_superuser: false,
  is_admin: true,
  is_service_account: false,
  subscription_tier: 'free',
  subscription_status: 'inactive',
  totp_enabled: false,
};

/**
 * Fulfil a mocked route with a JSON body.
 */
function jsonResponse(route: Route, body: unknown, status = 200) {
  return route.fulfill({
    status,
    contentType: 'application/json',
    body: JSON.stringify(body),
  });
}

/**
 * Serve the admin pages' API contract from fixtures, 404ing anything else.
 *
 * The route matcher excludes Vite source modules at `/src/api/*.ts`.
 */
async function mockApi(page: import('@playwright/test').Page): Promise<void> {
  await page.route(
    /\/api\/(?!.*\.ts)/,
    async (route: Route, request: Request) => {
      const url = new URL(request.url());
      const path = url.pathname.replace(/^\/api/, '');
      const method = request.method();

      if (path === '/auth/refresh' && method === 'POST') {
        return jsonResponse(route, {
          access_token: stubAccessToken('e2e-admin'),
          token_type: 'bearer',
          expires_in: 3600,
        });
      }
      if (path === '/users/me' && method === 'GET') {
        return jsonResponse(route, MOCK_ADMIN_USER);
      }
      if (path === '/app-settings/' && method === 'GET') {
        return jsonResponse(route, {
          premium_disabled: true,
          updated_at: FIXED_NOW_ISO,
        });
      }

      if (path.startsWith('/admin/') && method === 'GET') {
        return jsonResponse(route, {});
      }

      return jsonResponse(
        route,
        { detail: `Mock miss: ${method} ${path}` },
        404
      );
    }
  );
}

/**
 * Install the API mocks, pin the clock, and suppress the consent and promo
 * overlays so snapshots are deterministic on every viewport.
 */
async function setupPage(page: import('@playwright/test').Page): Promise<void> {
  await page.addInitScript((nowIso: string) => {
    const fixed = new Date(nowIso).getTime();
    const realNow = Date.now.bind(Date);
    Date.now = () => fixed;
    (globalThis as unknown as Record<string, unknown>).__REAL_DATE_NOW__ =
      realNow;
  }, FIXED_NOW_ISO);

  await page.addInitScript(() => {
    try {
      localStorage.setItem('cookie_consent_v1', 'accepted');
      const today = new Date();
      const y = today.getFullYear();
      const m = String(today.getMonth() + 1).padStart(2, '0');
      const d = String(today.getDate()).padStart(2, '0');
      localStorage.setItem(
        'chrome_extension_promo_last_dismissed',
        `${y}-${m}-${d}`
      );
    } catch {
      return;
    }
  });

  await mockApi(page);

  page.on('pageerror', (err) => {
    throw err;
  });
}

/**
 * Wait for the network, fonts, and a short settle window before snapshotting.
 */
async function waitForPageReady(
  page: import('@playwright/test').Page
): Promise<void> {
  await page.waitForLoadState('networkidle');
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(300);
}

test('admin dashboard visual regression', async ({ page }) => {
  await setupPage(page);

  await page.goto('/admin');
  await waitForPageReady(page);

  await expect(
    page.getByRole('heading', { name: 'System Statistics' })
  ).toBeVisible();

  await expect(page).toHaveScreenshot('admin-dashboard-1.png', {
    fullPage: true,
  });
});
