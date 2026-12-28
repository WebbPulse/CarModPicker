import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest';
import { buildApiError } from '../test/apiResponse';

/** A stand-in for the one method a given test drives. */
type Stub = Record<string, ReturnType<typeof vi.fn>>;

/** Loads `identityAuth` with `getIdentityClient` returning `stub`, or null. */
const loadWith = async (stub: Stub | null) => {
  vi.resetModules();
  vi.doMock('./identityClient', () => ({
    getIdentityClient: () => stub,
    identityOriginFrom: (v: string) => v,
    resetIdentityClientForTests: () => undefined,
  }));
  return import('./identityAuth');
};

beforeEach(() => {
  vi.clearAllMocks();
});

afterEach(() => {
  vi.doUnmock('./identityClient');
  vi.resetModules();
});

describe('describeSignInFailure', () => {
  it("gives bad credentials this product's copy", async () => {
    const { describeSignInFailure } = await loadWith(null);
    expect(describeSignInFailure('INVALID_CREDENTIALS', 'no')).toBe(
      'Incorrect email or password.'
    );
  });

  it('names email verification as the next step when that is the refusal', async () => {
    const { describeSignInFailure } = await loadWith(null);
    expect(describeSignInFailure('EMAIL_NOT_VERIFIED', 'no')).toBe(
      'Verify your email address before signing in.'
    );
  });

  it("keeps the flow's message for any other failure", async () => {
    const { describeSignInFailure } = await loadWith(null);
    expect(
      describeSignInFailure('INVALID_MFA_CODE', 'That code was wrong.')
    ).toBe('That code was wrong.');
    expect(describeSignInFailure(null, 'Sign in failed.')).toBe(
      'Sign in failed.'
    );
  });
});

describe('acceptsRecoveryCodes', () => {
  it('is true, because the identity service is the only issuer left', async () => {
    const { acceptsRecoveryCodes } = await loadWith({});
    expect(acceptsRecoveryCodes()).toBe(true);
  });
});

describe('restoreSession', () => {
  it('reports true when the refresh cookie yielded a token', async () => {
    const initialize = vi.fn().mockResolvedValue(null);
    const getAccessToken = vi.fn().mockReturnValue('fresh-token');
    const { restoreSession } = await loadWith({ initialize, getAccessToken });
    await expect(restoreSession()).resolves.toBe(true);
  });

  it('reports false when there was no session, without throwing', async () => {
    const initialize = vi.fn().mockRejectedValue(new Error('no session'));
    const getAccessToken = vi.fn().mockReturnValue(null);
    const { restoreSession } = await loadWith({ initialize, getAccessToken });
    await expect(restoreSession()).resolves.toBe(false);
  });

  it('reports false when initialize resolved but left no token', async () => {
    const initialize = vi.fn().mockResolvedValue(null);
    const getAccessToken = vi.fn().mockReturnValue(null);
    const { restoreSession } = await loadWith({ initialize, getAccessToken });
    await expect(restoreSession()).resolves.toBe(false);
  });
});

describe('signOut', () => {
  it('calls the identity logout, which clears the httpOnly cookie', async () => {
    const logout = vi.fn().mockResolvedValue(undefined);
    const { signOut } = await loadWith({ logout });
    await signOut();
    expect(logout).toHaveBeenCalled();
  });
});

describe('requestVerificationEmail', () => {
  it('prefers the server detail when it sent one', async () => {
    const requestEmailVerification = vi
      .fn()
      .mockResolvedValue({ ok: true, detail: 'Check your inbox.' });
    const { requestVerificationEmail } = await loadWith({
      requestEmailVerification,
    });
    await expect(requestVerificationEmail('a@b.test')).resolves.toEqual({
      ok: true,
      message: 'Check your inbox.',
    });
  });

  it('carries a refusal message through unchanged', async () => {
    const requestEmailVerification = vi
      .fn()
      .mockResolvedValue({ ok: false, message: 'Too many requests.' });
    const { requestVerificationEmail } = await loadWith({
      requestEmailVerification,
    });
    await expect(requestVerificationEmail('a@b.test')).resolves.toEqual({
      ok: false,
      message: 'Too many requests.',
    });
  });

  it('does not claim delivery when the server sent no wording', async () => {
    const requestEmailVerification = vi.fn().mockResolvedValue({ ok: true });
    const { requestVerificationEmail } = await loadWith({
      requestEmailVerification,
    });
    const outcome = await requestVerificationEmail('a@b.test');
    expect(outcome.ok).toBe(true);
    expect(outcome.message).toMatch(/^If that address has an account/);
  });
});

