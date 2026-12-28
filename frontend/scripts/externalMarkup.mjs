/**
 * Finds and removes markup that makes a page contact another origin as soon as
 * it is parsed, so none of it can be baked into a prerendered snapshot.
 *
 * A snapshot is taken after the app has run, so it holds whatever the app
 * injected. Baked in, those elements load before the app can check the route
 * or the visitor's cookie choice.
 */

import { JSDOM } from 'jsdom';

/**
 * Origins a snapshot may load from besides its own. Empty on purpose: add one
 * only for a resource that index.html itself has to load before consent, on
 * every page, including those opened with a token in the address.
 *
 * @type {readonly string[]}
 */
export const ALLOWED_ORIGINS = [];

/** Link relations that only describe the page and never cause a request. */
const DESCRIPTIVE_RELS = new Set([
  'canonical',
  'alternate',
  'author',
  'license',
]);

const OWN_ORIGIN = 'https://own-origin.invalid';

const URL_ATTRIBUTES = ['src', 'poster', 'data', 'background'];
const SRCSET_ATTRIBUTES = ['srcset', 'imagesrcset'];

/**
 * Lists the addresses an element loads.
 *
 * @param {Element} element - The element to read.
 * @returns {string[]} Every address found in its loading attributes.
 */
function loadedUrls(element) {
  const urls = URL_ATTRIBUTES.map((name) => element.getAttribute(name));
  for (const name of SRCSET_ATTRIBUTES) {
    const candidates = (element.getAttribute(name) ?? '').split(
      /,\s+|,(?=\S+:)/
    );
    urls.push(...candidates.map((entry) => entry.trim().split(/\s+/)[0] ?? ''));
  }
  if (element.localName === 'link') {
    const rels = (element.getAttribute('rel') ?? '').toLowerCase().split(/\s+/);
    if (!rels.every((rel) => DESCRIPTIVE_RELS.has(rel))) {
      urls.push(element.getAttribute('href'));
    }
  }
  return urls.filter((url) => url !== null && url !== '');
}

/**
 * Tells whether an address leaves the site for an origin not on the allowlist.
 *
 * @param {string} url - The address as written in the markup.
 * @param {readonly string[]} allowedOrigins - Origins that are permitted.
 * @returns {boolean} Whether the address is external.
 */
function isExternal(url, allowedOrigins) {
  let parsed;
  try {
    parsed = new URL(url, OWN_ORIGIN);
  } catch {
    return true;
  }
  if (parsed.protocol === 'data:' || parsed.protocol === 'blob:') return false;
  return (
    parsed.origin !== OWN_ORIGIN && !allowedOrigins.includes(parsed.origin)
  );
}

/**
 * Collects the elements of a document that must not be in a snapshot.
 *
 * @param {Document} document - The parsed page.
 * @param {readonly string[]} allowedOrigins - Origins that are permitted.
 * @returns {Element[]} The offending elements, in document order.
 */
function externalElements(document, allowedOrigins) {
  return [...document.querySelectorAll('*')].filter(
    (element) =>
      element.hasAttribute('data-adsense-loader') ||
      loadedUrls(element).some((url) => isExternal(url, allowedOrigins))
  );
}

/**
 * Lists the elements of a page that load from an origin not on the allowlist.
 *
 * @param {string} html - The page's HTML.
 * @param {readonly string[]} [allowedOrigins] - Origins that are permitted.
 * @returns {string[]} The opening tag of each offending element.
 */
export function findExternalMarkup(html, allowedOrigins = ALLOWED_ORIGINS) {
  const { document } = new JSDOM(html).window;
  return externalElements(document, allowedOrigins).map(
    (element) => /^<[^>]*>/.exec(element.outerHTML)?.[0] ?? element.localName
  );
}

/**
 * Removes the elements `findExternalMarkup` would report.
 *
 * @param {string} html - The page's HTML.
 * @param {readonly string[]} [allowedOrigins] - Origins that are permitted.
 * @returns {string} The page without them, unchanged when there are none.
 */
export function stripExternalMarkup(html, allowedOrigins = ALLOWED_ORIGINS) {
  const dom = new JSDOM(html);
  const elements = externalElements(dom.window.document, allowedOrigins);
  if (elements.length === 0) return html;
  for (const element of elements) element.remove();
  return dom.serialize();
}
