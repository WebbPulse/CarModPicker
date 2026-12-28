/** Tests the check that keeps external loads out of the built HTML. */

import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { describe, expect, it } from 'vitest';

import {
  ALLOWED_ORIGINS,
  findExternalMarkup,
  stripExternalMarkup,
} from '../../scripts/externalMarkup.mjs';

/**
 * Wraps markup in a page.
 *
 * @param markup - The markup to put in the body.
 * @returns The page's HTML.
 */
const page = (markup: string): string =>
  `<!DOCTYPE html><html><head></head><body><p>kept</p>${markup}</body></html>`;

describe('external markup', () => {
  it.each([
    '<script src="https://pagead2.googlesyndication.com/x.js"></script>',
    '<script src="https://unheard-of.example/x.js"></script>',
    '<script src="//unheard-of.example/x.js"></script>',
    '<script data-adsense-loader="1"></script>',
    '<link rel="preconnect" href="https://unheard-of.example">',
    '<link rel="dns-prefetch" href="//unheard-of.example">',
    '<link rel="preload" as="script" href="https://unheard-of.example/x.js">',
    '<link rel="modulepreload" href="https://unheard-of.example/x.js">',
    '<link rel="stylesheet" href="https://unheard-of.example/x.css">',
    '<link rel="preload" as="image" imagesrcset="/a.png 1x, https://unheard-of.example/a.png 2x">',
    '<iframe src="https://unheard-of.example/"></iframe>',
    '<img src="https://unheard-of.example/p.gif">',
    '<img src="/a.png" srcset="/a.png 1x, https://unheard-of.example/a.png 2x">',
  ])('finds and removes %s', (markup) => {
    expect(findExternalMarkup(page(markup))).toHaveLength(1);
    expect(stripExternalMarkup(page(markup))).toBe(page(''));
  });

  it.each([
    '<script type="module" src="/assets/index.js"></script>',
    '<script>window.dataLayer = [];</script>',
    '<link rel="canonical" href="https://carmodpicker.com/">',
    '<link rel="modulepreload" href="/assets/vendor.js">',
    '<img src="data:image/png;base64,AAAA">',
    '<a href="https://unheard-of.example/">out</a>',
  ])('leaves %s as it is', (markup) => {
    expect(findExternalMarkup(page(markup))).toEqual([]);
    expect(stripExternalMarkup(page(markup))).toBe(page(markup));
  });

  it('accepts an origin only when it is on the allowlist', () => {
    const html = page('<script src="https://ok.example/x.js"></script>');
    expect(ALLOWED_ORIGINS).toEqual([]);
    expect(findExternalMarkup(html)).toHaveLength(1);
    expect(findExternalMarkup(html, ['https://ok.example'])).toEqual([]);
  });

  it('finds nothing in the page template', () => {
    const template = readFileSync(resolve('index.html'), 'utf8');
    expect(findExternalMarkup(template)).toEqual([]);
  });
});
