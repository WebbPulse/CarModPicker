/**
 * Proves, on the built and prerendered site, that no third party learns a link
 * token and that no ad host is contacted before the visitor accepts cookies.
 *
 * Third parties never receive real traffic: every request that leaves the local
 * server is recorded and aborted, except the ad loader, which is answered with
 * a stub that reports the page address the way the real one does.
 */

import {
  expect,
  test,
  type BrowserContext,
  type Page,
  type Request,
} from '@playwright/test';

const TOKEN = 'FAKE-TOKEN-car209';
const AD_HOST =
  /(^|\.)(googlesyndication\.com|doubleclick\.net|adtrafficquality\.google|googleadservices\.com|fundingchoicesmessages\.google\.com)$/;
const LOCAL_HOSTS = new Set(['localhost', '127.0.0.1']);
const EXTENSION_ID = 'a'.repeat(32);

/** The ad loader stand in: it sends the page address to the ad server. */
const AD_LOADER_STUB = `
  fetch('https://googleads.g.doubleclick.net/pagead/ads?url=' +
    encodeURIComponent(location.href), { mode: 'no-cors' }).catch(() => {});
`;

type Consent = 'unset' | 'accepted';

const CONSENTS: Consent[] = ['unset', 'accepted'];

/** Every address that carries a token, session id or one-time state. */
const TOKEN_URLS = [
  `/reset-password?token=${TOKEN}`,
  `/reset-password/?token=${TOKEN}`,
  `/verify-email?token=${TOKEN}`,
  `/verify-email/confirm?token=${TOKEN}`,
  `/verify-email-change?token=${TOKEN}`,
  `/forgot-password/confirm?token=${TOKEN}`,
  `/checkout?status=success&session_id=${TOKEN}`,
  `/extension-auth?extensionId=${EXTENSION_ID}&state=${TOKEN}`,
  `/auth/extension-handoff?redirect_uri=https%3A%2F%2F${EXTENSION_ID}.chromiumapp.org%2F&state=${TOKEN}&code_challenge=${TOKEN}`,
  `/alerts/unsubscribe#token=${TOKEN}`,
  `/login?returnTo=${encodeURIComponent(`/extension-auth?state=${TOKEN}`)}`,
];

/** Public pages, both prerendered ones and one served by the fallback. */
const PUBLIC_URLS = ['/', '/about', '/privacy-policy', '/pricing', '/search'];

/** The addresses the token must leave before any page script runs. */
const STRIPPED_URLS = TOKEN_URLS.filter(
  (url) => !/^\/(login|alerts)\b/.test(url)
);

/** What a visit sent out of the browser. */
interface Traffic {
  /** Requests to a host that is not this site. */
  thirdParty: Request[];
  /** Requests to this site's own API. */
  api: Request[];
}

/**
 * Decodes a value until it stops changing, so a nested encoding hides nothing.
 *
 * @param value - The possibly encoded text.
 * @returns The decoded text.
 */
function fullyDecoded(value: string): string {
  let current = value;
  for (let depth = 0; depth < 5; depth += 1) {
    const next = current.replace(/(?:%[\dA-F]{2})+/gi, (escaped) => {
      try {
        return decodeURIComponent(escaped);
      } catch {
        return escaped;
      }
    });
    if (next === current) return current;
    current = next;
  }
  return current;
}

/**
 * Tells whether a request carries the token in its URL, body or any header.
 *
 * @param request - The recorded request.
 * @returns Whether the token is anywhere in it.
 */
function carriesToken(request: Request): boolean {
  return [
    request.url(),
    request.postData() ?? '',
    ...Object.values(request.headers()),
  ].some((part) => fullyDecoded(part).includes(TOKEN));
}

/**
 * Names the hosts of some requests, for a readable failure.
 *
 * @param requests - The recorded requests.
 * @returns Each host and path, without the query.
 */
function addresses(requests: Request[]): string[] {
  return requests.map((request) => {
    const { host, pathname } = new URL(request.url());
    return `${host}${pathname}`;
  });
}

/**
 * Records outgoing requests, answers the API with 401 and stubs the ad loader.
 *
 * @param context - The browser context to instrument.
 * @param consent - The stored cookie choice to start with.
 * @returns The traffic record, filled in as the page runs.
 */
