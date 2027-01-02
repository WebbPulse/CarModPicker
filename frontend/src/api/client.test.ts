import {
  ApiResponseValidationError,
  isResponseValidationError,
} from '@webbpulse/api-client';
import {
  errorResponse,
  mockFetch,
  stubAccessToken,
  tokenResponse,
} from '@webbpulse/auth/testing';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { z } from 'zod';

/** The Request the client handed to fetch, for asserting on. */
interface Captured {
  url: string;
  init: RequestInit;
}

/**
 * Installs a fetch stub and returns the calls it captured. Resolves 200 with an
 * empty JSON body unless the case passes its own.
 */
function stubFetch(response?: Response): Captured[] {
  const calls: Captured[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn((input: string, init?: RequestInit) => {
      calls.push({ url: input, init: init ?? {} });
      return Promise.resolve(
        response ??
          new Response(JSON.stringify({}), {
            status: 200,
            headers: { 'content-type': 'application/json' },
          })
      );
    })
  );
  return calls;
}

/** The single captured call, failing loudly rather than returning undefined. */
function only(calls: Captured[]): Captured {
  expect(calls).toHaveLength(1);
  const call = calls[0];
  if (call === undefined) throw new Error('no fetch call captured');
  return call;
}

const headerValue = (init: RequestInit, name: string): string | null =>
  new Headers(init.headers).get(name);

beforeEach(() => {
  vi.doUnmock('./client');
  vi.resetModules();
  localStorage.clear();
});

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe('client.ts — token helpers', () => {
  it('setStoredToken writes nothing anywhere a script can read back', async () => {
    const { setStoredToken } = await import('./client');
    setStoredToken('abc-123');
    expect(localStorage.getItem('access_token')).toBeNull();
    expect(localStorage.length).toBe(0);
  });

  it('getStoredToken returns null when no client has a token', async () => {
    const { getStoredToken } = await import('./client');
    expect(getStoredToken()).toBeNull();
  });

  it('removeStoredToken is callable and clears nothing of its own', async () => {
    const { getStoredToken, removeStoredToken } = await import('./client');
    expect(() => removeStoredToken()).not.toThrow();
    expect(getStoredToken()).toBeNull();
  });
});

describe('client.ts — credentials', () => {
  it('sends credentials so cross-subdomain cookies reach the API host', async () => {
    const calls = stubFetch();
    const { apiClient } = await import('./client');
    await apiClient.get('/health');
    expect(only(calls).init.credentials).toBe('include');
  });
});

describe('client.ts — query parameters', () => {
  it('expands array values as repeated keys (ids=1&ids=2&ids=3)', async () => {
    const calls = stubFetch();
    const { apiClient } = await import('./client');
    await apiClient.get('/parts', { params: { ids: [1, 2, 3] } });
    expect(only(calls).url).toContain('ids=1&ids=2&ids=3');
  });

  it('passes URLSearchParams through, repeating keys it already holds', async () => {
    const calls = stubFetch();
    const { apiClient } = await import('./client');
    const params = new URLSearchParams();
    params.append('ids', '7');
    params.append('ids', '8');
    params.append('q', 'brake');
    await apiClient.get('/parts', { params });

    const { url } = only(calls);
    expect(url).toContain('ids=7&ids=8');
    expect(url).toContain('q=brake');
  });

  it('skips undefined and null values but keeps falsy 0 and empty string', async () => {
    const calls = stubFetch();
    const { apiClient } = await import('./client');
    await apiClient.get('/parts', {
      params: {
        skip: 0,
        name: '',
        missing: undefined,
        absent: null,
      },
    });

    const { url } = only(calls);
    expect(url).toContain('skip=0');
    expect(url).toContain('name=');
    expect(url).not.toContain('missing');
    expect(url).not.toContain('absent');
  });

  it('URL-encodes special characters in scalar values', async () => {
    const calls = stubFetch();
    const { apiClient } = await import('./client');
    await apiClient.get('/search', { params: { q: 'a b&c=d' } });
    expect(only(calls).url).toContain('q=a%20b%26c%3Dd');
  });
});

describe('client.ts — authorization header', () => {
  it('does not attach an Authorization header when there is no session', async () => {
    const calls = stubFetch();
    const { apiClient } = await import('./client');
    await apiClient.get('/users/me');
    expect(headerValue(only(calls).init, 'authorization')).toBeNull();
  });
});

describe('client.ts — one account per request', () => {
  it('rejects a request instead of resending it once the account has changed', async () => {
    const accountIds = ['user-1', 'user-2'];
    const server = mockFetch({
      'POST /api/auth/refresh': () =>
        tokenResponse(stubAccessToken(accountIds.shift() ?? 'user-2')),
      'GET /api/users/me': { body: {} },
      'POST /api/cars': () => errorResponse(401, 'Expired.'),
    });
    vi.stubGlobal('fetch', server.fetch);
    vi.stubGlobal('location', { ...window.location, reload: vi.fn() });
    vi.stubEnv('VITE_API_URL', 'https://api.test/api');
    try {
      const { apiClient } = await import('./client');
      const { getIdentityClient } = await import('./identityClient');
      await getIdentityClient()?.initialize();

      await expect(apiClient.post('/cars', {})).rejects.toMatchObject({
        name: 'AccountChangedError',
      });
      expect(
        server.requests.filter(({ path }) => path === '/api/cars')
      ).toHaveLength(1);
    } finally {
      vi.unstubAllEnvs();
    }
  });
});

