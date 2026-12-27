/**
 * Tests for CarModPicker's useDocumentMeta binding of the shared app-shell
 * metadata kit.
 */

import { renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { useDocumentMeta } from './documentMeta';

const DEFAULT_DESCRIPTION =
  'CarModPicker helps car enthusiasts discover parts, plan modifications, track build progress, and share their builds with a community of builders.';

/**
 * Reads the content attribute of the first head meta tag matching a selector.
 *
 * @param selector - The CSS selector of the meta tag.
 * @returns The tag's content, or undefined when no tag matches.
 */
function content(selector: string): string | null | undefined {
  return document.head.querySelector(selector)?.getAttribute('content');
}

describe('useDocumentMeta', () => {
  let originalTitle = '';
  let originalHead = '';

  beforeEach(() => {
    originalTitle = document.title;
    originalHead = document.head.innerHTML;
  });

  afterEach(() => {
    document.title = originalTitle;
    document.head.innerHTML = originalHead;
  });

  it('sets document.title to "<title> | CarModPicker" by default', () => {
    renderHook(() => useDocumentMeta({ title: 'Home' }));
    expect(document.title).toBe('Home | CarModPicker');
  });

  it('does not duplicate site name when title already contains it', () => {
    renderHook(() => useDocumentMeta({ title: 'About CarModPicker' }));
    expect(document.title).toBe('About CarModPicker');
  });

  it('writes meta description + og tags on mount', () => {
    renderHook(() =>
      useDocumentMeta({ title: 'Parts', description: 'Browse all parts' })
    );

    const desc = document.head.querySelector<HTMLMetaElement>(
      'meta[name="description"]'
    );
    const ogTitle = document.head.querySelector<HTMLMetaElement>(
      'meta[property="og:title"]'
    );
    const ogDesc = document.head.querySelector<HTMLMetaElement>(
      'meta[property="og:description"]'
    );

    expect(desc?.getAttribute('content')).toBe('Browse all parts');
    expect(ogTitle?.getAttribute('content')).toBe('Parts | CarModPicker');
    expect(ogDesc?.getAttribute('content')).toBe('Browse all parts');
  });

  it('sets canonical link and og:url when canonicalPath is provided', () => {
    renderHook(() =>
      useDocumentMeta({ title: 'Parts', canonicalPath: '/parts' })
    );

    const canonical = document.head.querySelector<HTMLLinkElement>(
      'link[rel="canonical"]'
    );
    const ogUrl = document.head.querySelector<HTMLMetaElement>(
      'meta[property="og:url"]'
    );

    expect(canonical?.getAttribute('href')).toBe(
      'https://www.carmodpicker.com/parts'
    );
    expect(ogUrl?.getAttribute('content')).toBe(
      'https://www.carmodpicker.com/parts'
    );
  });

  it('does not create a canonical link when canonicalPath is omitted', () => {
    renderHook(() => useDocumentMeta({ title: 'Parts' }));
    const canonical = document.head.querySelector('link[rel="canonical"]');
    expect(canonical).toBeNull();
  });
  it('falls back to the site description and names the site in og:site_name', () => {
    renderHook(() => useDocumentMeta({ title: 'Parts' }));

    expect(content('meta[name="description"]')).toBe(DEFAULT_DESCRIPTION);
    expect(content('meta[property="og:site_name"]')).toBe('CarModPicker');
  });

  it('writes the Twitter title and description', () => {
    renderHook(() =>
      useDocumentMeta({ title: 'Parts', description: 'Browse all parts' })
    );

    expect(content('meta[name="twitter:title"]')).toBe('Parts | CarModPicker');
    expect(content('meta[name="twitter:description"]')).toBe(
      'Browse all parts'
    );
  });

  it('keeps an absolute canonical URL as it is', () => {
    renderHook(() =>
      useDocumentMeta({
        title: 'Parts',
        canonicalPath: 'https://www.carmodpicker.com/parts',
      })
    );

    expect(
      document.head.querySelector('link[rel="canonical"]')?.getAttribute('href')
    ).toBe('https://www.carmodpicker.com/parts');
  });

  it('rewrites the tags when the route meta changes', () => {
    const { rerender } = renderHook(
      ({ title }: { title: string }) => useDocumentMeta({ title }),
      { initialProps: { title: 'Parts' } }
    );

    rerender({ title: 'Build Lists' });

    expect(document.title).toBe('Build Lists | CarModPicker');
    expect(content('meta[property="og:title"]')).toBe(
      'Build Lists | CarModPicker'
    );
  });

  it.each([
    [
      'CarModPicker | Plan, track, and share your car build',
      '/',
      'CarModPicker | Plan, track, and share your car build',
      'https://www.carmodpicker.com/',
    ],
    [
      'About',
      '/about',
      'About | CarModPicker',
      'https://www.carmodpicker.com/about',
    ],
    [
      'Pricing',
      '/pricing',
      'Pricing | CarModPicker',
      'https://www.carmodpicker.com/pricing',
    ],
    [
      'Support CarModPicker',
      '/support',
      'Support CarModPicker',
      'https://www.carmodpicker.com/support',
    ],
    [
      'Contact Us',
      '/contact-us',
      'Contact Us | CarModPicker',
      'https://www.carmodpicker.com/contact-us',
    ],
    [
      'Privacy Policy',
      '/privacy-policy',
      'Privacy Policy | CarModPicker',
      'https://www.carmodpicker.com/privacy-policy',
    ],
    [
      'Terms of Service',
      '/terms-of-service',
      'Terms of Service | CarModPicker',
      'https://www.carmodpicker.com/terms-of-service',
    ],
    [
      'Search',
      '/search',
      'Search | CarModPicker',
      'https://www.carmodpicker.com/search',
    ],
    [
      'Build Lists',
      '/build-lists',
      'Build Lists | CarModPicker',
      'https://www.carmodpicker.com/build-lists',
    ],
    [
      "alice's Profile",
      '/user/42',
      "alice's Profile | CarModPicker",
      'https://www.carmodpicker.com/user/42',
    ],
    [
      'Car Generation',
      '/car-generations/7',
      'Car Generation | CarModPicker',
      'https://www.carmodpicker.com/car-generations/7',
    ],
    [
      'Build List',
      '/build-lists/9',
      'Build List | CarModPicker',
      'https://www.carmodpicker.com/build-lists/9',
    ],
    [
      'Part',
      '/parts/3',
      'Part | CarModPicker',
      'https://www.carmodpicker.com/parts/3',
    ],
  ])(
    'keeps the %s route title and canonical URL',
    (title, canonicalPath, expectedTitle, expectedUrl) => {
      renderHook(() => useDocumentMeta({ title, canonicalPath }));

      expect(document.title).toBe(expectedTitle);
      expect(content('meta[property="og:title"]')).toBe(expectedTitle);
      expect(
        document.head
          .querySelector('link[rel="canonical"]')
          ?.getAttribute('href')
      ).toBe(expectedUrl);
      expect(content('meta[property="og:url"]')).toBe(expectedUrl);
    }
  );
});
