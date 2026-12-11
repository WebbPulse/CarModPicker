/**
 * The extension's half of the identity sign in handoff: a PKCE pair per
 * attempt, the launch URL that carries only the challenge, and the exchange
 * body that proves the verifier. Built on the shared `@webbpulse/auth` helpers
 * so the parameter names and formats match the handoff page and the backend.
 */

import {
  createDesktopHandoffPkce,
  extensionHandoffLaunchUrl,
} from '@webbpulse/auth';

import { readNumber, readString } from './guards';

/** An identity sign in that is waiting for its code to come back. */
export type PendingIdentityAuth = {
  /** The nonce the handoff page echoes back with the code. */
  state: string;
  /** The PKCE verifier. Never leaves the extension until the exchange. */
  verifier: string;
  /** The redirect URI the code is bound to. */
  redirectUri: string;
  /** When the attempt started, in epoch milliseconds. */
  createdAt: number;
  /** The tab the handoff page opened in, closed once the sign in completes. */
  tabId?: number;
};

/** Where to start an identity sign in, and what to remember until it completes. */
export type IdentityHandoffStart = {
  authUrl: string;
  pending: PendingIdentityAuth;
};

/** What the extension posts to spend a code. */
export type IdentityTokenRequest = {
  code: string;
  code_verifier: string;
  redirect_uri: string;
};

/**
 * Begin an identity sign in for this extension.
 * @param origin - The web app's origin, which serves the handoff page.
 * @param redirectUri - The extension page the code comes back to.
 * @param extensionId - This extension's id, the only one the URL may name.
 * @param state - A fresh nonce for this attempt.
 * @param now - The current time in epoch milliseconds.
 * @returns The handoff page URL and the pending attempt to store.
 * @throws Error when the redirect URI does not belong to `extensionId` or the
 *   state is malformed.
 */
export async function startIdentityHandoff(
  origin: string,
  redirectUri: string,
  extensionId: string,
  state: string,
  now: number
): Promise<IdentityHandoffStart> {
  const pkce = await createDesktopHandoffPkce();
  const authUrl = extensionHandoffLaunchUrl({
    origin,
    challenge: pkce.challenge,
    redirectUri,
    state,
    allowedExtensionIds: [extensionId],
  });
  return {
    authUrl,
    pending: { state, verifier: pkce.verifier, redirectUri, createdAt: now },
  };
}

/**
 * The exchange body for a code, bound to the attempt that asked for it.
 * @param code - The code the handoff page returned.
 * @param pending - The attempt the code answers.
 * @returns The body to post to the token endpoint.
 */
export function identityTokenRequest(
  code: string,
  pending: PendingIdentityAuth
): IdentityTokenRequest {
  return {
    code,
    code_verifier: pending.verifier,
    redirect_uri: pending.redirectUri,
  };
}

/**
 * Read a stored pending identity sign in.
 * @param value - The stored value.
 * @returns The pending sign in, or null when anything it needs is missing,
 *   which includes one stored before the handoff carried a verifier.
 */
export function parsePendingIdentityAuth(
  value: unknown
): PendingIdentityAuth | null {
  const state = readString(value, 'state');
  const verifier = readString(value, 'verifier');
  const redirectUri = readString(value, 'redirectUri');
  const createdAt = readNumber(value, 'createdAt');
  if (
    state === undefined ||
    verifier === undefined ||
    verifier === '' ||
    redirectUri === undefined ||
    createdAt === undefined
  ) {
    return null;
  }
  const tabId = readNumber(value, 'tabId');
  const pending: PendingIdentityAuth = {
    state,
    verifier,
    redirectUri,
    createdAt,
  };
  return tabId === undefined ? pending : { ...pending, tabId };
}
