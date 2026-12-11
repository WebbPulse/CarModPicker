import { describe, expect, it } from 'vitest';

import {
  identityTokenRequest,
  parsePendingIdentityAuth,
  startIdentityHandoff,
} from '../utils/identityHandoff';

const EXTENSION_ID = 'dbglgmnnfandmnacdpibkfggkadjikkg';
const REDIRECT_URI = `chrome-extension://${EXTENSION_ID}/auth-callback.html`;
const ORIGIN = 'https://staging.carmodpicker.com';

/**
 * The base64url SHA-256 of a verifier, the S256 challenge it must match.
 * @param verifier - The PKCE verifier.
 * @returns The challenge.
 */
async function s256(verifier: string): Promise<string> {
  const digest = await crypto.subtle.digest(
    'SHA-256',
    new TextEncoder().encode(verifier)
  );
  return btoa(String.fromCharCode(...new Uint8Array(digest)))
    .replace(/\+/g, '-')
    .replace(/\//g, '_')
    .replace(/=+$/, '');
}

describe('startIdentityHandoff', () => {
  it('launches the handoff page with the challenge and keeps the verifier', async () => {
    const { authUrl, pending } = await startIdentityHandoff(
      ORIGIN,
      REDIRECT_URI,
      EXTENSION_ID,
      'nonce-1',
      1234
    );

    const url = new URL(authUrl);
    expect(`${url.origin}${url.pathname}`).toBe(
      `${ORIGIN}/auth/extension-handoff`
    );
    expect(url.searchParams.get('redirect_uri')).toBe(REDIRECT_URI);
    expect(url.searchParams.get('state')).toBe('nonce-1');
    expect(url.searchParams.get('code_challenge')).toBe(
      await s256(pending.verifier)
    );
    expect(authUrl).not.toContain(pending.verifier);
    expect(pending).toEqual({
      state: 'nonce-1',
      verifier: pending.verifier,
      redirectUri: REDIRECT_URI,
      createdAt: 1234,
    });
  });

  it('uses a fresh verifier for every attempt', async () => {
    const first = await startIdentityHandoff(
      ORIGIN,
      REDIRECT_URI,
      EXTENSION_ID,
      'a',
      0
    );
    const second = await startIdentityHandoff(
      ORIGIN,
      REDIRECT_URI,
      EXTENSION_ID,
      'a',
      0
    );
    expect(first.pending.verifier).not.toBe(second.pending.verifier);
  });

  it('refuses a redirect URI that belongs to another extension', async () => {
    await expect(
      startIdentityHandoff(
        ORIGIN,
        'chrome-extension://aaaabbbbccccddddeeeeffffgggghhhh/auth-callback.html',
        EXTENSION_ID,
        'nonce',
        0
      )
    ).rejects.toThrow(/allowlist/);
  });
});

describe('identityTokenRequest', () => {
  it('binds the code to the verifier and redirect URI of its attempt', () => {
    expect(
      identityTokenRequest('the-code', {
        state: 's',
        verifier: 'the-verifier',
        redirectUri: REDIRECT_URI,
        createdAt: 0,
      })
    ).toEqual({
      code: 'the-code',
      code_verifier: 'the-verifier',
      redirect_uri: REDIRECT_URI,
    });
  });
});

describe('parsePendingIdentityAuth', () => {
  const stored = {
    state: 's',
    verifier: 'v',
    redirectUri: REDIRECT_URI,
    createdAt: 5,
  };

  it('reads a complete pending sign in, with or without its tab', () => {
    expect(parsePendingIdentityAuth(stored)).toEqual(stored);
    expect(parsePendingIdentityAuth({ ...stored, tabId: 7 })).toEqual({
      ...stored,
      tabId: 7,
    });
  });

  it('drops one stored before the handoff carried a verifier', () => {
    expect(parsePendingIdentityAuth({ state: 's', createdAt: 5 })).toBeNull();
    expect(parsePendingIdentityAuth({ ...stored, verifier: '' })).toBeNull();
    expect(parsePendingIdentityAuth(null)).toBeNull();
  });
});
