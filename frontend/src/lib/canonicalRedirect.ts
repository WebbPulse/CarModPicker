/**
 * Browser half of the www to apex redirect.
 *
 * Browsers that visited before the apex became canonical can hold a cached
 * permanent redirect from an apex URL to www. The edge therefore sends www
 * visitors to a marked apex URL, which no cached redirect matches. This module
 * replaces the stale entry and takes the marker back out of the address. Those
 * old redirects also percent-encoded an already encoded query, so a marked
 * query that carries that signature is decoded once.
 *
 * @packageDocumentation
 */

import {
  stashedLinkHash,
  stashedLinkQuery,
  withoutLinkTokens,
} from './linkQuery';

/** Query segment the edge appends when it redirects www to the apex. */
export const REDIRECT_MARKER_SEGMENT = 'from_www=1';

/**
 * A query segment as the old redirect wrote it: `encodeURIComponent` applied to
 * a key and a value whose reserved characters were already percent-encoded.
 */
const REENCODED_SEGMENT =
  /^(?:[\w.~!*'()-]|%25[\dA-F]{2})*=(?:[\w.~!*'()-]|%25[\dA-F]{2})*$/i;

/**
 * Undoes the extra encoding pass the old redirect gave a query string.
 *
 * Decodes one level only when every segment has the exact shape that pass
 * produces. A single ordinary escape such as `%2F`, or a raw reserved character
 * such as `/`, shows the query was encoded correctly, so it is returned as is.
 *
 * @param query - A query string without the redirect marker, empty or starting
 *   with `?`.
 * @returns The query with one encoding level removed, or the query unchanged.
 */
export function undoQueryReencoding(query: string): string {
  const segments = query.replace(/^\?/, '').split('&');
  if (!segments.every((segment) => REENCODED_SEGMENT.test(segment))) {
    return query;
  }
  return query.replace(/%25([\dA-F]{2})/gi, '%$1');
}

/**
 * Removes every redirect marker from a query string, leaving every other segment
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
 * Runs before the router mounts, so no route ever sees the marker. A query the
 * inline script took link tokens out of is restored in the history state only,
 * so the tokens stay out of the address. Addresses
 * are built on the origin, so a path starting with `//` stays on this host. A failed
 * refresh is ignored: the next visit goes through www and tries again.
 */
export function settleCanonicalRedirect(): void {
  const { origin, pathname, search, hash } = globalThis.location;
  const stashed = stashedLinkQuery();
  const markerless = stripRedirectMarker(stashed ?? search);
  if (markerless === null) return;
  const query = undoQueryReencoding(markerless);

  const cleanUrl = `${origin}${pathname}${query}`;
  if (stashed === null) {
    globalThis.history.replaceState(
      globalThis.history.state,
      '',
      `${cleanUrl}${hash}`
    );
  } else {
    globalThis.history.replaceState(
      { usr: { linkQuery: query, linkHash: stashedLinkHash() ?? hash } },
      '',
      `${origin}${pathname}${withoutLinkTokens(query)}${hash}`
    );
  }
  for (const url of new Set([cleanUrl, `${origin}/`])) {
    fetch(url, { cache: 'reload' }).catch(() => undefined);
  }
}
