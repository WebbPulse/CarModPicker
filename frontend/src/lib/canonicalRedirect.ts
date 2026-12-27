/**
 * Browser half of the www to apex redirect.
 *
 * Browsers that visited before the apex became canonical can hold a cached
 * permanent redirect from an apex URL to www. The edge therefore sends www
 * visitors to a marked apex URL, which no cached redirect matches. This module
 * replaces the stale entry and takes the marker back out of the address.
 *
 * @packageDocumentation
 */

/** Query segment the edge appends when it redirects www to the apex. */
export const REDIRECT_MARKER_SEGMENT = 'from_www=1';

/**
 * Removes the redirect marker from a query string, leaving every other segment
 * exactly as it was encoded.
 *
 * @param search - A `location.search` value, empty or starting with `?`.
 * @returns The query without the marker, or null when it carries no marker.
 */
export function stripRedirectMarker(search: string): string | null {
  const segments = search.replace(/^\?/, '').split('&');
  const kept = segments.filter(
    (segment) => segment !== REDIRECT_MARKER_SEGMENT
  );
  if (kept.length === segments.length) return null;
  return kept.length > 0 ? `?${kept.join('&')}` : '';
}

/**
 * Restores the address a www visitor asked for and refreshes the browser's
 * cached copy of it and of the homepage, so later visits skip www.
 *
 * Runs before the router mounts, so no route ever sees the marker. Addresses
 * are built on the origin, so a path starting with `//` stays on this host. A failed
 * refresh is ignored: the next visit goes through www and tries again.
 */
export function settleCanonicalRedirect(): void {
  const { origin, pathname, search, hash } = globalThis.location;
  const query = stripRedirectMarker(search);
  if (query === null) return;

  const cleanUrl = `${origin}${pathname}${query}`;
  globalThis.history.replaceState(
    globalThis.history.state,
    '',
    `${cleanUrl}${hash}`
  );
  for (const url of new Set([cleanUrl, `${origin}/`])) {
    fetch(url, { cache: 'reload' }).catch(() => undefined);
  }
}
