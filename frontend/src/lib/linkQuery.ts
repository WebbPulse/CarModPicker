/**
 * Keeps link tokens out of the address bar.
 *
 * An inline script at the top of index.html runs before every other script. On
 * the pages below it takes the token parameters out of the query and fragment
 * and keeps the originals in this history entry's state, under the `usr` key
 * React Router exposes as `location.state`. That state survives a reload,
 * belongs to that one entry, and is dropped with it, so later pages never see
 * it. The pages read both through this module, which falls back to the address
 * when nothing was taken out.
 *
 * @packageDocumentation
 */

import { useLocation } from 'react-router-dom';

/** Pages whose query or fragment carries a token, session id or one-time state. */
export const LINK_TOKEN_PATHS: readonly string[] = [
  '/reset-password',
  '/forgot-password/confirm',
  '/verify-email',
  '/verify-email/confirm',
  '/verify-email-change',
  '/checkout',
  '/extension-auth',
  '/auth/extension-handoff',
  '/alerts/unsubscribe',
];

/** Parameters taken out of the address on those pages. */
export const LINK_TOKEN_PARAMS: readonly string[] = [
  'token',
  'session_id',
  'state',
  'code_challenge',
];

/**
 * Reduces a path to the form the path lists use, as the router matches paths
 * without regard to case or a trailing slash.
 *
 * @param pathname - The path to reduce.
 * @returns The path in lower case without trailing slashes.
 */
export function normalizePath(pathname: string): string {
  return pathname.toLowerCase().replace(/\/+$/, '') || '/';
}

/**
 * Tells whether an address belongs to a token page, or passes one on in
 * `returnTo` as the extension sign in pages do when they send a visitor to
 * `/login`. No third-party script may load there, as it could read the address.
 *
 * @param pathname - The path to check.
 * @param search - Its `location.search` value.
 * @returns Whether the address can hold a link token.
 */
export function mayHoldLinkToken(pathname: string, search: string): boolean {
  const returnPath = new URLSearchParams(search)
    .get('returnTo')
    ?.split(/[?#]/)[0];
  return [pathname, returnPath].some(
    (path) =>
      path !== undefined && LINK_TOKEN_PATHS.includes(normalizePath(path))
  );
}

/**
 * Takes the token parameters out of a query or fragment, leaving the rest as
 * encoded.
 *
 * @param part - A `location.search` or `location.hash` value, empty or starting
 *   with `?` or `#`.
 * @returns The same part without its token parameters.
 */
export function withoutLinkTokens(part: string): string {
  const kept = part
    .slice(1)
    .split('&')
    .filter(
      (segment) => !LINK_TOKEN_PARAMS.includes(segment.split('=')[0] ?? '')
    )
    .join('&');
  return kept === '' ? '' : `${part.charAt(0)}${kept}`;
}

/**
 * Reads the original query out of a router location state.
 *
 * @param state - The `location.state` value.
 * @returns The original query, or null when the state holds none.
 */
function linkQueryIn(state: unknown): string | null {
  if (typeof state !== 'object' || state === null) return null;
  if (!('linkQuery' in state)) return null;
  return typeof state.linkQuery === 'string' ? state.linkQuery : null;
}

/**
 * Reads the original fragment out of a router location state.
 *
 * @param state - The `location.state` value.
 * @returns The original fragment, or null when the state holds none.
 */
function linkHashIn(state: unknown): string | null {
  if (typeof state !== 'object' || state === null) return null;
  if (!('linkHash' in state)) return null;
  return typeof state.linkHash === 'string' ? state.linkHash : null;
}

/**
 * Reads the router's part of this history entry's state.
 *
 * @returns The value React Router exposes as `location.state`.
 */
function routerState(): unknown {
  const state: unknown = globalThis.history.state;
  if (typeof state !== 'object' || state === null) return null;
  return 'usr' in state ? state.usr : null;
}

/**
 * Reads the query taken out of the current address.
 *
 * @returns The original query, or null when nothing was taken out.
 */
export function stashedLinkQuery(): string | null {
  return linkQueryIn(routerState());
}

/**
 * Reads the fragment taken out of the current address.
 *
 * @returns The original fragment, or null when nothing was taken out.
 */
export function stashedLinkHash(): string | null {
  return linkHashIn(routerState());
}

/**
 * Rebuilds the address the visitor opened, for the shared token readers.
 *
 * @returns The current path with its original query.
 */
export function openedLinkUrl(): string {
  const { origin, pathname, search } = globalThis.location;
  return `${origin}${pathname}${stashedLinkQuery() ?? search}`;
}

/**
 * Reads the query the visitor opened the current route with. Both parts come
 * from the rendered location, so a render during a redirect stays consistent.
 *
 * @returns The original query, empty or starting with `?`.
 */
export function useLinkSearch(): string {
  const location = useLocation();
  return linkQueryIn(location.state) ?? location.search;
}

/**
 * Reads the fragment the visitor opened the current route with.
 *
 * @returns The original fragment, empty or starting with `#`.
 */
export function useLinkHash(): string {
  const location = useLocation();
  return linkHashIn(location.state) ?? location.hash;
}
