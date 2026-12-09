import { test, expect, type Route, type Request } from '@playwright/test';

// ---------------------------------------------------------------------------
// Mock fixtures (M002/S11/T04)
// ---------------------------------------------------------------------------
//
// Slice this spec covers (S11): /admin (AdminDashboard) reskinned onto the
// S08 ui/Button design-system primitive. The spec asserts:
//   1. /admin visual regression at mobile / tablet / desktop (3 baselines).
//
// Conventions inherited from frontend/e2e/parts-catalog.spec.ts (S10/T04)
// and frontend/e2e/build-list.spec.ts (S09/T04):
//   - MEM082: page.route() URL matcher MUST be `/\/api\/(?!.*\.ts)/` so it
//     does not swallow Vite's source modules at /src/api/*.ts.
//   - MEM098/MEM103: pre-accept the cookie-consent banner via addInitScript
//     so the mobile (375px) viewport doesn't have the bottom banner overlay
//     intercept clicks or move layout.
//   - MEM108/MEM109: pre-dismiss the chrome-extension promo for today (its 2s
//     detect-then-show timer can race the snapshot otherwise).
//   - MEM066/MEM068: every Playwright project uses Desktop Chrome (already
//     enforced in playwright.config.ts) so chromium-only baselines are stable.
//   - MEM105: gate per-project tests via `testInfo.project.name`, not env.
//   - Pin Date.now() to FIXED_NOW_ISO for deterministic rendering.
//   - page.on('pageerror') re-throws runtime React errors as hard failures.

const FIXED_NOW_ISO = '2026-04-25T12:00:00.000Z';

const USER_ID = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa';

// Admin variant of the standard MOCK_USER shape (mirrors parts-catalog.spec.ts:68
// but with is_admin: true so AdminDashboard's redirect-on-non-admin path is
// satisfied and the dashboard renders).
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

// ---------------------------------------------------------------------------
// API mock router
// ---------------------------------------------------------------------------

function jsonResponse(route: Route, body: unknown, status = 200) {
  return route.fulfill({
    status,
    contentType: 'application/json',
    body: JSON.stringify(body),
  });
}

async function mockApi(page: import('@playwright/test').Page): Promise<void> {
  // MEM082: regex matcher excludes Vite source modules at /src/api/*.ts.
  await page.route(
    /\/api\/(?!.*\.ts)/,
    async (route: Route, request: Request) => {
      const url = new URL(request.url());
      const path = url.pathname.replace(/^\/api/, '');
      const method = request.method();

      // ---------- Auth + global settings ----------
      if (path === '/users/me' && method === 'GET') {
        return jsonResponse(route, MOCK_ADMIN_USER);
      }
      if (path === '/app-settings/' && method === 'GET') {
        return jsonResponse(route, {
          premium_disabled: true,
          updated_at: FIXED_NOW_ISO,
        });
      }

      // Defensive fallthrough for any unexpected admin endpoint hit during
      // dashboard render (most are not called from /admin itself, which is
      // pure navigation cards). Return an empty object to keep the bundle
      // alive rather than crashing on a 404 axios reject.
      if (path.startsWith('/admin/') && method === 'GET') {
        return jsonResponse(route, {});
      }

      // Default: 404 — surface unexpected calls so the test (via the
      // pageerror listener) flags drift from the contract.
      return jsonResponse(
        route,
        { detail: `Mock miss: ${method} ${path}` },
        404,
      );
    },
  );
}

// ---------------------------------------------------------------------------
// Deterministic page setup helpers
// ---------------------------------------------------------------------------

async function setupPage(
  page: import('@playwright/test').Page,
): Promise<void> {
  // Pin Date.now() so any rendering that depends on "now" is deterministic.
  await page.addInitScript((nowIso: string) => {
    const fixed = new Date(nowIso).getTime();
    const realNow = Date.now.bind(Date);
    Date.now = () => fixed;
    (globalThis as unknown as Record<string, unknown>).__REAL_DATE_NOW__ =
      realNow;
  }, FIXED_NOW_ISO);

  // MEM098: pre-accept cookie-consent + MEM108/MEM109: pre-dismiss the
  // chrome-extension promo for today so its 2s detect-then-show timer can't
  // race the full-page snapshot.
  await page.addInitScript(() => {
    try {
      localStorage.setItem('cookie_consent_v1', 'accepted');
      const today = new Date();
      const y = today.getFullYear();
      const m = String(today.getMonth() + 1).padStart(2, '0');
      const d = String(today.getDate()).padStart(2, '0');
      localStorage.setItem(
        'chrome_extension_promo_last_dismissed',
        `${y}-${m}-${d}`,
      );
    } catch {
      // localStorage unavailable (private mode); banner stays.
    }
  });

  await mockApi(page);

  page.on('pageerror', (err) => {
    throw err;
  });
}

async function waitForPageReady(
  page: import('@playwright/test').Page,
): Promise<void> {
  await page.waitForLoadState('networkidle');
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(300);
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

test('admin dashboard visual regression', async ({ page }) => {
  await setupPage(page);

  await page.goto('/admin');
  await waitForPageReady(page);

  // Spot-check that the dashboard rendered its section cards so a
  // route/registration regression fails here loudly rather than silently
  // producing a stale baseline.
  await expect(
    page.getByRole('heading', { name: 'System Statistics' }),
  ).toBeVisible();

  await expect(page).toHaveScreenshot('admin-dashboard-1.png', {
    fullPage: true,
  });
});
