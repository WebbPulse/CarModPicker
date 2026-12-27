import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { ApiError } from '@webbpulse/api-client';
import type { LoginOutcome } from '@webbpulse/auth';
import {
  createAuthWrapper,
  createStubAuthClient,
} from '@webbpulse/auth/testing';
import { TypedAuthProvider } from '../../hooks/useAuth';
import type { UserRead } from '../../types/Api';

const navigate = vi.fn();
const authLogin = vi.fn();
const reloadUser = vi.fn().mockResolvedValue(null);

/** Whatever the passkey availability route should answer for one test. */
let passkeyAnswer: 'available' | 'unavailable' | 'unknown' = 'unavailable';
/** Whatever the discovery route should answer for one test. */
let providerList: { id: string; displayName: string }[] = [];
/** Whatever a passkey ceremony should settle to for one test. */
let passkeyResult: unknown = {
  ok: false,
  reason: 'cancelled',
  message: 'Cancelled.',
};
/** A finished sign in, as either leg answers one. */
const SIGNED_IN: LoginOutcome<UserRead> = {
  mfaRequired: false,
  user: null,
  expiresIn: undefined,
};
/** A first leg that stops for a second factor. */
const OWES_TOTP: LoginOutcome<UserRead> = {
  mfaRequired: true,
  ticket: 'tick-1',
  factors: [],
};
/** Whatever the password first leg should produce for one test. */
let loginOutcome: LoginOutcome<UserRead> | ApiError = SIGNED_IN;

/**
 * An identity refusal carrying `code`, built through the real constructor so
 * the flow reads its code the way it reads a server answer.
 *
 * @param code - The identity error code.
 * @returns The error the login call rejects with.
 */
const identityRefusal = (code: string) =>
  new ApiError({
    status: 401,
    statusText: '',
    url: 'https://api.test/api/auth/login',
    method: 'POST',
    body: {
      success: false,
      status: 401,
      message: 'Refused.',
      request_id: 'req-1',
      error_code: code,
    },
  });

/**
 * Types a username and password into the form and submits it.
 */
const submitPassword = () => {
  fireEvent.change(
    screen.getByPlaceholderText(/enter your username or email/i),
    { target: { value: 'me' } }
  );
  fireEvent.change(screen.getByPlaceholderText(/enter your password/i), {
    target: { value: 'pw' },
  });
  fireEvent.submit(
    screen
      .getByPlaceholderText(/enter your username or email/i)
      .closest('form')!
  );
};

/**
 * `passkeyResult` is what a pressed sign in produces. The conditional request
 * armed on mount is left hanging, as the real one does; a test that wants that
 * path sets `conditionalResult`.
 */
let conditionalResult: unknown = undefined;

const signInWithPasskey = vi.fn((options?: { mediation?: string }) => {
  if (options?.mediation === 'conditional') {
    return conditionalResult === undefined
      ? new Promise(() => {})
      : Promise.resolve(conditionalResult);
  }
  return Promise.resolve(passkeyResult);
});
const completeTotp = vi.fn(() => Promise.resolve(SIGNED_IN));

vi.mock('react-router-dom', async (importOriginal) => {
  const actual = await importOriginal<typeof import('react-router-dom')>();
  return { ...actual, useNavigate: () => navigate };
});

vi.mock('../../hooks/useAuth', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../hooks/useAuth')>();
  return {
    ...actual,
    useAuth: () => ({
      setUser: authLogin,
      reloadUser,
      isAuthenticated: false,
      isLoading: false,
      user: null,
    }),
  };
});

vi.mock('../../api/identityAuth', async (importOriginal) => {
  const actual =
    await importOriginal<typeof import('../../api/identityAuth')>();
  return {
    ...actual,
    acceptsRecoveryCodes: () => true,
  };
});

vi.mock('@webbpulse/discovery/react', () => ({
  useOAuthProviders: () => providerList,
}));

/**
 * The one identity client the page's hooks run on. Both ceremonies now live in
 * `@webbpulse/auth`, so this is the seam the old per-module mocks stood in for.
 */