describe('client.ts — token rotation', () => {
  it('ignores an x-new-access-token header rather than storing it', async () => {
    stubFetch(
      new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: {
          'content-type': 'application/json',
          'x-new-access-token': 'rotated-token',
        },
      })
    );
    const { apiClient, getStoredToken } = await import('./client');
    await apiClient.get('/users/me');
    expect(getStoredToken()).toBeNull();
    expect(localStorage.getItem('access_token')).toBeNull();
  });
});

describe('client.ts — error contract', () => {
  it('rejects with an ApiError carrying the status and the envelope body', async () => {
    const envelope = {
      success: false,
      status: 404,
      message: 'Part not found',
      request_id: 'req-9',
      error_code: 'NOT_FOUND',
    };
    stubFetch(
      new Response(JSON.stringify(envelope), {
        status: 404,
        headers: { 'content-type': 'application/json' },
      })
    );
    const { apiClient, isApiErrorWithStatus } = await import('./client');

    const error: unknown = await apiClient
      .get('/parts/missing')
      .catch((caught: unknown) => caught);

    expect(isApiErrorWithStatus(error)).toBe(true);
    if (!isApiErrorWithStatus(error)) throw new Error('expected an ApiError');
    expect(error.status).toBe(404);
    expect(error.body).toEqual(envelope);
  });

  it('does not redirect on a 401', async () => {
    const { location } = window;
    stubFetch(new Response('{}', { status: 401 }));
    const { apiClient } = await import('./client');
    await expect(apiClient.get('/users/me')).rejects.toThrow();
    expect(window.location).toBe(location);
  });
});

describe('client.ts — request bodies', () => {
  it('sends a plain object as JSON', async () => {
    const calls = stubFetch();
    const { apiClient } = await import('./client');
    await apiClient.post('/parts', { name: 'Coilovers' });

    const { init } = only(calls);
    expect(headerValue(init, 'content-type')).toContain('application/json');
    expect(init.body).toBe(JSON.stringify({ name: 'Coilovers' }));
  });

  it('encodes a plain object as form-urlencoded when the caller asks for it', async () => {
    const calls = stubFetch();
    const { apiClient } = await import('./client');
    await apiClient.post(
      '/some-form-endpoint',
      { username: 'alice', password: 'p@ss word' },
      { headers: { 'Content-Type': 'application/x-www-form-urlencoded' } }
    );

    const { init } = only(calls);
    expect(init.body).toBeInstanceOf(URLSearchParams);
    expect(headerValue(init, 'content-type')).toBeNull();
    expect((init.body as URLSearchParams).toString()).toBe(
      'username=alice&password=p%40ss+word'
    );
  });

  it('passes FormData through without a Content-Type so the browser sets the boundary', async () => {
    const calls = stubFetch();
    const { apiClient } = await import('./client');
    const form = new FormData();
    form.append('file', new Blob(['bytes'], { type: 'image/png' }), 'car.png');

    await apiClient.post('/images', form, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });

    const { init } = only(calls);
    expect(init.body).toBeInstanceOf(FormData);
    expect(headerValue(init, 'content-type')).toBeNull();
  });

  it('forwards headers that are not content encoding directives', async () => {
    const calls = stubFetch();
    const { apiClient } = await import('./client');
    await apiClient.post(
      '/parts',
      { name: 'x' },
      { headers: { 'X-Trace': 'abc' } }
    );
    expect(headerValue(only(calls).init, 'x-trace')).toBe('abc');
  });
});

describe('client.ts — response shape', () => {
  it('resolves with the parsed body under data', async () => {
    stubFetch(
      new Response(JSON.stringify({ id: 5, name: 'Coilovers' }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      })
    );
    const { apiClient } = await import('./client');
    const response = await apiClient.get('/parts/5', {
      parse: z.object({ id: z.number(), name: z.string() }),
    });
    expect(response.data).toEqual({ id: 5, name: 'Coilovers' });
  });

  it('rejects a body its schema does not accept', async () => {
    stubFetch(
      new Response(JSON.stringify({ id: 'five' }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      })
    );
    const { apiClient } = await import('./client');
    const error: unknown = await apiClient
      .get('/parts/5', { parse: z.object({ id: z.number() }) })
      .then(
        () => null,
        (rejection: unknown) => rejection
      );
    expect(isResponseValidationError(error)).toBe(true);
  });

  it('validates the bodies of writes as well as reads', async () => {
    stubFetch(
      new Response(JSON.stringify({ count: 'many' }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      })
    );
    const { apiClient } = await import('./client');
    const error: unknown = await apiClient
      .post('/parts', { name: 'x' }, { parse: z.object({ count: z.number() }) })
      .then(
        () => null,
        (rejection: unknown) => rejection
      );
    expect(error).toBeInstanceOf(ApiResponseValidationError);
  });

  it('passes an unparsed body through as unknown', async () => {
    stubFetch(
      new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { 'content-type': 'application/json' },
      })
    );
    const { apiClient } = await import('./client');
    const response = await apiClient.delete('/parts/5');
    expect(response.data).toEqual({ ok: true });
  });
});

