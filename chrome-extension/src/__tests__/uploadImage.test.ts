/**
 * The extension asks the server to fetch a scraped image rather than reading
 * the bytes itself, because a service worker fetch to a retailer CDN is an
 * ordinary cross origin request that most of those CDNs refuse.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import { isRecord, readString } from '../utils/guards';

type Listener = (
  request: Record<string, unknown>,
  sender: unknown,
  sendResponse: (response: unknown) => void
) => boolean | undefined;

const listeners: Listener[] = [];
const syncStore: Record<string, unknown> = {
  apiUrl: 'https://api.example.test/api',
};
const localStore: Record<string, unknown> = {
  authToken: 'test-token',
};

interface StorageArea {
  get: (keys: string[] | string) => Promise<Record<string, unknown>>;
  set: (items: Record<string, unknown>) => Promise<void>;
  remove: (keys: string[] | string) => Promise<void>;
}

/**
 * A minimal chrome.storage area backed by a plain object.
 * @param store - The object the area reads and writes.
 * @returns The storage area.
 */
function area(store: Record<string, unknown>): StorageArea {
  return {
    get: (keys) => {
      const wanted = Array.isArray(keys) ? keys : [keys];
      const out: Record<string, unknown> = {};
      for (const k of wanted) if (k in store) out[k] = store[k];
      return Promise.resolve(out);
    },
    set: (items) => {
      Object.assign(store, items);
      return Promise.resolve();
    },
    remove: (keys) => {
      for (const k of Array.isArray(keys) ? keys : [keys]) delete store[k];
      return Promise.resolve();
    },
  };
}

/**
 * The URL a fetch call was made to.
 * @param input - The first argument passed to fetch.
 * @returns The URL as a string.
 */
function urlOf(input: RequestInfo | URL): string {
  if (typeof input === 'string') return input;
  if (input instanceof URL) return input.href;
  return input.url;
}

/**
 * A fetch stub that answers each call with a synchronous handler.
 * @param handler - Builds the response for one call, or throws to fail it.
 * @returns A mock usable as `globalThis.fetch`.
 */
function fakeFetch(
  handler: (url: string, init: RequestInit | undefined) => Response
): typeof fetch {
  return vi.fn<typeof fetch>((input, init) => {
    try {
      return Promise.resolve(handler(urlOf(input), init));
    } catch (error) {
      return Promise.reject(
        error instanceof Error ? error : new Error(String(error))
      );
    }
  });
}

/**
 * Parse the JSON body a fetch call sent.
 * @param init - The second argument passed to fetch.
 * @returns The parsed body, or undefined when the body was not a string.
 */
function jsonBody(init: RequestInit | undefined): unknown {
  const body = init?.body;
  return typeof body === 'string' ? (JSON.parse(body) as unknown) : undefined;
}

/** Install the chrome API surface background.ts touches at import time. */
function installChromeMock(): void {
  vi.stubGlobal('chrome', {
    runtime: {
      onMessage: { addListener: (fn: Listener) => listeners.push(fn) },
      onMessageExternal: { addListener: () => undefined },
      onInstalled: { addListener: () => undefined },
      id: 'test-extension-id',
      getURL: (p: string) => `chrome-extension://test-extension-id/${p}`,
      lastError: undefined,
    },
    storage: {
      sync: area(syncStore),
      local: area(localStore),
    },
    tabs: {
      create: () => Promise.resolve({ id: 1 }),
      remove: () => Promise.resolve(),
      onRemoved: { addListener: () => undefined },
    },
    action: { setBadgeText: () => Promise.resolve() },
  });
}

/**
 * Send one message through the worker's listener and await its response.
 * @param request - The message to send.
 * @returns The worker's response.
 */
function send(request: Record<string, unknown>): Promise<unknown> {
  return new Promise((resolve) => {
    for (const fn of listeners) fn(request, {}, resolve);
  });
}