const identityClient = {
  signInWithPasskey: (options?: { mediation?: string }) =>
    signInWithPasskey(options),
  oauthStartUrl: (provider: string) =>
    `https://api.test/api/auth/oauth/${provider}/start`,
};

vi.mock('../../api/identityClient', async (importOriginal) => {
  const actual =
    await importOriginal<typeof import('../../api/identityClient')>();
  return {
    ...actual,
    getIdentityClient: () => identityClient,
    identityUrl: (path: string) => `https://api.test${path}`,
    passkeyLoginAvailability: () => Promise.resolve(passkeyAnswer),
    oauthProviders: () => Promise.resolve(providerList),
  };
});

/**
 * Mounts the page under the real auth provider, whose sign-in legs answer with
 * `loginOutcome` and the `completeTotp` spy.
 *
 * @returns The render result.
 */
const renderLogin = async () => {
  const { default: Login } = await import('./Login');
  const stub = createStubAuthClient<UserRead>('signed-out');
  vi.spyOn(stub, 'login').mockImplementation(() =>
    loginOutcome instanceof ApiError
      ? Promise.reject(loginOutcome)
      : Promise.resolve(loginOutcome)
  );
  vi.spyOn(stub, 'completeTotp').mockImplementation(completeTotp);
  const Wrapper = createAuthWrapper(stub, { provider: TypedAuthProvider });
  return render(
    <Wrapper>
      <MemoryRouter>
        <Login />
      </MemoryRouter>
    </Wrapper>
  );
};

const setUrl = (search: string) => {
  globalThis.history.replaceState(null, '', `/login${search}`);
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal(
    'PublicKeyCredential',
    class {
      static isConditionalMediationAvailable() {
        return Promise.resolve(true);
      }
    }
  );
  passkeyAnswer = 'unavailable';
  providerList = [];
  passkeyResult = { ok: false, reason: 'cancelled', message: 'Cancelled.' };
  conditionalResult = undefined;
  loginOutcome = SIGNED_IN;
  setUrl('');
});

afterEach(() => {
  vi.unstubAllGlobals();
  setUrl('');
});

describe('the passkey button', () => {
  it('is absent while the read is in flight and when it says unavailable', async () => {
    await renderLogin();
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /sign in$/i })).toBeTruthy();
    });
    expect(screen.queryByText(/sign in with a passkey/i)).toBeNull();
  });

  it('appears when the deployment has passwordless sign in on', async () => {
    passkeyAnswer = 'available';
    await renderLogin();
    await waitFor(() => {
      expect(screen.getByText(/sign in with a passkey/i)).toBeTruthy();
    });
  });

  it('stays hidden when the read learned nothing', async () => {
    passkeyAnswer = 'unknown';
    await renderLogin();
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /sign in$/i })).toBeTruthy();
    });
    expect(screen.queryByText(/sign in with a passkey/i)).toBeNull();
  });

  it('arms conditional mediation on mount', async () => {
    passkeyAnswer = 'available';
    await renderLogin();
    await waitFor(() => {
      expect(signInWithPasskey).toHaveBeenCalledWith(
        expect.objectContaining({ mediation: 'conditional' })
      );
    });
  });

  it('signs in from the autofill chooser, with no press at all', async () => {
    passkeyAnswer = 'available';
    conditionalResult = { ok: true, kind: 'signed-in' };
    await renderLogin();
    await waitFor(() => {
      expect(reloadUser).toHaveBeenCalled();
    });
  });

  it('ignores a cancelled conditional request', async () => {
    passkeyAnswer = 'available';
    conditionalResult = { ok: false, reason: 'cancelled', message: 'x' };
    await renderLogin();
    await waitFor(() => {
      expect(screen.getByText(/sign in with a passkey/i)).toBeTruthy();
    });
    expect(reloadUser).not.toHaveBeenCalled();
  });

  it('signs in when the ceremony succeeds', async () => {
    passkeyAnswer = 'available';
    passkeyResult = { ok: true, kind: 'signed-in' };
    await renderLogin();
    await waitFor(() => {
      expect(screen.getByText(/sign in with a passkey/i)).toBeTruthy();
    });
    fireEvent.click(screen.getByText(/sign in with a passkey/i));
    await waitFor(() => {
      expect(reloadUser).toHaveBeenCalled();
    });
  });

  it('moves to the code step when the account still owes a second factor', async () => {
    passkeyAnswer = 'available';
    passkeyResult = {
      ok: true,
      kind: 'mfa-required',
      ticket: 'tick-1',
      factors: ['totp'],
    };
    await renderLogin();
    await waitFor(() => {
      expect(screen.getByText(/sign in with a passkey/i)).toBeTruthy();
    });
    fireEvent.click(screen.getByText(/sign in with a passkey/i));
    await waitFor(() => {
      expect(screen.getByText(/two-factor authentication/i)).toBeTruthy();
    });
  });
});

