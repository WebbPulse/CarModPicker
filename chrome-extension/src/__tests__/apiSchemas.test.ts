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
  categorySchema,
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

/** An object schema as `api-contract.json` records it. */
interface ContractSchema {
  properties: Record<string, unknown>;
  required: string[];
}

/** The generated contract document. */
const CONTRACT: unknown = JSON.parse(
  readFileSync(new URL('../../api-contract.json', import.meta.url), 'utf8')
);

/**
 * Walk nested keys of an untyped JSON value.
 * @param root - The value to start from.
 * @param keys - The keys to follow, outermost first.
 * @returns The value found, or undefined when a key is missing.
 */
function dig(root: unknown, keys: readonly string[]): unknown {
  return keys.reduce<unknown>(
    (node, key) => (isRecord(node) ? node[key] : undefined),
    root
  );
}

/**
 * Follow a schema's `$ref` into the contract's component schemas.
 * @param schema - A schema that may be a reference.
 * @returns The referenced schema, or the schema itself when it is inline.
 */
function deref(schema: unknown): unknown {
  const ref = dig(schema, ['$ref']);
  return typeof ref === 'string'
    ? dig(CONTRACT, ref.replace('#/', '').split('/'))
    : schema;
}

/**
 * Read an object schema from the 200 response the contract records for a route.
 * @param method - The HTTP method.
 * @param path - The route path, as the contract spells it.
 * @param at - The keys from the response schema to the object schema.
 * @returns The object's properties and required fields.
 */
function contractResponse(
  method: string,
  path: string,
  at: readonly string[]
): ContractSchema {
  const endpoints = dig(CONTRACT, ['endpoints']);
  const list: unknown[] = Array.isArray(endpoints) ? endpoints : [];
  const endpoint = list.find(
    (e) => isRecord(e) && e['method'] === method && e['path'] === path
  );
  const response = dig(endpoint, ['responses', '200', 'schema']);
  const schema = deref(dig(response, at));
  const properties = dig(schema, ['properties']);
  const required = dig(schema, ['required']);
  if (!isRecord(properties)) {
    throw new Error(
      `api-contract.json has no object schema for ${[path, ...at].join(' ')}`
    );
  }
  return {
    properties,
    required: Array.isArray(required)
      ? required.filter((r): r is string => typeof r === 'string')
      : [],
  };
}

/** Where a route's response holds the object a schema reads. */
const BODY: readonly string[] = [];
const LIST_ITEM: readonly string[] = ['items'];
const PAGE_ITEM: readonly string[] = ['properties', 'items', 'items'];
const NESTED_RETAILER: readonly string[] = ['properties', 'retailer'];

const CONTRACT_ROUTES: ReadonlyArray<
  [string, string, readonly string[], z.ZodObject<z.ZodRawShape>]
> = [
  ['GET', '/api/users/me', BODY, userSchema],
  ['GET', '/api/categories', LIST_ITEM, categorySchema],
  ['GET', '/api/retailers', LIST_ITEM, retailerSchema],
  ['POST', '/api/retailers/get-or-create', BODY, retailerSchema],
  ['GET', '/api/part-manufacturers', LIST_ITEM, partManufacturerSchema],
  ['POST', '/api/part-manufacturers', BODY, partManufacturerSchema],
  ['GET', '/api/parts/{entity_id}', BODY, partReadSchema],
  [
    'GET',
    '/api/parts/find-by-part-manufacturer-and-part-number',
    BODY,
    partReadSchema,
  ],
  ['POST', '/api/parts/{part_id}/append-images', BODY, partReadSchema],
  ['POST', '/api/parts', BODY, partReadSchema],
  ['POST', '/api/parts/{part_id}/listings', BODY, partListingSchema],
  ['POST', '/api/parts/{part_id}/listings', NESTED_RETAILER, retailerSchema],
  ['GET', '/api/car-generations', BODY, cursorPageSchema(carSchema)],
  ['GET', '/api/car-generations', PAGE_ITEM, carSchema],
  ['POST', '/api/crawled-pages/scrape', BODY, scrapeResponseSchema],
];

describe('schemas against api-contract.json', () => {
  it.each(CONTRACT_ROUTES)(
    '%s %s %j reads only fields the contract declares',
    (method, path, at, schema) => {
      const { properties } = contractResponse(method, path, at);
      const undeclared = Object.keys(schema.shape).filter(
        (key) => !(key in properties)
      );
      expect(undeclared).toEqual([]);
    }
  );

  it.each(CONTRACT_ROUTES)(
    '%s %s %j requires only fields the contract requires',
    (method, path, at, schema) => {
      const { required } = contractResponse(method, path, at);
      const overRequired = Object.entries(schema.shape)
        .filter(([, field]) => !z.safeParse(field, undefined).success)
        .map(([key]) => key)
        .filter((key) => !required.includes(key));
      expect(overRequired).toEqual([]);
    }
  );
});