async function record(
  context: BrowserContext,
  consent: Consent
): Promise<Traffic> {
  const traffic: Traffic = { thirdParty: [], api: [] };
  if (consent === 'accepted') {
    await context.addInitScript(() => {
      localStorage.setItem('cookie_consent_v1', 'accepted');
    });
  }
  context.on('request', (request) => {
    const url = new URL(request.url());
    if (!/^https?:$/.test(url.protocol)) return;
    if (!LOCAL_HOSTS.has(url.hostname)) traffic.thirdParty.push(request);
    else if (url.pathname.startsWith('/api/')) traffic.api.push(request);
  });
  await context.route(
    (url) => !LOCAL_HOSTS.has(url.hostname),
    (route) =>
      route.request().url().includes('/pagead/js/adsbygoogle.js')
        ? route.fulfill({
            contentType: 'text/javascript',
            headers: { 'access-control-allow-origin': '*' },
            body: AD_LOADER_STUB,
          })
        : route.abort('blockedbyclient')
  );
  await context.route(
    (url) => LOCAL_HOSTS.has(url.hostname) && url.pathname.startsWith('/api/'),
    (route) => route.fulfill({ status: 401, json: { detail: 'signed out' } })
  );
  return traffic;
}

/**
 * Opens an address and waits for its requests to finish.
 *
 * @param page - The page to drive.
 * @param url - The address to open.
 */
async function visit(page: Page, url: string): Promise<void> {
  await page.goto(url);
  await expect(page.locator('#root > *').first()).toBeAttached();
  await page.waitForLoadState('networkidle');
}

for (const consent of CONSENTS) {
  test.describe(`cookie consent ${consent}`, () => {
    for (const url of TOKEN_URLS) {
      test(`keeps the token from third parties on ${url}`, async ({
        context,
        page,
      }) => {
        const traffic = await record(context, consent);
        await visit(page, url);
        expect
          .soft(addresses(traffic.thirdParty.filter(carriesToken)))
          .toEqual([]);
        expect(
          addresses(
            traffic.thirdParty.filter((request) =>
              AD_HOST.test(new URL(request.url()).hostname)
            )
          )
        ).toEqual([]);
      });
    }
  });
}

for (const url of PUBLIC_URLS) {
  test(`contacts no ad host on ${url} before consent`, async ({
    context,
    page,
  }) => {
    const traffic = await record(context, 'unset');
    await visit(page, url);
    expect(
      addresses(
        traffic.thirdParty.filter((request) =>
          AD_HOST.test(new URL(request.url()).hostname)
        )
      )
    ).toEqual([]);
  });
}

test('still loads the ad script on / once consent is accepted', async ({
  context,
  page,
}) => {
  const traffic = await record(context, 'accepted');
  await visit(page, '/');
  expect(addresses(traffic.thirdParty)).toContain(
    'pagead2.googlesyndication.com/pagead/js/adsbygoogle.js'
  );
});

test('loads the ad script when the visitor accepts the banner', async ({
  context,
  page,
}) => {
  const traffic = await record(context, 'unset');
  await visit(page, '/');
  await page.getByRole('button', { name: 'Accept advertising' }).click();
  await expect
    .poll(() => addresses(traffic.thirdParty))
    .toContain('pagead2.googlesyndication.com/pagead/js/adsbygoogle.js');
});

for (const url of STRIPPED_URLS) {
  test(`removes the token from the address before scripts run on ${url}`, async ({
    context,
    page,
  }) => {
    await record(context, 'accepted');
    await page.route('**/assets/*.js', (route) => route.abort());
    await page.goto(url);
    expect(page.url()).not.toContain(TOKEN);
  });
}

for (const url of [
  `/verify-email?token=${TOKEN}`,
  `/verify-email-change?token=${TOKEN}`,
]) {
  test(`still spends the token with the API on ${url}`, async ({
    context,
    page,
  }) => {
    const traffic = await record(context, 'unset');
    await visit(page, url);
    expect(traffic.api.filter(carriesToken)).not.toHaveLength(0);
    expect(page.url()).not.toContain(TOKEN);
  });
}

test('still resets the password after a reload', async ({ context, page }) => {
  const traffic = await record(context, 'accepted');
  await visit(page, `/reset-password?token=${TOKEN}`);
  await page.reload();
  await page.getByLabel('New Password', { exact: true }).fill('Fake-pass-209');
  await page.getByLabel('Confirm New Password').fill('Fake-pass-209');
  await page.getByRole('button', { name: 'Set New Password' }).click();
  await expect
    .poll(() => traffic.api.filter(carriesToken).length)
    .toBeGreaterThan(0);
  expect(page.url()).not.toContain(TOKEN);
});

test('still passes the extension request on through sign in', async ({
  context,
  page,
}) => {
  await record(context, 'accepted');
  const url = `/extension-auth?extensionId=${EXTENSION_ID}&state=${TOKEN}`;
  await visit(page, url);
  await expect(page).toHaveURL(
    (current) =>
      current.pathname === '/login' &&
      current.searchParams.get('returnTo') === url
  );
});
