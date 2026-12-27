/**
 * API response bodies are untrusted input, so the background worker checks
 * each one against a schema before a caller sees it as typed data, and each
 * schema reads only fields the backend's generated contract promises.
 */

import { readFileSync } from 'node:fs';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { z } from 'zod';

import {
  UNEXPECTED_RESPONSE_ERROR,
  cursorPageSchema,
  carSchema,
  parseApiBody,
  partListingSchema,
  partManufacturerSchema,
  partReadSchema,
  retailerSchema,
  scrapeResponseSchema,
  userSchema,
} from '../utils/apiSchemas';
import { isRecord } from '../utils/guards';

type Listener = (
  request: Record<string, unknown>,
  sender: unknown,
  sendResponse: (response: unknown) => void
) => boolean | undefined;

const VALID_USER = {
  id: '11111111-1111-1111-1111-111111111111',
  username: 'driver',
  email: 'driver@example.test',
  email_verified: true,
  disabled: false,
  is_superuser: false,
  is_admin: false,
  subscription_tier: 'free',
  subscription_status: 'active',
  oauth_accounts: [],
};

const listeners: Listener[] = [];

/**
 * A minimal chrome.storage area backed by a plain object.
 * @param store - The object the area reads.
 * @returns The storage area.
 */
function area(store: Record<string, unknown>) {
  return {
    get: (keys: string[]) => {
      const out: Record<string, unknown> = {};
      for (const k of keys) if (k in store) out[k] = store[k];
      return Promise.resolve(out);
    },
    set: () => Promise.resolve(),
    remove: () => Promise.resolve(),
  };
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
      sync: area({ apiUrl: 'https://api.example.test/api' }),
      local: area({ authToken: 'test-token' }),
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
 * Answer every fetch with one JSON body.
 * @param body - The body to answer with.
 * @param status - The HTTP status to answer with.
 */
function answerWith(body: unknown, status = 200): void {
  globalThis.fetch = vi.fn<typeof fetch>(() =>
    Promise.resolve(
      new Response(JSON.stringify(body), {
        status,
        headers: { 'Content-Type': 'application/json' },
      })
    )
  );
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

describe('parseApiBody', () => {
  it('hands back a body that matches its schema as data', () => {
    expect(parseApiBody(userSchema, VALID_USER)).toEqual({
      success: true,
      data: {
        id: VALID_USER.id,
        username: 'driver',
        email: 'driver@example.test',
        email_verified: true,
        disabled: false,
        is_superuser: false,
        is_admin: false,
        subscription_tier: 'free',
        subscription_status: 'active',
      },
    });
  });

  it('fills a field the backend defaults when the body leaves it out', () => {
    const result = parseApiBody(cursorPageSchema(carSchema), { items: [] });
    expect(result).toEqual({
      success: true,
      data: { items: [], has_next: false },
    });
  });

  it('fails a body with a mistyped field instead of passing it on', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    expect(
      parseApiBody(userSchema, { ...VALID_USER, is_admin: 'yes' })
    ).toEqual({ success: false, error: UNEXPECTED_RESPONSE_ERROR });
    warn.mockRestore();
  });

  it('fails a body that is not an object at all', () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    expect(parseApiBody(partReadSchema, ['not', 'a', 'part'])).toEqual({
      success: false,
      error: UNEXPECTED_RESPONSE_ERROR,
    });
    warn.mockRestore();
  });
});