describe('requestPasswordReset', () => {
  it('answers the same way whether or not the address has an account', async () => {
    const requestPasswordReset = vi.fn().mockResolvedValue({ ok: true });
    const { requestPasswordReset: request } = await loadWith({
      requestPasswordReset,
    });
    await expect(request('a@b.test')).resolves.toEqual({
      ok: true,
      message:
        'If an account with that email exists, a password reset link has been sent.',
    });
  });
});

/**
 * The rejection identity's register route answers with.
 *
 * @param status - The HTTP status of the refusal.
 * @param code - The identity error code in the envelope.
 * @param message - The server's sentence for the refusal.
 * @returns The error the register call rejects with.
 */
const registerRefusal = (status: number, code: string, message: string) =>
  buildApiError(
    status,
    {
      success: false,
      status,
      message,
      request_id: 'req-1',
      error_code: code,
    },
    { url: 'https://api.test/api/auth/register', method: 'POST' }
  );

describe('register', () => {
  it('reports a registration that issued no refusal as registered', async () => {
    const register = vi.fn().mockResolvedValue({});
    const { register: run } = await loadWith({ register });
    await expect(run('newuser', 'a@b.test', 'password123')).resolves.toEqual({
      status: 'registered',
    });
    expect(register).toHaveBeenCalledWith({
      email: 'a@b.test',
      password: 'password123',
      attributes: { username: 'newuser' },
    });
  });

  it('reports EMAIL_VERIFICATION_REQUIRED as needing the address confirmed, not as a failure', async () => {
    const register = vi
      .fn()
      .mockRejectedValue(
        registerRefusal(
          403,
          'EMAIL_VERIFICATION_REQUIRED',
          'Check your email to confirm your address before signing in.'
        )
      );
    const { register: run } = await loadWith({ register });
    await expect(run('newuser', 'a@b.test', 'password123')).resolves.toEqual({
      status: 'verification_required',
    });
  });

  it('still reports a weak password as a failure with the server sentence', async () => {
    const register = vi
      .fn()
      .mockRejectedValue(
        registerRefusal(422, 'WEAK_PASSWORD', 'That password is too common.')
      );
    const { register: run } = await loadWith({ register });
    await expect(run('newuser', 'a@b.test', 'password123')).resolves.toEqual({
      status: 'failed',
      error: 'That password is too common.',
    });
  });

  it('reports an email that could not be sent apart from other failures', async () => {
    const register = vi
      .fn()
      .mockRejectedValue(
        registerRefusal(
          503,
          'EMAIL_UNAVAILABLE',
          'Email could not be sent right now. Try again in a few minutes.'
        )
      );
    const { register: run } = await loadWith({ register });
    await expect(run('newuser', 'a@b.test', 'password123')).resolves.toEqual({
      status: 'email_unavailable',
    });
  });

  it('keeps any other 503 as a failure', async () => {
    const register = vi
      .fn()
      .mockRejectedValue(
        registerRefusal(503, 'SERVICE_UNAVAILABLE', 'Try again shortly.')
      );
    const { register: run } = await loadWith({ register });
    await expect(
      run('newuser', 'a@b.test', 'password123')
    ).resolves.toMatchObject({ status: 'failed' });
  });
});

describe('when the identity client could not be built', () => {
  it('resolves signOut rather than refusing it', async () => {
    const { signOut } = await loadWith(null);
    await expect(signOut()).resolves.toBeUndefined();
  });

  it('reports no session to restore', async () => {
    const { restoreSession } = await loadWith(null);
    await expect(restoreSession()).resolves.toBe(false);
  });

  it('refuses a verification email request', async () => {
    const { requestVerificationEmail } = await loadWith(null);
    await expect(requestVerificationEmail('a@b.test')).resolves.toEqual({
      ok: false,
      message: 'Sign in is unavailable in this deployment.',
    });
  });

  it('refuses a password reset request', async () => {
    const { requestPasswordReset } = await loadWith(null);
    await expect(requestPasswordReset('a@b.test')).resolves.toEqual({
      ok: false,
      message: 'Sign in is unavailable in this deployment.',
    });
  });
});
