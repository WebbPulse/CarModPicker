import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  mockFetch,
  stubAccessToken,
  tokenResponse,
} from '@webbpulse/auth/testing';
import { anyParser } from '../test/utils/parser';
import { mockUser } from '../test/mocks/api';
import {
  CURRENT_USER_PATH,
  getIdentityClient,
  resetIdentityClientForTests,
} from './identityClient';

/** Loads the module with the environment stubbed to `apiUrl`. */
const loadWithApiUrl = async (apiUrl: string) => {
  vi.resetModules();
  vi.stubEnv('VITE_API_URL', apiUrl);
  return import('./identityClient');
};

afterEach(() => {
  resetIdentityClientForTests();
  vi.unstubAllEnvs();
  vi.resetModules();
});

describe('getIdentityClient', () => {
  it('builds a client and caches it', () => {
    const first = getIdentityClient();
    expect(first).not.toBeNull();
    expect(getIdentityClient()).toBe(first);
  });

  it('builds a fresh client after the test reset', () => {
    const first = getIdentityClient();
    resetIdentityClientForTests();
    expect(getIdentityClient()).not.toBe(first);
  });
});

describe('the identity origin', () => {
  it('is the deployed API base stripped back to its origin', async () => {
    const fresh = await loadWithApiUrl('https://api.carmodpicker.com/api');
    expect(fresh.identityOrigin()).toBe('https://api.carmodpicker.com');
    expect(fresh.identityUrl('/api/auth/passkeys/availability')).toBe(
      'https://api.carmodpicker.com/api/auth/passkeys/availability'
    );
  });

  it('keeps the local backend port', async () => {
    const fresh = await loadWithApiUrl('http://localhost:8000/api');
    expect(fresh.identityOrigin()).toBe('http://localhost:8000');
  });

  it('is empty for the root relative default, so a route resolves on the page origin', async () => {
    const fresh = await loadWithApiUrl('');
    expect(fresh.identityOrigin()).toBe('');
    expect(fresh.identityUrl('/api/auth/login')).toBe('/api/auth/login');
  });
});

describe('CURRENT_USER_PATH', () => {
  it('carries the /api prefix the gateway routes on', () => {
    expect(CURRENT_USER_PATH).toBe('/api/users/me');
  });

  it('is what the built client reads the signed in user from, on the configured origin', async () => {
    vi.resetModules();
    vi.stubEnv('VITE_API_URL', 'https://api.carmodpicker.com');
    const built = vi.fn();
    vi.doMock('@webbpulse/auth/browser', async () => {
      const actual = await vi.importActual<
        typeof import('@webbpulse/auth/browser')
      >('@webbpulse/auth/browser');
      return {
        ...actual,
        createIdentityClientSingleton: (
          options: Parameters<typeof actual.createIdentityClientSingleton>[0]
        ) =>
          actual.createIdentityClientSingleton({
            ...options,
            createClient: (clientOptions) => {
              built(clientOptions);
              return { dispose: () => undefined } as never;
            },
          }),
      };
    });

    try {
      const fresh = await import('./identityClient');
      fresh.getIdentityClient();

      const options = built.mock.calls.at(0)?.at(0) as {
        baseUrl: string;
        loadUser: (api: { get: ReturnType<typeof vi.fn> }) => Promise<unknown>;
      };
      expect(options.baseUrl).toBe('https://api.carmodpicker.com');

      const get = vi.fn().mockResolvedValue({ data: { id: 1 } });
      await expect(options.loadUser({ get })).resolves.toEqual({ id: 1 });
      expect(get).toHaveBeenCalledWith('/api/users/me', {
        parse: anyParser(),
      });
      const config: unknown = get.mock.calls.at(0)?.at(1);
      const parseUser: unknown =
        typeof config === 'object' && config !== null && 'parse' in config
          ? config.parse
          : undefined;
      if (typeof parseUser !== 'function') {
        throw new Error('loadUser passed no parser');
      }
      const parse = (body: unknown): unknown =>
        Reflect.apply(parseUser, undefined, [body]);
      expect(() => parse({ id: 1 })).toThrow();
      expect(parse(mockUser)).toEqual(mockUser);
      expect(options.baseUrl + String(get.mock.calls.at(0)?.at(0))).toBe(
        'https://api.carmodpicker.com/api/users/me'
      );
    } finally {
      vi.doUnmock('@webbpulse/auth/browser');
    }
  });
});