/** A fake identity provider whose refresh hands out the next token, or null. */
interface FakeAuth {
  getAccessToken: () => string | null;
  refresh: ReturnType<typeof vi.fn<() => Promise<string | null>>>;
}

/**
 * Mocks the identity client with a session holding `stale-token` whose refresh
 * resolves `refreshed`, and returns the fake so a case can count refreshes.
 */
function mockSession(refreshed: string | null): FakeAuth {
  let token: string | null = 'stale-token';
  const auth: FakeAuth = {
    getAccessToken: () => token,
    refresh: vi.fn(() => {
      token = refreshed;
      return Promise.resolve(refreshed);
    }),
  };
  vi.doMock('./identityClient', () => ({ getIdentityClient: () => auth }));
  return auth;
}

/**
 * Installs a fetch stub answering each call with the next response in turn,
 * repeating the last one once the list runs out.
 */
function stubFetchSequence(responses: (() => Response)[]): Captured[] {
  const calls: Captured[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn((input: string, init?: RequestInit) => {
      calls.push({ url: input, init: init ?? {} });
      const next = responses[Math.min(calls.length, responses.length) - 1];
      if (next === undefined) throw new Error('no response queued');
      return Promise.resolve(next());
    })
  );
  return calls;
}

const json = (status: number, body: unknown) => (): Response =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  });

describe('client.ts — authorizer denial', () => {
  afterEach(() => {
    vi.doUnmock('./identityClient');
  });

  it.each(['Forbidden', 'Unauthorized'])(
    'refreshes and retries once on an authorizer 403 {"message":"%s"}',
    async (message) => {
      const auth = mockSession('fresh-token');
      const calls = stubFetchSequence([
        json(403, { message }),
        json(200, { id: 1 }),
      ]);
      const { apiClient } = await import('./client');

      const response = await apiClient.get('/users/me', {
        parse: z.object({ id: z.number() }),
      });

      expect(response.data).toEqual({ id: 1 });
      expect(auth.refresh).toHaveBeenCalledTimes(1);
      expect(calls).toHaveLength(2);
      expect(headerValue(calls[0]?.init ?? {}, 'authorization')).toBe(
        'Bearer stale-token'
      );
      expect(headerValue(calls[1]?.init ?? {}, 'authorization')).toBe(
        'Bearer fresh-token'
      );
    }
  );

  it('does not refresh on an application 403 carrying the error envelope', async () => {
    const auth = mockSession('fresh-token');
    const envelope = {
      success: false,
      status: 403,
      message: 'Forbidden',
      request_id: 'req-1',
      error_code: 'FORBIDDEN',
    };
    const calls = stubFetchSequence([json(403, envelope)]);
    const { apiClient, isApiErrorWithStatus } = await import('./client');

    const error: unknown = await apiClient
      .get('/admin/users')
      .catch((caught: unknown) => caught);

    expect(isApiErrorWithStatus(error)).toBe(true);
    if (!isApiErrorWithStatus(error)) throw new Error('expected an ApiError');
    expect(error.status).toBe(403);
    expect(error.body).toEqual(envelope);
    expect(auth.refresh).not.toHaveBeenCalled();
    expect(calls).toHaveLength(1);
  });

  it('does not loop when the retried request is denied again', async () => {
    const auth = mockSession('fresh-token');
    const calls = stubFetchSequence([json(403, { message: 'Forbidden' })]);
    const { apiClient } = await import('./client');
    const { isGatewayDenial } = await import('@webbpulse/api-client');

    const error: unknown = await apiClient
      .get('/users/me')
      .catch((caught: unknown) => caught);

    expect(isGatewayDenial(error)).toBe(true);
    if (!isGatewayDenial(error)) throw new Error('expected a gateway denial');
    expect(error.status).toBe(401);
    expect(error.gatewayStatus).toBe(403);
    expect(auth.refresh).toHaveBeenCalledTimes(1);
    expect(calls).toHaveLength(2);
  });

  it('does not replay when the refresh finds no session', async () => {
    const auth = mockSession(null);
    const calls = stubFetchSequence([json(403, { message: 'Forbidden' })]);
    const { apiClient } = await import('./client');

    await expect(apiClient.get('/users/me')).rejects.toThrow();

    expect(auth.refresh).toHaveBeenCalledTimes(1);
    expect(calls).toHaveLength(1);
  });
});
