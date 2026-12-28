/**
 * Keeps link tokens out of the address bar.
 *
 * An inline script at the top of index.html runs before every other script. On
 * the pages below it takes the token parameters out of the address and keeps
 * the original query in this history entry's state, under the `usr` key React
 * Router exposes as `location.state`. That state survives a reload, belongs to
 * that one entry, and is dropped with it, so later pages never see it. The pages read the query through this module, which falls back
 * to the address when nothing was taken out.
 *
 * @packageDocumentation
 */

import { useLocation } from 'react-router-dom';

/** Pages whose query carries a token, session id or one-time state. */
export const LINK_TOKEN_PATHS: readonly string[] = [
  '/reset-password',
  '/forgot-password/confirm',
  '/verify-email',
  '/verify-email/confirm',
  '/verify-email-change',
  '/checkout',
  '/extension-auth',
  '/auth/extension-handoff',
];

/** Query parameters taken out of the address on those pages. */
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
 * Takes the token parameters out of a query, leaving the rest as encoded.
 *
 * @param search - A `location.search` value, empty or starting with `?`.
 * @returns The query without its token parameters.
 */
export function withoutLinkTokens(search: string): string {
  const kept = search
    .replace(/^\?/, '')
    .split('&')
    .filter(
      (segment) => !LINK_TOKEN_PARAMS.includes(segment.split('=')[0] ?? '')
    )
    .join('&');
  return kept === '' ? '' : `?${kept}`;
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
 * Reads the query taken out of the current address.
 *
 * @returns The original query, or null when nothing was taken out.
 */
export function stashedLinkQuery(): string | null {
  const state: unknown = globalThis.history.state;
  if (typeof state !== 'object' || state === null) return null;
  return 'usr' in state ? linkQueryIn(state.usr) : null;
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