describe('the startup refresh', () => {
  /**
   * Answers the refresh with `extra` beside the tokens, and the profile route
   * with the mock user, recording every request path.
   *
   * @param extra - What the refresh body carries besides the tokens.
   * @returns The user the client settled on and the paths it requested.
   */
  const startUp = async (extra: Record<string, unknown>) => {
    const paths: string[] = [];
    const json = (body: unknown) =>
      new Response(JSON.stringify(body), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    vi.stubGlobal('fetch', (input: RequestInfo | URL) => {
      const url = input instanceof Request ? input.url : String(input);
      const path = new URL(url, 'https://api.carmodpicker.com').pathname;
      paths.push(path);
      return Promise.resolve(
        path === CURRENT_USER_PATH
          ? json(mockUser)
          : json({
              access_token: stubAccessToken('user-1'),
              token_type: 'bearer',
              expires_in: 900,
              ...extra,
            })
      );
    });
    try {
      const fresh = await loadWithApiUrl('https://api.carmodpicker.com/api');
      const user = await fresh.getIdentityClient()?.initialize();
      fresh.resetIdentityClientForTests();
      return { user, paths };
    } finally {
      vi.unstubAllGlobals();
    }
  };

  it('takes the profile the refresh carried, with no profile read', async () => {
    const { user, paths } = await startUp({ user: mockUser });
    expect(user).toEqual(mockUser);
    expect(paths).toEqual(['/api/auth/refresh']);
  });

  it.each([
    ['carried none', {}],
    ['carried one the schema refuses', { user: { id: 1 } }],
  ])('reads the profile itself when the refresh %s', async (_name, extra) => {
    const { user, paths } = await startUp(extra);
    expect(user).toEqual(mockUser);
    expect(paths).toEqual(['/api/auth/refresh', CURRENT_USER_PATH]);
  });
});

describe('a session that now belongs to a different account', () => {
  const answers = (accountIds: string[]) => {
    const server = mockFetch(
      {
        'POST /api/auth/refresh': () =>
          tokenResponse(stubAccessToken(accountIds.shift() ?? 'user-2')),
        [`GET ${CURRENT_USER_PATH}`]: { body: mockUser },
      },
      { baseUrl: 'https://api.carmodpicker.com' }
    );
    const reload = vi.fn();
    vi.stubGlobal('fetch', server.fetch);
    vi.stubGlobal('location', { ...window.location, reload });
    return { server, reload };
  };

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('reloads the page once, with no sign-out call and no further refresh', async () => {
    const { server, reload } = answers(['user-1', 'user-2']);
    const fresh = await loadWithApiUrl('https://api.carmodpicker.com/api');
    const client = fresh.getIdentityClient();
    await client?.initialize();
    expect(client?.getAccountId()).toBe('user-1');
    expect(reload).not.toHaveBeenCalled();

    await expect(client?.refresh()).resolves.toBeNull();
    await client?.refresh();
    fresh.resetIdentityClientForTests();

    expect(reload).toHaveBeenCalledTimes(1);
    expect(client?.getAccessToken()).toBeNull();
    expect(server.requests.map(({ path }) => path)).toEqual([
      '/api/auth/refresh',
      CURRENT_USER_PATH,
      '/api/auth/refresh',
    ]);
  });

  it('does not reload when the same account is refreshed', async () => {
    const { reload } = answers(['user-1', 'user-1']);
    const fresh = await loadWithApiUrl('https://api.carmodpicker.com/api');
    const client = fresh.getIdentityClient();
    await client?.initialize();
    await client?.refresh();
    expect(client?.getAccountId()).toBe('user-1');
    fresh.resetIdentityClientForTests();
    expect(reload).not.toHaveBeenCalled();
  });
});

describe('the extension handoff allowlist', () => {
  const extensionId = 'dbglgmnnfandmnacdpibkfggkadjikkg';
  const redirectUri = `chrome-extension://${extensionId}/auth-callback.html`;
  const challenge = 'E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM';

  it('lets the client target an extension VITE_ALLOWED_EXTENSION_IDS names', async () => {
    vi.stubEnv('VITE_ALLOWED_EXTENSION_IDS', extensionId);
    resetIdentityClientForTests();

    const outcome = await getIdentityClient()?.mintExtensionHandoff({
      codeChallenge: challenge,
      redirectUri,
    });

    expect(outcome).toMatchObject({ ok: false, reason: 'not-authenticated' });
  });

  it('refuses every extension when the variable is unset', async () => {
    vi.stubEnv('VITE_ALLOWED_EXTENSION_IDS', '');
    resetIdentityClientForTests();

    const outcome = await getIdentityClient()?.mintExtensionHandoff({
      codeChallenge: challenge,
      redirectUri,
    });

    expect(outcome).toMatchObject({ ok: false, reason: 'scheme-not-allowed' });
  });
});