describe('the provider buttons', () => {
  it('render nothing when the deployment has no provider configured', async () => {
    await renderLogin();
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /sign in$/i })).toBeTruthy();
    });
    expect(screen.queryByText(/continue with/i)).toBeNull();
  });

  it('render one button per configured provider, with the server name', async () => {
    providerList = [
      { id: 'google', displayName: 'Google' },
      { id: 'okta', displayName: 'Acme SSO' },
    ];
    await renderLogin();
    await waitFor(() => {
      expect(screen.getByText(/continue with google/i)).toBeTruthy();
    });
    expect(screen.getByText(/continue with acme sso/i)).toBeTruthy();
  });

  it('render as links, because the start route answers a redirect', async () => {
    providerList = [{ id: 'google', displayName: 'Google' }];
    await renderLogin();
    const link = await screen.findByText(/continue with google/i);
    const anchor = link.closest('a');
    expect(anchor).toBeTruthy();
    expect(anchor?.getAttribute('href')).toContain(
      '/api/auth/oauth/google/start'
    );
  });
});

describe('the password step', () => {
  it('finishes a sign in and goes to the return path', async () => {
    await renderLogin();
    submitPassword();
    await waitFor(() => {
      expect(reloadUser).toHaveBeenCalled();
    });
    expect(navigate).toHaveBeenCalledWith('/');
  });

  it("shows this product's copy for bad credentials", async () => {
    loginOutcome = identityRefusal('INVALID_CREDENTIALS');
    await renderLogin();
    submitPassword();
    expect(
      await screen.findByText('Incorrect email or password.')
    ).toBeTruthy();
    expect(reloadUser).not.toHaveBeenCalled();
  });

  it('names email verification when that is the refusal', async () => {
    loginOutcome = identityRefusal('EMAIL_NOT_VERIFIED');
    await renderLogin();
    submitPassword();
    expect(
      await screen.findByText('Verify your email address before signing in.')
    ).toBeTruthy();
  });

  it('refuses an empty form without calling the server', async () => {
    await renderLogin();
    fireEvent.submit(
      screen
        .getByPlaceholderText(/enter your username or email/i)
        .closest('form')!
    );
    expect(
      await screen.findByText('Username and password cannot be empty.')
    ).toBeTruthy();
  });
});

