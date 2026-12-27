/**
 * Account calls in the shape the pages render, over `AuthClient`. The sign-in
 * legs themselves run on `useSignInFlow`; this module keeps the copy for their
 * failures and the calls around them. A null client is a refusal to show.
 */
import {
  describeAuthError,
  getAuthErrorCode,
  type AuthErrorCode,
} from '@webbpulse/auth';
import { errorMessage, getErrorCode } from '@webbpulse/api-client';
import { apiClient } from './client';
import { getIdentityClient } from './identityClient';

/** Shown when the identity client could not be built. One wording, one cause. */
const CLIENT_UNAVAILABLE = 'Sign in is unavailable in this deployment.';

/**
 * Shown when a verification email was asked for and the server gave no wording.
 * The server answers the same for every address, sent or not, so this neither
 * claims delivery nor says whether an account exists.
 */
const VERIFICATION_REQUESTED =
  'If that address has an account waiting to be confirmed, a new link is on its way.';

/**
 * The code a registration answers when its email could not be sent.
 * `@webbpulse/auth` does not list it yet, so `getAuthErrorCode` misses it.
 */
const EMAIL_UNAVAILABLE = 'EMAIL_UNAVAILABLE';

/**
 * True when the code field should also accept a recovery code. A function, not
 * an inlined `true`, so a deployment that answers differently changes one place.
 *
 * @returns Always true for this deployment.
 */
export const acceptsRecoveryCodes = (): boolean => true;

/**
 * Ends the session. A server call, since the httpOnly refresh cookie is what
 * holds it; a null client resolves rather than refusing.
 */
export const signOut = async (): Promise<void> => {
  const identity = getIdentityClient();
  if (identity === null) return;
  await identity.logout();
};

/**
 * Spends the refresh cookie for an access token at startup. Resolves false
 * rather than throwing, since arriving signed out is normal.
 *
 * @returns True when a session was restored, false when the user is signed out.
 */
export const restoreSession = async (): Promise<boolean> => {
  const identity = getIdentityClient();
  if (identity === null) return false;
  try {
    await identity.initialize();
    return identity.getAccessToken() !== null;
  } catch {
    return false;
  }
};

/**
 * The sentence the login form shows for a failed sign-in leg. The two named
 * codes are the ones whose server wording is deliberately vague, so they get
 * this product's copy; anything else keeps the flow's own message.
 *
 * @param code - The identity error code the flow reported, if any.
 * @param message - The flow's own sentence for the failure.
 * @returns A user-facing sentence describing the failure.
 */
export const describeSignInFailure = (
  code: AuthErrorCode | null,
  message: string
): string => {
  switch (code) {
    case 'INVALID_CREDENTIALS':
      return 'Incorrect email or password.';
    case 'EMAIL_NOT_VERIFIED':
      return 'Verify your email address before signing in.';
    default:
      return message;
  }
};

/**
 * Requests a verification email. Answers identically whether or not the address
 * has an account, so the caller gets no way to tell.
 *
 * @param email - The address to send the verification email to.
 * @returns Whether the request was accepted, and the message to show.
 */
export const requestVerificationEmail = async (
  email: string
): Promise<{ ok: boolean; message: string }> => {
  const identity = getIdentityClient();
  if (identity === null) {
    return { ok: false, message: CLIENT_UNAVAILABLE };
  }
  const outcome = await identity.requestEmailVerification({ email });
  return outcome.ok
    ? { ok: true, message: outcome.detail ?? VERIFICATION_REQUESTED }
    : { ok: false, message: outcome.message };
};

/**
 * Requests a password reset email. The mail points at `RESET_PASSWORD_PATH`,
 * and the answer is identical whether or not the address has an account.
 *
 * @param email - The address to send the reset email to.
 * @returns Whether the request was accepted, and the message to show.
 */
export const requestPasswordReset = async (
  email: string
): Promise<{ ok: boolean; message: string }> => {
  const identity = getIdentityClient();
  if (identity === null) {
    return { ok: false, message: CLIENT_UNAVAILABLE };
  }
  const outcome = await identity.requestPasswordReset({ email });
  return outcome.ok
    ? {
        ok: true,
        message:
          outcome.detail ??
          'If an account with that email exists, a password reset link has been sent.',
      }
    : { ok: false, message: outcome.message };
};

/**
 * What a registration attempt produced. `verification_required` is the success
 * answer of a deployment that withholds sessions until the address is
 * confirmed, and is given identically for a taken address. `email_unavailable`
 * is that same answer when the email could not be sent, also identical for a
 * taken address, so a fresh link has to be asked for.
 */
export type RegisterResult =
  | { status: 'registered' }
  | { status: 'verification_required' }
  | { status: 'email_unavailable' }
  | { status: 'failed'; error: string };

/**
 * Registers an account through the identity service, which creates the
 * credential and, through this product's `create_user` hook, the users-domain
 * profile row in the same call. `attributes` carries the product fields the
 * hook reads; `username` is the only one CarModPicker sets.
 *
 * @param username - The username to register.
 * @param email - The account's email address.
 * @param password - The password for the new credential.
 * @returns Whether the registration succeeded, needs the address confirmed,
 *   could not send its email, or failed with a message.
 */
export const register = async (
  username: string,
  email: string,
  password: string
): Promise<RegisterResult> => {
  const identity = getIdentityClient();
  if (identity === null) {
    return { status: 'failed', error: CLIENT_UNAVAILABLE };
  }
  try {
    await identity.register({ email, password, attributes: { username } });
    return { status: 'registered' };
  } catch (error) {
    if (getAuthErrorCode(error) === 'EMAIL_VERIFICATION_REQUIRED') {
      return { status: 'verification_required' };
    }
    if (getErrorCode(error) === EMAIL_UNAVAILABLE) {
      return { status: 'email_unavailable' };
    }
    return { status: 'failed', error: describeRegistrationFailure(error) };
  }
};

/**
 * Turns a thrown registration error into a sentence for a form. A taken address
 * is answered identically to a fresh one by design, so it never reaches here.
 *
 * @param error - The value thrown by the registration call.
 * @returns A user-facing sentence describing the failure.
 */
export const describeRegistrationFailure = (error: unknown): string => {
  switch (getAuthErrorCode(error)) {
    case 'PASSWORD_TOO_SHORT':
    case 'PASSWORD_TOO_LONG':
    case 'PASSWORD_REJECTED':
    case 'WEAK_PASSWORD':
      return describeAuthError(error, 'Choose a stronger password.');
    default:
      return describeAuthError(
        error,
        'Could not create the account. Please try again.'
      );
  }
};

/** What a password change produced. */
export type PasswordChangeResult =
  { status: 'changed' } | { status: 'failed'; error: string };

/**
 * Changes the signed-in account's password through the identity service, which
 * owns the credential. Posted over `apiClient` rather than `AuthClient`, which
 * exposes no method for this route; the shared client already carries the
 * access token and refreshes it, so the subject comes from the verified claims.
 *
 * @param currentPassword - The password the account holds today.
 * @param newPassword - The password to replace it with.
 * @returns Whether the change succeeded, with a message on failure.
 */
export const changePassword = async (
  currentPassword: string,
  newPassword: string
): Promise<PasswordChangeResult> => {
  try {
    await apiClient.post('/auth/password', {
      current_password: currentPassword,
      new_password: newPassword,
    });
    return { status: 'changed' };
  } catch (error) {
    return {
      status: 'failed',
      error: errorMessage(error, 'Failed to change password'),
    };
  }
};
