import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  settleCanonicalRedirect,
  stripRedirectMarker,
  undoQueryReencoding,
} from './canonicalRedirect';

describe('stripRedirectMarker', () => {
  it.each([
    ['?from_www=1', ''],
    ['?a=b%20c&from_www=1', '?a=b%20c'],
    ['?from_www=1&a=1', '?a=1'],
    ['?a=x%2By&a=%26&from_www=1', '?a=x%2By&a=%26'],
    ['?from_www=1&from_www=1', ''],
    ['?from_www=1&a=b%20c&from_www=1', '?a=b%20c'],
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

/**
 * Re-encodes a URL's query the way the old apex to www redirect did.
 *
 * @param url - A path with an encoded query of `key=value` segments.
 * @returns The same path with every key and value encoded once more.
 */
function reencodeQuery(url: string): string {
  const [path = '', query = ''] = url.split('?');
  const segments = query
    .split('&')
    .map((segment) => segment.split('=').map(encodeURIComponent).join('='));
  return `${path}?${segments.join('&')}`;
}

const HANDOFF_URL =
  '/auth/extension-handoff?redirect_uri=https%3A%2F%2Fabc.chromiumapp.org%2F&state=s-1_x&code_challenge=c';
const RETURN_TO_URL = `/login?returnTo=${encodeURIComponent(HANDOFF_URL)}`;

describe('undoQueryReencoding', () => {
  it.each([
    ['?q=a%2520b', '?q=a%20b'],
    ['?q=a%252fb', '?q=a%2fb'],
    ['?a%255B%255D=1&b=', '?a%5B%5D=1&b='],
    ['?q=100%252525', '?q=100%2525'],
  ])('decodes %s once', (query, expected) => {
    expect(undoQueryReencoding(query)).toBe(expected);
  });

  it.each([
    '',
    '?a=1&b=two',
    '?q=a%20b',
    '?q=100%25',
    '?q=50%25+off',
    '?a=%2520&b=%2F',
    '?returnTo=/parts%253Fq',
    '?returnTo=%2Fparts%3Fq%3Da%2520b',
    '?flag&q=a%2520b',
  ])('leaves "%s" unchanged', (query) => {
    expect(undoQueryReencoding(query)).toBe(query);
  });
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

  it.each([
    ['one marker', 'from_www=1'],
    ['two markers', 'from_www=1&from_www=1'],
  ])('recovers re-encoded sign-in links with %s', (_label, markers) => {
    for (const url of [HANDOFF_URL, RETURN_TO_URL]) {
      fetchMock.mockClear();
      window.history.replaceState(
        null,
        '',
        `${reencodeQuery(url)}&${markers}#frag`
      );
      settleCanonicalRedirect();
      const { pathname, search, hash } = window.location;
      expect(`${pathname}${search}${hash}`).toBe(`${url}#frag`);
      expect(refreshed()).toEqual([`${origin}${url}`, `${origin}/`]);
    }
  });

  it('restores the parameters the sign-in pages read', () => {
    window.history.replaceState(
      null,
      '',
      `${reencodeQuery(RETURN_TO_URL)}&from_www=1`
    );
    settleCanonicalRedirect();
    const returnTo = new URLSearchParams(window.location.search).get(
      'returnTo'
    );
    expect(returnTo).toBe(HANDOFF_URL);
    expect(
      new URL(returnTo ?? '', origin).searchParams.get('redirect_uri')
    ).toBe('https://abc.chromiumapp.org/');
  });

  it('keeps link tokens the inline script took out of the address there', () => {
    const query = '?status=success&session_id=a%2520b';
    window.history.replaceState(
      { usr: { linkQuery: `${query}&from_www=1`, linkHash: '#token=t' } },
      '',
      '/checkout?status=success&from_www=1'
    );
    settleCanonicalRedirect();
    expect(window.location.search).toBe('?status=success');
    expect(window.history.state).toEqual({
      usr: {
        linkQuery: '?status=success&session_id=a%20b',
        linkHash: '#token=t',
      },
    });
    expect(refreshed()).toEqual([
      `${origin}/checkout?status=success&session_id=a%20b`,
      `${origin}/`,
    ]);
  });

  it('leaves a re-encoded query alone without the marker', () => {
    const url = reencodeQuery(HANDOFF_URL);
    window.history.replaceState(null, '', url);
    settleCanonicalRedirect();
    expect(`${window.location.pathname}${window.location.search}`).toBe(url);
    expect(fetchMock).not.toHaveBeenCalled();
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
