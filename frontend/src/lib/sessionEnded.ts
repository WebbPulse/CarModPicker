/**
 * What the app does when its session ends for a reason the page cannot carry on
 * from, and how it reads a sign-in that named no account.
 */
import { AuthSessionEndedError } from '@webbpulse/auth';
import { clearSharedReads } from '@webbpulse/api-client';
import { clearPolledQueryCache } from '@webbpulse/api-client/react';

/** Shown when the server's sign-in answer did not say which account it is for. */
export const ACCOUNT_UNKNOWN_MESSAGE =
  'We could not confirm which account this is, so you are not signed in. Try signing in again, and contact support if it keeps happening.';

/**
 * Reacts to the end of a session. When the browser now belongs to a different
 * account, drops every cached answer and reloads the page once, so nothing of
 * the earlier account stays on screen. The server's sign-out is never called.
 * Every other reason leaves the page to the route guards. The app saves no
 * account data in browser storage, so there is none to remove.
 *
 * @param error - Why the session ended.
 */
export const handleSessionEnded = (error: AuthSessionEndedError): void => {
  if (error.reason !== 'account-changed') return;
  clearPolledQueryCache();
  clearSharedReads();
  globalThis.location.reload();
};

/**
 * The sentence for a session error that means the sign-in named no account.
 *
 * @param error - The auth state's current error.
 * @returns The sentence to show, or null for any other error or none.
 */
export const accountUnknownMessage = (error: unknown): string | null =>
  error instanceof AuthSessionEndedError && error.reason === 'account-unknown'
    ? ACCOUNT_UNKNOWN_MESSAGE
    : null;