describe('the TOTP step', () => {
  it('appears after the first leg and completes on a code', async () => {
    loginOutcome = OWES_TOTP;
    await renderLogin();
    fireEvent.change(
      screen.getByPlaceholderText(/enter your username or email/i),
      {
        target: { value: 'me' },
      }
    );
    fireEvent.change(screen.getByPlaceholderText(/enter your password/i), {
      target: { value: 'pw' },
    });
    fireEvent.submit(
      screen
        .getByPlaceholderText(/enter your username or email/i)
        .closest('form')!
    );

    await waitFor(() => {
      expect(screen.getByText(/two-factor authentication/i)).toBeTruthy();
    });

    const code = screen.getByLabelText(/authentication code/i);
    fireEvent.change(code, { target: { value: '123456' } });
    fireEvent.submit(code.closest('form')!);

    await waitFor(() => {
      expect(completeTotp).toHaveBeenCalledWith({
        ticket: 'tick-1',
        code: '123456',
      });
    });
  });

  it('accepts a recovery code, which is not six digits', async () => {
    loginOutcome = OWES_TOTP;
    await renderLogin();
    fireEvent.change(
      screen.getByPlaceholderText(/enter your username or email/i),
      {
        target: { value: 'me' },
      }
    );
    fireEvent.change(screen.getByPlaceholderText(/enter your password/i), {
      target: { value: 'pw' },
    });
    fireEvent.submit(
      screen
        .getByPlaceholderText(/enter your username or email/i)
        .closest('form')!
    );
    await waitFor(() => {
      expect(screen.getByText(/two-factor authentication/i)).toBeTruthy();
    });

    const code = screen.getByLabelText(/authentication code/i);
    fireEvent.change(code, { target: { value: 'abcd-efgh-ijkl' } });
    expect((code as HTMLInputElement).value).toBe('abcd-efgh-ijkl');
  });

  it('exposes the code field the way a password manager looks for it', async () => {
    loginOutcome = OWES_TOTP;
    await renderLogin();
    fireEvent.change(
      screen.getByPlaceholderText(/enter your username or email/i),
      { target: { value: 'me' } }
    );
    fireEvent.change(screen.getByPlaceholderText(/enter your password/i), {
      target: { value: 'pw' },
    });
    fireEvent.submit(
      screen
        .getByPlaceholderText(/enter your username or email/i)
        .closest('form')!
    );
    await waitFor(() => {
      expect(screen.getByText(/two-factor authentication/i)).toBeTruthy();
    });

    const code =
      screen.getByLabelText<HTMLInputElement>(/authentication code/i);
    expect(code.id).toBe('otp');
    expect(code.name).toBe('otp');
    expect(code.getAttribute('autocomplete')).toBe('one-time-code');
    expect(code.closest('form')).toBeTruthy();
    expect(document.activeElement).toBe(code);
  });

  it('keeps the username in the form so the manager knows the account', async () => {
    loginOutcome = OWES_TOTP;
    await renderLogin();
    fireEvent.change(
      screen.getByPlaceholderText(/enter your username or email/i),
      { target: { value: 'me' } }
    );
    fireEvent.change(screen.getByPlaceholderText(/enter your password/i), {
      target: { value: 'pw' },
    });
    fireEvent.submit(
      screen
        .getByPlaceholderText(/enter your username or email/i)
        .closest('form')!
    );
    await waitFor(() => {
      expect(screen.getByText(/two-factor authentication/i)).toBeTruthy();
    });

    const form = screen.getByLabelText(/authentication code/i).closest('form')!;
    const carried = form.querySelector<HTMLInputElement>(
      'input[autocomplete="username"]'
    );
    expect(carried).toBeTruthy();
    expect(carried?.value).toBe('me');
    expect(form.querySelector('input[type="password"]')).toBeNull();
  });

  it('submits the code when the step was reached without a typed password', async () => {
    setUrl('?mfa_ticket=tick-9');
    await renderLogin();
    await waitFor(() => {
      expect(screen.getByText(/two-factor authentication/i)).toBeTruthy();
    });

    const code = screen.getByLabelText(/authentication code/i);
    fireEvent.change(code, { target: { value: '123456' } });
    fireEvent.submit(code.closest('form')!);

    await waitFor(() => {
      expect(completeTotp).toHaveBeenCalledWith({
        ticket: 'tick-9',
        code: '123456',
      });
    });
  });
});

describe('the OAuth callback', () => {
  it('finishes a sign in on ?oauth=1', async () => {
    setUrl('?oauth=1');
    await renderLogin();
    await waitFor(() => {
      expect(reloadUser).toHaveBeenCalled();
    });
    expect(globalThis.location.search).not.toContain('oauth=1');
  });

  it('moves to the code step on ?mfa_ticket=', async () => {
    setUrl('?mfa_ticket=tick-9');
    await renderLogin();
    await waitFor(() => {
      expect(screen.getByText(/two-factor authentication/i)).toBeTruthy();
    });
  });

  it('shows a message on ?oauth_error=', async () => {
    setUrl('?oauth_error=OAUTH_ACCOUNT_MISMATCH');
    await renderLogin();
    await waitFor(() => {
      expect(screen.getByRole('alert')).toBeTruthy();
    });
  });

  it('does nothing on an ordinary visit', async () => {
    await renderLogin();
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /sign in$/i })).toBeTruthy();
    });
    expect(reloadUser).not.toHaveBeenCalled();
  });
});
