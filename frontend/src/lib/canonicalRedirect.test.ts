import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  settleCanonicalRedirect,
  stripRedirectMarker,
} from './canonicalRedirect';

describe('stripRedirectMarker', () => {
  it.each([
    ['?from_www=1', ''],
    ['?a=b%20c&from_www=1', '?a=b%20c'],
    ['?from_www=1&a=1', '?a=1'],
    ['?a=x%2By&a=%26&from_www=1', '?a=x%2By&a=%26'],
  ])('strips the marker from %s', (search, expected) => {
    expect(stripRedirectMarker(search)).toBe(expected);
  });

  it.each(['', '?a=1', '?from_www=2', '?next=from_www%3D1'])(
    'reports no marker in "%s"',
    (search) => {
      expect(stripRedirectMarker(search)).toBeNull();
    }
  );
});

describe('settleCanonicalRedirect', () => {
  const fetchMock = vi.fn<typeof fetch>();
  const { origin } = window.location;

  beforeEach(() => {
    fetchMock.mockReset().mockResolvedValue(new Response('ok'));
    vi.stubGlobal('fetch', fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    window.history.replaceState(null, '', '/');
  });

  /** The URLs refreshed past the browser cache, in order. */
  const refreshed = (): unknown[] =>
    fetchMock.mock.calls
      .filter(([, init]) => init?.cache === 'reload')
      .map(([url]) => url);

  it('leaves an unmarked address alone', () => {
    window.history.replaceState(null, '', '/parts?q=a%20b#top');
    settleCanonicalRedirect();
    expect(window.location.search).toBe('?q=a%20b');
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([
    '/auth/extension-handoff?redirect_uri=https%3A%2F%2Fabc.chromiumapp.org%2F&state=s%2B1&code_challenge=c',
    '/verify-email/confirm?token=a%2Bb%3D%3D',
    '/reset-password?token=a.b-c_d',
    '/login?returnTo=%2Fauth%2Fextension-handoff%3Fstate%3Dx',
  ])('restores %s exactly and refreshes it', (url) => {
    window.history.replaceState(null, '', `${url}&from_www=1#frag`);
    settleCanonicalRedirect();
    const { pathname, search, hash } = window.location;
    expect(`${pathname}${search}${hash}`).toBe(`${url}#frag`);
    expect(refreshed()).toEqual([`${origin}${url}`, `${origin}/`]);
  });

  it('keeps a path that looks like another host on this origin', () => {
    window.history.replaceState(
      null,
      '',
      `${origin}//example.com/x?token=t&from_www=1`
    );
    settleCanonicalRedirect();
    expect(window.location.href).toBe(`${origin}//example.com/x?token=t`);
    expect(refreshed()).toEqual([
      `${origin}//example.com/x?token=t`,
      `${origin}/`,
    ]);
  });

  it('refreshes the homepage once', () => {
    window.history.replaceState(null, '', '/?from_www=1');
    settleCanonicalRedirect();
    expect(refreshed()).toEqual([`${origin}/`]);
  });

  it('survives a failed refresh', async () => {
    fetchMock.mockRejectedValue(new TypeError('offline'));
    window.history.replaceState(null, '', '/parts?from_www=1');
    settleCanonicalRedirect();
    await Promise.resolve();
    expect(window.location.search).toBe('');
  });
});