describe('uploadImage', () => {
  beforeEach(async () => {
    listeners.length = 0;
    vi.resetModules();
    installChromeMock();
    await import('../background');
  });

  it('asks the server to fetch the image instead of reading the bytes', async () => {
    const calls: Array<{ url: string; init: RequestInit | undefined }> = [];
    globalThis.fetch = fakeFetch((url, init) => {
      calls.push({ url, init });
      if (url.includes('/images/by-source-url')) {
        return new Response(
          JSON.stringify({
            success: false,
            status: 404,
            message: 'not cached',
            request_id: 'test-request-id',
            error_code: 'NOT_FOUND',
          }),
          {
            status: 404,
            headers: { 'Content-Type': 'application/json' },
          }
        );
      }
      return new Response(JSON.stringify({ file_key: 'part/abc/img.jpg' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });

    const res = await send({
      action: 'uploadImage',
      imageUrl: 'https://cdn.retailer.test/a.jpg?width=400',
      partId: '11111111-1111-1111-1111-111111111111',
    });

    expect(res).toEqual({
      success: true,
      data: { fileKey: 'part/abc/img.jpg' },
    });

    const fetchFromUrl = calls.find((c) =>
      c.url.includes('/images/fetch-from-url')
    );
    expect(fetchFromUrl).toBeDefined();
    expect(fetchFromUrl?.init?.method).toBe('POST');

    const body = jsonBody(fetchFromUrl?.init);
    expect(readString(body, 'entity_type')).toBe('part');
    expect(readString(body, 'entity_id')).toBe(
      '11111111-1111-1111-1111-111111111111'
    );
    expect(readString(body, 'source_url')).toBe(
      'https://cdn.retailer.test/a.jpg'
    );

    const retailerHit = calls.find(
      (c) => new URL(c.url).host === 'cdn.retailer.test'
    );
    expect(retailerHit).toBeUndefined();
  });

  it('returns the cached file key without asking the server to fetch', async () => {
    const calls: string[] = [];
    globalThis.fetch = fakeFetch((url) => {
      calls.push(url);
      if (url.includes('/images/by-source-url')) {
        return new Response(
          JSON.stringify({ file_key: 'part/cached/img.jpg' }),
          {
            status: 200,
            headers: { 'Content-Type': 'application/json' },
          }
        );
      }
      throw new Error('unexpected request');
    });

    const res = await send({
      action: 'uploadImage',
      imageUrl: 'https://cdn.retailer.test/b.jpg',
    });

    expect(res).toEqual({
      success: true,
      data: { fileKey: 'part/cached/img.jpg' },
    });
    expect(calls.some((u) => u.includes('/images/fetch-from-url'))).toBe(false);
  });

  it('surfaces a server side rejection as a failed response', async () => {
    globalThis.fetch = fakeFetch((url) => {
      if (url.includes('/images/by-source-url')) {
        return new Response(
          JSON.stringify({
            success: false,
            status: 404,
            message: 'not cached',
            request_id: 'test-request-id',
            error_code: 'NOT_FOUND',
          }),
          { status: 404 }
        );
      }
      return new Response(
        JSON.stringify({
          message: 'Image URL resolves to a disallowed address',
        }),
        { status: 400, headers: { 'Content-Type': 'application/json' } }
      );
    });

    const res = await send({
      action: 'uploadImage',
      imageUrl: 'https://internal.retailer.test/c.jpg',
    });

    expect(isRecord(res) && res['success']).toBe(false);
  });

  it('omits entity_id when no part id is given', async () => {
    let body: unknown = null;
    globalThis.fetch = fakeFetch((url, init) => {
      if (url.includes('/images/by-source-url')) {
        return new Response(
          JSON.stringify({
            success: false,
            status: 404,
            message: 'not cached',
            request_id: 'test-request-id',
            error_code: 'NOT_FOUND',
          }),
          { status: 404 }
        );
      }
      body = jsonBody(init);
      return new Response(JSON.stringify({ file_key: 'part/x/img.jpg' }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });

    await send({
      action: 'uploadImage',
      imageUrl: 'https://cdn.retailer.test/d.jpg',
    });

    expect(isRecord(body)).toBe(true);
    expect(isRecord(body) && 'entity_id' in body).toBe(false);
  });
});
