/**
 * Tests the link token stash, by running the inline script index.html ships
 * against the readers the pages use.
 */

import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { renderHook } from '@testing-library/react';
import { BrowserRouter } from 'react-router-dom';
import { afterEach, describe, expect, it } from 'vitest';

import {
  LINK_TOKEN_PARAMS,
  LINK_TOKEN_PATHS,
  mayHoldLinkToken,
  normalizePath,
  openedLinkUrl,
  stashedLinkHash,
  stashedLinkQuery,
  useLinkHash,
  useLinkSearch,
  withoutLinkTokens,
} from './linkQuery';

const INDEX_HTML = readFileSync(resolve('index.html'), 'utf8');
const CLOUDFRONT = readFileSync(resolve('../terraform/cloudfront.tf'), 'utf8');

/** Every inline script of the page, in document order. */
const INLINE_SCRIPTS = [
  ...INDEX_HTML.matchAll(/<script>([\s\S]*?)<\/script>/g),
].map((match) => match[1] ?? '');

/**
 * Opens an address and runs the page's first inline script on it.
 *
 * @param url - The address to open.
 */
function open(url: string): void {
  window.history.replaceState(null, '', url);
  const script = document.createElement('script');
  script.textContent = INLINE_SCRIPTS[0] ?? '';
  document.head.append(script);
  script.remove();
}

/** The path, query and fragment in the address bar. */
const address = (): string =>
  `${window.location.pathname}${window.location.search}${window.location.hash}`;

afterEach(() => {
  window.history.replaceState(null, '', '/');
});

describe('the inline script', () => {
  it('is the first script or resource of the page', () => {
    const first = /<(script|link|style)[^>]*>/.exec(INDEX_HTML)?.[0];
    expect(first).toBe('<script>');
    expect(INLINE_SCRIPTS[0]).toContain('linkQuery');
  });

  it('is allowed by hash in the CloudFront policy, as every inline script', () => {
    expect(INLINE_SCRIPTS).toHaveLength(2);
    for (const script of INLINE_SCRIPTS) {
      const hash = createHash('sha256').update(script).digest('base64');
      expect(CLOUDFRONT).toContain(`"'sha256-${hash}'"`);
    }
  });

  it.each(
    LINK_TOKEN_PATHS.flatMap((path) =>
      LINK_TOKEN_PARAMS.map((param) => [path, param] as const)
    )
  )('takes the parameter out on %s?%s=', (path, param) => {
    open(`${path}?a=1&${param}=x%2By#frag`);
    expect(address()).toBe(`${path}?a=1#frag`);
    expect(stashedLinkQuery()).toBe(`?a=1&${param}=x%2By`);
    expect(openedLinkUrl()).toBe(
      `${window.location.origin}${path}?a=1&${param}=x%2By`
    );
  });

  it.each([
    ['#token=x%2By', ''],
    ['#a=1&token=x%2By&b=2', '#a=1&b=2'],
  ])('takes the token out of the fragment %s', (hash, kept) => {
    open(`/alerts/unsubscribe?a=1${hash}`);
    expect(address()).toBe(`/alerts/unsubscribe?a=1${kept}`);
    expect(stashedLinkHash()).toBe(hash);
    expect(stashedLinkQuery()).toBe('?a=1');
  });

  it('keeps the stash when the page is loaded again', () => {
    open('/alerts/unsubscribe#token=t');
    const script = document.createElement('script');
    script.textContent = INLINE_SCRIPTS[0] ?? '';
    document.head.append(script);
    script.remove();
    expect(address()).toBe('/alerts/unsubscribe');
    expect(stashedLinkHash()).toBe('#token=t');
  });

  it.each(['/reset-password/', '/Reset-Password'])(
    'covers the other spelling %s',
    (path) => {
      open(`${path}?token=t`);
      expect(address()).toBe(path);
      expect(stashedLinkQuery()).toBe('?token=t');
    }
  );

  it.each([
    '/parts?state=used',
    '/parts#token=t',
    '/verify-email',
    '/alerts/unsubscribe#top',
    '/checkout?status=cancelled',
  ])('leaves %s alone', (url) => {
    open(url);
    expect(address()).toBe(url);
    expect(stashedLinkQuery()).toBeNull();
  });
});

describe('useLinkSearch', () => {
  it('returns the original query after the token left the address', () => {
    open('/verify-email?token=t');
    const { result } = renderHook(() => useLinkSearch(), {
      wrapper: BrowserRouter,
    });
    expect(window.location.search).toBe('');
    expect(result.current).toBe('?token=t');
  });

  it('falls back to the address when nothing was taken out', () => {
    window.history.replaceState(null, '', '/verify-email?token=t');
    const { result } = renderHook(() => useLinkSearch(), {
      wrapper: BrowserRouter,
    });
    expect(result.current).toBe('?token=t');
  });
});

describe('useLinkHash', () => {
  it('returns the original fragment after the token left the address', () => {
    open('/alerts/unsubscribe#token=t');
    const { result } = renderHook(() => useLinkHash(), {
      wrapper: BrowserRouter,
    });
    expect(window.location.hash).toBe('');
    expect(result.current).toBe('#token=t');
  });

  it('falls back to the address when nothing was taken out', () => {
    window.history.replaceState(null, '', '/alerts/unsubscribe#top');
    const { result } = renderHook(() => useLinkHash(), {
      wrapper: BrowserRouter,
    });
    expect(result.current).toBe('#top');
  });
});

describe('mayHoldLinkToken', () => {
  it.each([
    ['/alerts/unsubscribe/', '', true],
    ['/login', '?returnTo=%2FExtension-Auth%3Fstate%3Dx', true],
    ['/login', '?returnTo=%2Fbuilder', false],
    ['/login', '', false],
    ['/', '', false],
  ])('answers for %s%s with %s', (pathname, search, expected) => {
    expect(mayHoldLinkToken(pathname, search)).toBe(expected);
  });
});

describe('withoutLinkTokens', () => {
  it.each([
    ['', ''],
    ['?token=a', ''],
    ['?status=success&session_id=a', '?status=success'],
    ['?q=a%20b', '?q=a%20b'],
    ['#token=a', ''],
    ['#a=1&token=b', '#a=1'],
  ])('reduces "%s" to "%s"', (search, expected) => {
    expect(withoutLinkTokens(search)).toBe(expected);
  });
});

describe('normalizePath', () => {
  it.each([
    ['/', '/'],
    ['/Checkout/', '/checkout'],
    ['/parts/1', '/parts/1'],
  ])('reduces %s to %s', (pathname, expected) => {
    expect(normalizePath(pathname)).toBe(expected);
  });
});