describe('background API requests', () => {
  beforeEach(async () => {
    listeners.length = 0;
    vi.resetModules();
    installChromeMock();
    await import('../background');
  });

  it('answers with the user when /users/me sends a valid body', async () => {
    answerWith(VALID_USER);
    const res = await send({ action: 'getCurrentUser' });
    expect(res).toMatchObject({
      success: true,
      data: { id: VALID_USER.id, username: 'driver' },
    });
  });

  it('answers with a failure when /users/me sends a malformed body', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    answerWith({ id: VALID_USER.id });
    const res = await send({ action: 'getCurrentUser' });
    expect(res).toEqual({ success: false, error: UNEXPECTED_RESPONSE_ERROR });
    warn.mockRestore();
  });

  it('answers with a failure when a cursor page holds a malformed item', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined);
    answerWith({
      items: [{ id: 'gen-1' }],
      next_cursor: null,
      has_next: false,
    });
    const res = await send({ action: 'getCars', limit: 10 });
    expect(res).toEqual({ success: false, error: UNEXPECTED_RESPONSE_ERROR });
    warn.mockRestore();
  });

  it('still reports the API error message on a non-2xx answer', async () => {
    answerWith({ success: false, status: 404, message: 'Part not found' }, 404);
    const res = await send({ action: 'getPart', partId: 'missing' });
    expect(res).toEqual({
      success: false,
      error: 'Part not found',
      status: 404,
    });
  });
});

/** A 2xx response schema as `api-contract.json` records it. */
interface ContractSchema {
  properties: Record<string, unknown>;
  required: string[];
}

/**
 * Read the 2xx response schema the contract records for one route.
 * @param method - The HTTP method.
 * @param path - The route path, as the contract spells it.
 * @returns The route's response properties and required fields.
 */
function contractResponse(method: string, path: string): ContractSchema {
  const raw: unknown = JSON.parse(
    readFileSync(new URL('../../api-contract.json', import.meta.url), 'utf8')
  );
  const endpoints = isRecord(raw) ? raw['endpoints'] : undefined;
  const list: unknown[] = Array.isArray(endpoints) ? endpoints : [];
  const endpoint = list.find(
    (e) => isRecord(e) && e['method'] === method && e['path'] === path
  );
  const responses = isRecord(endpoint) ? endpoint['responses'] : undefined;
  const ok = isRecord(responses) ? responses['200'] : undefined;
  const schema = isRecord(ok) ? ok['schema'] : undefined;
  const properties = isRecord(schema) ? schema['properties'] : undefined;
  const required = isRecord(schema) ? schema['required'] : undefined;
  if (!isRecord(properties)) {
    throw new Error(`api-contract.json has no object schema for ${path}`);
  }
  return {
    properties,
    required: Array.isArray(required)
      ? required.filter((r): r is string => typeof r === 'string')
      : [],
  };
}

const CONTRACT_ROUTES: ReadonlyArray<
  [string, string, z.ZodObject<z.ZodRawShape>]
> = [
  ['GET', '/api/users/me', userSchema],
  ['POST', '/api/retailers/get-or-create', retailerSchema],
  ['POST', '/api/part-manufacturers', partManufacturerSchema],
  ['GET', '/api/parts/{entity_id}', partReadSchema],
  [
    'GET',
    '/api/parts/find-by-part-manufacturer-and-part-number',
    partReadSchema,
  ],
  ['POST', '/api/parts/{part_id}/append-images', partReadSchema],
  ['POST', '/api/parts', partReadSchema],
  ['POST', '/api/parts/{part_id}/listings', partListingSchema],
  ['GET', '/api/car-generations', cursorPageSchema(carSchema)],
  ['POST', '/api/crawled-pages/scrape', scrapeResponseSchema],
];

describe('schemas against api-contract.json', () => {
  it.each(CONTRACT_ROUTES)(
    '%s %s reads only fields the contract declares',
    (method, path, schema) => {
      const { properties } = contractResponse(method, path);
      const undeclared = Object.keys(schema.shape).filter(
        (key) => !(key in properties)
      );
      expect(undeclared).toEqual([]);
    }
  );

  it.each(CONTRACT_ROUTES)(
    '%s %s requires only fields the contract requires',
    (method, path, schema) => {
      const { required } = contractResponse(method, path);
      const overRequired = Object.entries(schema.shape)
        .filter(([, field]) => !z.safeParse(field, undefined).success)
        .map(([key]) => key)
        .filter((key) => !required.includes(key));
      expect(overRequired).toEqual([]);
    }
  );
});
