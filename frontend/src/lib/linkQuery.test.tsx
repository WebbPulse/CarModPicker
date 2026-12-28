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
  normalizePath,
  openedLinkUrl,
  stashedLinkQuery,
  useLinkSearch,
  withoutLinkTokens,
} from './linkQuery';

const INDEX_PAGE = new DOMParser().parseFromString(
  readFileSync(resolve('index.html'), 'utf8'),
  'text/html'
);
const CLOUDFRONT = readFileSync(resolve('../terraform/cloudfront.tf'), 'utf8');

/** Every inline script of the page, in document order. */
const INLINE_SCRIPTS = [
  ...INDEX_PAGE.querySelectorAll('script:not([src])'),
].map((script) => script.textContent);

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
    const first = INDEX_PAGE.querySelector('script, link, style');
    expect(first?.tagName).toBe('SCRIPT');
    expect(first?.getAttributeNames()).toEqual([]);
    expect(first?.textContent).toBe(INLINE_SCRIPTS[0]);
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

  it.each(['/reset-password/', '/Reset-Password'])(
    'covers the other spelling %s',
    (path) => {
      open(`${path}?token=t`);
      expect(address()).toBe(path);
      expect(stashedLinkQuery()).toBe('?token=t');
    }
  );

  it.each(['/parts?state=used', '/verify-email', '/checkout?status=cancelled'])(
    'leaves %s alone',
    (url) => {
      open(url);
      expect(address()).toBe(url);
      expect(stashedLinkQuery()).toBeNull();
    }
  );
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

describe('withoutLinkTokens', () => {
  it.each([
    ['', ''],
    ['?token=a', ''],
    ['?status=success&session_id=a', '?status=success'],
    ['?q=a%20b', '?q=a%20b'],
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
